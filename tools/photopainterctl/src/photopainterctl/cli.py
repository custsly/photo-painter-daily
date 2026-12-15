"""Bounded request/response client; mutations are never automatically replayed."""
from __future__ import annotations

import argparse
import json
import re
import secrets
import sys
import time
from datetime import datetime, timezone
from typing import Any

PRODUCT = "PhotoPainter-B-Daily"


class ProtocolError(Exception):
    pass


class DeviceError(ProtocolError):
    pass


class RequestTimeout(ProtocolError):
    pass


class Client:
    def __init__(self, serial_port: Any, timeout: float = 5.0):
        self.port = serial_port
        self.timeout = timeout
        self.buffer = bytearray()
        self.dropping = False

    def request(self, command: str, *args: object) -> dict:
        request_id = secrets.token_hex(4)
        payload = f"@PP1 {request_id} {command}"
        if args:
            payload += " " + " ".join(str(arg) for arg in args)
        if "\n" in payload or "\r" in payload:
            raise ProtocolError("命令含非法换行")
        packet = (payload + "\n").encode("ascii")
        if len(packet) > 192:
            raise ProtocolError("命令超过 192 字节")
        if self.port.write(packet) != len(packet):
            raise ProtocolError("USB 写入不完整；请查询状态，不要盲目重试修改")
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            chunk = self.port.read(256)
            for byte in chunk:
                if byte == 10:
                    line = bytes(self.buffer).rstrip(b"\r")
                    self.buffer.clear()
                    was_dropping, self.dropping = self.dropping, False
                    if was_dropping:
                        continue
                    prefix = f"@PP1 {request_id} ".encode("ascii")
                    if not line.startswith(prefix):
                        continue
                    response = line[len(prefix):]
                    if response.startswith(b"ERR "):
                        raise DeviceError(response[4:].decode("ascii", errors="replace"))
                    if not response.startswith(b"OK "):
                        raise ProtocolError("设备响应格式错误")
                    try:
                        result = json.loads(response[3:])
                    except (ValueError, UnicodeDecodeError) as exc:
                        raise ProtocolError("设备返回无效 JSON") from exc
                    if not isinstance(result, dict):
                        raise ProtocolError("设备响应必须是 JSON 对象")
                    return result
                elif not self.dropping:
                    self.buffer.append(byte)
                    if len(self.buffer) > 8192:
                        self.buffer.clear()
                        self.dropping = True
        raise RequestTimeout(f"{command} 响应超时；该命令未自动重发")


def parse_offset(text: str) -> int:
    match = re.fullmatch(r"([+-])(\d{2}):(\d{2})", text)
    if not match:
        raise argparse.ArgumentTypeError("时区格式应为 +08:00 或 -05:00")
    hour, minute = int(match[2]), int(match[3])
    total = hour * 60 + minute
    if minute > 59 or total > (12 if match[1] == "-" else 14) * 60:
        raise argparse.ArgumentTypeError("时区偏移范围为 -12:00 至 +14:00")
    return total if match[1] == "+" else -total


def parse_time(text: str) -> str:
    if not re.fullmatch(r"\d{2}:\d{2}", text):
        raise argparse.ArgumentTypeError("每日时间格式应为 HH:MM")
    hour, minute = map(int, text.split(":"))
    if hour > 23 or minute > 59:
        raise argparse.ArgumentTypeError("每日时间不合法")
    return text


def connect(port: str | None, timeout: float) -> Client:
    import serial
    from serial.tools import list_ports

    paths = [port] if port else [entry.device for entry in list_ports.comports()]
    matches = []
    for path in paths:
        connection = None
        try:
            connection = serial.Serial(path, 115200, timeout=0.1, write_timeout=2)
            candidate = Client(connection, timeout if port else min(timeout, 2))
            if candidate.request("HELLO").get("product") == PRODUCT:
                candidate.timeout = timeout
                matches.append(candidate)
                connection = None
        except (serial.SerialException, OSError, ProtocolError):
            pass
        finally:
            if connection is not None:
                connection.close()
    if len(matches) != 1:
        for candidate in matches:
            candidate.port.close()
        if matches:
            raise ProtocolError("发现多台 PhotoPainter，请用 --port 指定端口")
        raise ProtocolError("未找到兼容设备；检查 USB 数据线、端口和每日计划固件")
    return matches[0]


def sync_clock(client: Client, rebase: bool = False) -> dict:
    started = time.monotonic()
    before = time.time()
    command = "REBASE" if rebase else "SET_TIME"
    try:
        client.request(command, int(before))
    except RequestTimeout:
        # A disconnected response is not evidence that the mutation failed.
        try:
            status = client.request("STATUS")
        except ProtocolError as exc:
            raise ProtocolError("校时响应超时且状态不可读；重新连接后查询 STATUS，未重发旧时间") from exc
        raise ProtocolError("校时响应超时，未重发旧时间；当前状态：" + json.dumps(status, ensure_ascii=False))
    elapsed = time.monotonic() - started
    read_start = time.time()
    status = client.request("STATUS")
    read_end = time.time()
    if not status.get("valid") or not isinstance(status.get("utc"), (int, float)):
        raise ProtocolError("校时后设备未报告有效 UTC：" + json.dumps(status))
    midpoint = (read_start + read_end) / 2
    return {
        "status": status,
        "set_round_trip_ms": round(elapsed * 1000, 1),
        "read_round_trip_ms": round((read_end - read_start) * 1000, 1),
        "estimated_error_seconds": round(status["utc"] - midpoint, 2),
        "precision_note": "RTC 为整秒读数，误差估计包含秒量化和通信延迟；电脑时间须准确",
        "computer_utc": datetime.fromtimestamp(read_end, timezone.utc).isoformat(),
    }


def await_refresh(client: Client, command: str, wait_seconds: float) -> dict:
    try:
        accepted = client.request(command)
    except RequestTimeout as exc:
        status = client.request("STATUS")
        raise ProtocolError(f"{exc}；当前状态：{json.dumps(status, ensure_ascii=False)}") from exc
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        status = client.request("STATUS")
        # NEXT may successfully show the built-in image while the RTC remains
        # invalid. Queued/active work must be exposed as busy by the firmware.
        finished = (status.get("state") in ("idle", "time_invalid")
                    and status.get("last_error", "NONE") == "NONE"
                    and not status.get("pending"))
        if finished:
            return {"accepted": accepted, "result": status}
        if status.get("state") in ("error", "time_invalid"):
            raise DeviceError(json.dumps(status, ensure_ascii=False))
        time.sleep(0.25)
    raise RequestTimeout("换图已接受但等待结束超时；请查询状态，勿重复发送 NEXT")


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description="PhotoPainter B 每日计划 USB 工具")
    result.add_argument("--port", help="例如 /dev/cu.usbmodem123、/dev/ttyACM0 或 COM3")
    result.add_argument("--timeout", type=float, default=5, help="命令响应超时秒数")
    commands = result.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="读取设备状态")
    commands.add_parser("sync", help="用电脑 UTC 校时")
    schedule = commands.add_parser("schedule", help="设置每日本地时间；当天最多补一次")
    schedule.add_argument("--time", type=parse_time, default="08:00")
    schedule.add_argument("--utc-offset", type=parse_offset, default=480)
    mode = schedule.add_mutually_exclusive_group(required=True)
    mode.add_argument("--enable", action="store_true")
    mode.add_argument("--disable", action="store_true")
    for name in ("next", "recover"):
        command = commands.add_parser(name, help="换图并等待结果" if name == "next" else "重试未完成的同一张图片")
        command.add_argument("--wait", type=float, default=150, help="等待刷新结果的秒数")
    rebase = commands.add_parser("rebase", help="以电脑时间重建基线，允许重新处理历史日期")
    rebase.add_argument("--ack-reset-history", action="store_true", required=True)
    return result


def main() -> int:
    args = parser().parse_args()
    if args.timeout <= 0 or getattr(args, "wait", 1) <= 0:
        parser().error("超时和等待时间必须大于 0")
    client = None
    try:
        client = connect(args.port, args.timeout)
        if args.command == "status":
            output = client.request("STATUS")
        elif args.command in ("sync", "rebase"):
            output = sync_clock(client, args.command == "rebase")
        elif args.command == "schedule":
            output = client.request("SET_SCHEDULE", args.time, args.utc_offset, int(args.enable))
        else:
            output = await_refresh(client, args.command.upper(), args.wait)
        print(json.dumps(output, indent=2, ensure_ascii=False))
        return 0
    except (ProtocolError, OSError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("已停止等待；设备操作可能仍在进行，请查询状态。", file=sys.stderr)
        return 130
    finally:
        if client is not None:
            client.port.close()


if __name__ == "__main__":
    raise SystemExit(main())

"""Validate the complete UF2, including the SDK's RP2350-E9 absolute block."""
import argparse
import hashlib
import json
from pathlib import Path
import struct


def verify(path: Path) -> dict:
    data = path.read_bytes()
    if not data or len(data) % 512:
        raise ValueError("UF2 must contain complete 512-byte blocks")
    application = []
    workaround = 0
    for offset in range(0, len(data), 512):
        block = data[offset:offset + 512]
        m0, m1, flags, address, size, number, total, family = struct.unpack_from("<8I", block)
        if (m0, m1, struct.unpack_from("<I", block, 508)[0]) != (0x0A324655, 0x9E5D5157, 0x0AB16F30):
            raise ValueError("Invalid UF2 magic")
        if flags != 0x2000 or size != 256:
            raise ValueError("Unexpected UF2 flags or payload size")
        if family == 0xE48BFF57:
            if address != 0x103FBF00 or number != 0 or total != 2 or block[32:288] != bytes([0xEF]) * 256:
                raise ValueError("Unexpected RP2350-E9 absolute block")
            workaround += 1
        elif family == 0xE48BFF59:
            if not 0x10000000 <= address < address + size <= 0x103FB000:
                raise ValueError(f"Application overlaps reserved flash: {address:#x}")
            application.append((number, total, address, address + size))
        else:
            raise ValueError(f"Unexpected device family: {family:#x}")
    if workaround != 1 or not application:
        raise ValueError("Expected one E9 block and an ARM Secure application")
    for index, entry in enumerate(application):
        if entry[:2] != (index, len(application)):
            raise ValueError("UF2 block sequence is incomplete")
        if index and entry[2] < application[index - 1][3]:
            raise ValueError("Overlapping application blocks")
    return {
        "product": "PhotoPainter-B-Daily", "default_schedule": "08:00 UTC+08:00",
        "firmware": path.name, "sha256": hashlib.sha256(data).hexdigest(),
        "application_blocks": len(application), "family": "RP2350 ARM Secure",
        "application_start": hex(application[0][2]), "application_end_exclusive": hex(application[-1][3]),
        "e9_absolute_block": "0x103fbf00", "journal_start": "0x103fc000",
        "journal_end_exclusive": "0x10400000", "hardware_verified": False,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("uf2", type=Path)
    parser.add_argument("--manifest", type=Path)
    args = parser.parse_args()
    try:
        result = verify(args.uf2)
    except (ValueError, OSError) as error:
        parser.exit(1, f"UF2 verification failed: {error}\n")
    output = json.dumps(result, indent=2) + "\n"
    if args.manifest:
        args.manifest.write_text(output)
    print(output, end="")

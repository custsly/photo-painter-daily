import argparse
import unittest
from unittest.mock import patch

from photopainterctl.cli import (Client, DeviceError, ProtocolError, RequestTimeout,
                                parse_offset, parse_time, sync_clock, await_refresh)


class FakeSerial:
    def __init__(self, response=b'', fragment=256):
        self.response = response
        self.fragment = fragment
        self.writes = []

    def write(self, packet):
        self.writes.append(packet)
        return len(packet)

    def read(self, size):
        part = self.response[:self.fragment]
        self.response = self.response[self.fragment:]
        return part


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.ids = patch('photopainterctl.cli.secrets.token_hex', return_value='ab12')
        self.ids.start()
        self.addCleanup(self.ids.stop)

    def test_fragmented_logs_and_unrelated_response(self):
        port = FakeSerial(b'boot\n@PP1 other OK {}\r\n@PP1 ab12 OK {"valid":true}\r\n', 1)
        self.assertEqual(Client(port).request('STATUS'), {'valid': True})
        self.assertEqual(port.writes, [b'@PP1 ab12 STATUS\n'])

    def test_error(self):
        with self.assertRaisesRegex(DeviceError, 'BUSY'):
            Client(FakeSerial(b'@PP1 ab12 ERR BUSY\n')).request('NEXT')

    def test_invalid_json(self):
        for data in (b'bad', b'[]', b'\xff', b'null'):
            with self.subTest(data=data), self.assertRaises(ProtocolError):
                Client(FakeSerial(b'@PP1 ab12 OK ' + data + b'\n')).request('STATUS')

    def test_oversized_log_is_discarded(self):
        port = FakeSerial(b'x' * 9000 + b'\n@PP1 ab12 OK {}\n')
        self.assertEqual(Client(port).request('STATUS'), {})

    def test_timeout_no_replay(self):
        port = FakeSerial()
        with patch('photopainterctl.cli.time.monotonic', side_effect=[0, 0, 6]):
            with self.assertRaises(RequestTimeout):
                Client(port).request('SET_TIME', 123)
        self.assertEqual(len(port.writes), 1)

    def test_command_boundary(self):
        port = FakeSerial()
        for command in ('NEXT\nNEXT', 'A' * 200):
            with self.assertRaises(ProtocolError):
                Client(port).request(command)
        self.assertEqual(port.writes, [])

    def test_timezone_and_time(self):
        self.assertEqual(parse_offset('+08:00'), 480)
        self.assertEqual(parse_offset('-05:30'), -330)
        self.assertEqual(parse_offset('+14:00'), 840)
        self.assertEqual(parse_offset('-12:00'), -720)
        for value in ('8:00', '+14:01', '+00:60', 'UTC', '-12:01', '-14:00'):
            with self.assertRaises(argparse.ArgumentTypeError):
                parse_offset(value)
        self.assertEqual(parse_time('08:00'), '08:00')
        for value in ('24:00', '8:00', '08:60'):
            with self.assertRaises(argparse.ArgumentTypeError):
                parse_time(value)

    def test_sync_timeout_queries_without_replaying(self):
        class FakeClient:
            calls = []
            def request(self, command, *args):
                self.calls.append(command)
                if command == 'SET_TIME':
                    raise RequestTimeout('timeout')
                return {'utc': 123, 'valid': True}
        client = FakeClient()
        with self.assertRaisesRegex(ProtocolError, '未重发'):
            sync_clock(client)
        self.assertEqual(client.calls, ['SET_TIME', 'STATUS'])

    def test_refresh_acceptance_is_not_completion(self):
        class FakeClient:
            calls = []
            def request(self, command, *args):
                self.calls.append(command)
                if command == 'NEXT': return {}
                return {'state': 'busy'} if len(self.calls) == 2 else {'state': 'idle', 'pending': False}
        client = FakeClient()
        with patch('photopainterctl.cli.time.sleep'):
            self.assertEqual(await_refresh(client, 'NEXT', 10)['result']['state'], 'idle')
        self.assertEqual(client.calls, ['NEXT', 'STATUS', 'STATUS'])

    def test_manual_default_can_finish_with_invalid_clock(self):
        class FakeClient:
            def request(self, command, *args):
                if command == 'NEXT': return {}
                return {'state': 'time_invalid', 'last_error': 'NONE', 'pending': 0,
                        'note': 'TIME_INVALID_DEFAULT'}
        result = await_refresh(FakeClient(), 'NEXT', 10)
        self.assertEqual(result['result']['state'], 'time_invalid')

    def test_invalid_clock_with_refresh_error_is_not_success(self):
        class FakeClient:
            def request(self, command, *args):
                if command == 'NEXT': return {}
                return {'state': 'time_invalid', 'last_error': 'DISPLAY_TIMEOUT', 'pending': 2}
        with self.assertRaises(DeviceError):
            await_refresh(FakeClient(), 'NEXT', 10)


if __name__ == '__main__':
    unittest.main()

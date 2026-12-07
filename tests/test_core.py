import ctypes
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from can_tool.backends import CANObject, ControlCANBackend, InitConfig
from can_tool.models import Command, Frame
from can_tool.storage import read_document, write_document


class CommandTests(unittest.TestCase):
    def test_standard_extended_and_empty_payload(self):
        self.assertEqual(Command(can_id="0x7FF", data="01 02ff").frame(), Frame(0x7FF, bytes([1, 2, 255])))
        self.assertEqual(Command(can_id="1FFFFFFF", data="", extended=True).frame(), Frame(0x1FFFFFFF, b"", True))
        self.assertEqual(Command(can_id="100").frame().can_id, 0x100)

    def test_invalid_commands_are_rejected_before_transmission(self):
        for values in ({"can_id": "800"}, {"can_id": "20000000", "extended": True},
                       {"can_id": "-1"}, {"can_id": "XYZ"}, {"data": "0 1"},
                       {"data": "0x01"}, {"data": "00 " * 9}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                Command(**values).frame()
        for interval in ("0", "-10", "1.5", "86400001"):
            with self.subTest(interval=interval), self.assertRaises(ValueError):
                Command(period_ms=interval).interval()

    def test_roundtrip_preserves_chinese_notes_and_incomplete_edits(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "commands.json"
            commands = [Command(name="读取温度", note="测试台一号", data="0"), Command(extended=True)]
            write_document(path, commands, {"baudrate": 500})
            restored, settings = read_document(path)
            self.assertEqual(restored, commands)
            self.assertEqual(settings["baudrate"], 500)

    def test_failed_atomic_replace_retains_original_document(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "commands.json"
            write_document(path, [Command(name="原指令")], {})
            with patch("can_tool.storage.os.replace", side_effect=PermissionError("locked")):
                with self.assertRaises(PermissionError):
                    write_document(path, [Command(name="新指令")], {})
            self.assertEqual(read_document(path)[0][0].name, "原指令")
            self.assertEqual(list(Path(directory).glob("*.tmp")), [])

    def test_invalid_import_schema(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "commands.json"
            path.write_text('{"version":1,"commands":[{"extended":"false"}]}', encoding="utf-8")
            with self.assertRaises(ValueError):
                read_document(path)

    def test_legacy_commands_and_group_metadata_roundtrip(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "commands.json"
            path.write_text('{"version":1,"commands":[{"name":"旧指令"}]}', encoding="utf-8")
            self.assertEqual(read_document(path)[0][0].group, "")
            commands = [Command(name="上电", group="接口板", note="保留备注")]
            settings = {"groups": ["GPU", "接口板", "空分组"], "active_group": "接口板"}
            write_document(path, commands, settings)
            self.assertEqual(read_document(path), (commands, settings))

    def test_invalid_group_metadata_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "commands.json"
            for groups in ('"GPU"', '["GPU", "gpu"]', '["全部"]', '[""]', '[3]'):
                with self.subTest(groups=groups), self.assertRaises(ValueError):
                    path.write_text('{"version":1,"commands":[],"settings":{"groups":' + groups + '}}',
                                    encoding="utf-8")
                    read_document(path)
            with self.assertRaises(ValueError):
                Command.from_dict({"group": 3})


class FakeFunction:
    def __init__(self, callback):
        self.callback = callback

    def __call__(self, *args):
        return self.callback(*args)


class FakeSDK:
    def __init__(self, fail=None):
        self.calls = []
        self.sent = []
        self.init = None
        self.fail = fail
        for name in ("OpenDevice", "CloseDevice", "InitCAN", "StartCAN", "Transmit", "Receive"):
            setattr(self, "VCI_" + name, FakeFunction(lambda *args, action=name: self.call(action, args)))

    def call(self, action, args):
        self.calls.append((action, args[:3]))
        if self.fail == action:
            return 0xFFFFFFFF if action == "Receive" else 0
        if action == "InitCAN":
            config = ctypes.cast(args[3], ctypes.POINTER(InitConfig)).contents
            self.init = (config.AccMask, config.Filter, config.Timing0, config.Timing1, config.Mode)
        if action == "Transmit":
            obj = ctypes.cast(args[3], ctypes.POINTER(CANObject)).contents
            self.sent.append((obj.ID, bytes(obj.Data[:obj.DataLen]), obj.ExternFlag, obj.SendType, obj.RemoteFlag))
        if action == "Receive":
            args[3][0].ID = 0x123
            args[3][0].DataLen = 2
            args[3][0].Data[0] = 0xAB
            args[3][0].Data[1] = 0xCD
            return 1
        return 1


class SDKTests(unittest.TestCase):
    def options(self):
        return {"dll_path": "fake.dll", "device_index": 2, "channel": 1, "baudrate": 500}

    def test_controlcan_abi_offsets(self):
        self.assertEqual(ctypes.sizeof(InitConfig), 16)
        self.assertEqual(ctypes.sizeof(CANObject), 24)
        self.assertEqual(CANObject.Data.offset, 13)
        self.assertEqual(CANObject.Reserved.offset, 21)

    def test_config_and_frame_conversion(self):
        sdk = FakeSDK()
        backend = ControlCANBackend(lambda _path: sdk)
        backend.connect(self.options())
        self.assertEqual(sdk.init, (0xFFFFFFFF, 1, 0, 0x1C, 0))
        backend.send(Frame(0x12345678, bytes(range(8)), True))
        self.assertEqual(sdk.sent, [(0x12345678, bytes(range(8)), 1, 0, 0)])
        self.assertEqual(backend.receive(), [(Frame(0x123, bytes([0xAB, 0xCD])), False)])
        self.assertEqual(sdk.calls[0], ("OpenDevice", (4, 2, 0)))
        backend.close()
        self.assertEqual(sdk.calls[-1], ("CloseDevice", (4, 2)))

    def test_failed_initialization_closes_open_device(self):
        for failure in ("OpenDevice", "InitCAN", "StartCAN"):
            with self.subTest(failure=failure):
                sdk = FakeSDK(failure)
                backend = ControlCANBackend(lambda _path: sdk)
                with self.assertRaises(RuntimeError):
                    backend.connect(self.options())
                self.assertFalse(backend._opened)
                closes = [call for call in sdk.calls if call[0] == "CloseDevice"]
                self.assertEqual(len(closes), 0 if failure == "OpenDevice" else 1)

    def test_driver_receive_and_transmit_failures_surface(self):
        sdk = FakeSDK()
        backend = ControlCANBackend(lambda _path: sdk)
        backend.connect(self.options())
        try:
            sdk.fail = "Transmit"
            with self.assertRaises(RuntimeError):
                backend.send(Frame(1, b""))
            sdk.fail = "Receive"
            with self.assertRaises(RuntimeError):
                backend.receive()
        finally:
            backend.close()

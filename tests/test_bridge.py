import ctypes
import os
from pathlib import Path
import queue
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

from can_tool.backends import create_backend
from can_tool.bridge import BridgeBackend
from can_tool.bridge_protocol import decode_frame
from can_tool.models import Frame
from can_tool.sdk_paths import PYTHON32, default_dll_path, dll_architecture


class ArchitectureTests(unittest.TestCase):
    def test_pe_architectures_and_invalid_library(self):
        with tempfile.TemporaryDirectory() as directory:
            dll = Path(directory) / "test.dll"
            for machine, expected in ((0x14C, 32), (0x8664, 64)):
                content = bytearray(256)
                content[:2] = b"MZ"
                struct.pack_into("<I", content, 0x3C, 128)
                content[128:132] = b"PE\0\0"
                struct.pack_into("<H", content, 132, machine)
                dll.write_bytes(content)
                self.assertEqual(dll_architecture(dll), expected)
            dll.write_bytes(b"not a DLL")
            with self.assertRaises(ValueError):
                dll_architecture(dll)

    def test_32_bit_dll_routes_to_bridge_in_64_bit_app(self):
        if ctypes.sizeof(ctypes.c_void_p) != 8 or os.name != "nt":
            self.skipTest("Requires 64-bit Windows Python")
        with patch("can_tool.sdk_paths.dll_architecture", return_value=32):
            self.assertIsInstance(create_backend({"backend": "controlcan", "dll_path": "test.dll"}), BridgeBackend)

    def test_protocol_rejects_invalid_frames(self):
        for message in ({"can_id": -1, "data": "00", "extended": False},
                        {"can_id": 0x800, "data": "00", "extended": False},
                        {"can_id": 1, "data": "00" * 9, "extended": False},
                        {"can_id": "1", "data": "00", "extended": False}):
            with self.subTest(message=message), self.assertRaises(ValueError):
                decode_frame(message)


class BridgeTests(unittest.TestCase):
    def new_bridge(self, **kwargs):
        return BridgeBackend(sys.executable, simulation=True,
                             expected_bits=ctypes.sizeof(ctypes.c_void_p) * 8, **kwargs)

    def test_real_subprocess_roundtrip_and_shutdown(self):
        backend = self.new_bridge()
        process = None
        try:
            backend.connect({})
            process = backend.process
            for frame in (Frame(0x7FF, bytes(range(8))), Frame(0x1FFFFFFF, b"", True)):
                backend.send(frame)
                self.assertEqual(backend.receive(), [(frame, False)])
                self.assertEqual(backend.receive(), [])
        finally:
            backend.close()
        self.assertIsNone(backend.process)
        self.assertIsNotNone(process.poll())
        self.assertFalse(backend._reader.is_alive())
        self.assertFalse(backend._stderr_reader.is_alive())

    def test_helper_error_does_not_corrupt_next_response(self):
        backend = self.new_bridge()
        try:
            backend.connect({})
            with self.assertRaisesRegex(RuntimeError, "未知通信操作"):
                backend._request("unknown")
            backend.send(Frame(0x123, bytes([1, 2])))
            self.assertEqual(backend.receive(), [(Frame(0x123, bytes([1, 2])), False)])
        finally:
            backend.close()

    def test_wrong_runtime_architecture_is_rejected_and_cleaned(self):
        backend = BridgeBackend(sys.executable, simulation=True,
                                expected_bits=32 if ctypes.sizeof(ctypes.c_void_p) == 8 else 64)
        with self.assertRaisesRegex(RuntimeError, "位 Python"):
            backend.connect({})
        self.assertIsNone(backend.process)

    def test_child_crash_and_timeout_are_bounded(self):
        backend = self.new_bridge(timeout=2)
        backend.connect({})
        process = backend.process
        process.kill()
        process.wait(timeout=2)
        with self.assertRaises(RuntimeError):
            backend.receive()
        self.assertIsNone(backend.process)

        backend = self.new_bridge(timeout=2)
        backend.connect({})
        process = backend.process
        # Discard the child response to reproduce a hung SDK request.
        with patch.object(backend._responses, "get", side_effect=queue.Empty):
            with self.assertRaisesRegex(RuntimeError, "超时"):
                backend.send(Frame(1, b""))
        self.assertIsNone(backend.process)
        self.assertIsNotNone(process.poll())

    @unittest.skipUnless(os.name == "nt" and PYTHON32.is_file(), "32-bit runtime has not been installed")
    def test_actual_32_bit_python_bridge_roundtrip(self):
        backend = BridgeBackend(simulation=True)
        try:
            backend.connect({})
            frame = Frame(0x12345678, bytes([0, 255, 128]), True)
            backend.send(frame)
            self.assertEqual(backend.receive(), [(frame, False)])
        finally:
            backend.close()

    @unittest.skipUnless(os.name == "nt" and PYTHON32.is_file() and Path(default_dll_path()).is_file(),
                         "Installed vendor SDK and 32-bit runtime required")
    def test_actual_vendor_dll_probe_without_opening_device(self):
        if dll_architecture(default_dll_path()) != 32:
            self.skipTest("Vendor DLL is not x86")
        result = BridgeBackend().probe(default_dll_path())
        self.assertEqual(result, {"bits": 32, "library_loaded": True})

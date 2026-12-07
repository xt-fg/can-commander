from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from can_tool import sdk_paths
from main import default_data_dir


class PortablePathTests(unittest.TestCase):
    def test_frozen_root_follows_executable_instead_of_internal_resources(self):
        with tempfile.TemporaryDirectory(prefix="便携 空格 ") as temporary:
            root = Path(temporary).resolve()
            with patch.object(sdk_paths.sys, "frozen", True, create=True), \
                    patch.object(sdk_paths.sys, "executable", str(root / "CANCommander.exe")):
                self.assertEqual(sdk_paths.application_root(), root)
            with patch("main.PROJECT_ROOT", root), \
                    patch.object(sdk_paths.sys, "frozen", True, create=True):
                self.assertEqual(default_data_dir(), root / "data")

    def test_moved_sdk_and_relative_paths_use_current_portable_root(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "sdk").mkdir()
            dll = root / "sdk" / "ControlCAN.dll"
            dll.touch()
            with patch.object(sdk_paths, "PROJECT_ROOT", root):
                self.assertEqual(sdk_paths.resolve_saved_dll_path("sdk/ControlCAN.dll"), str(dll))
                self.assertEqual(sdk_paths.resolve_saved_dll_path("Z:/old-computer/sdk/ControlCAN.dll"), str(dll))
                self.assertEqual(sdk_paths.resolve_saved_dll_path(""), str(dll))

    def test_existing_custom_sdk_is_preserved(self):
        with tempfile.TemporaryDirectory() as temporary:
            dll = Path(temporary) / "CustomCAN.dll"
            dll.touch()
            self.assertEqual(sdk_paths.resolve_saved_dll_path(str(dll)), str(dll))

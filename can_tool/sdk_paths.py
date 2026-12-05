import os
from pathlib import Path
import struct


PROJECT_ROOT = Path(__file__).resolve().parent.parent
PYTHON32 = PROJECT_ROOT / ".runtime" / "python32" / "python.exe"


def default_dll_path():
    local = PROJECT_ROOT / "sdk" / "ControlCAN.dll"
    vendor = Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "USB_CAN TOOL" / "ControlCAN.dll"
    return str(next((path for path in (local, vendor) if path.is_file()), local))


def dll_architecture(path):
    """Read the PE machine field without loading or executing the library."""
    with Path(path).open("rb") as stream:
        if stream.read(2) != b"MZ":
            raise ValueError("选择的文件不是有效的 Windows DLL")
        stream.seek(0x3C)
        offset_bytes = stream.read(4)
        if len(offset_bytes) != 4:
            raise ValueError("DLL 文件头不完整")
        offset = struct.unpack("<I", offset_bytes)[0]
        stream.seek(offset)
        header = stream.read(6)
        if len(header) != 6 or header[:4] != b"PE\0\0":
            raise ValueError("DLL 的 PE 文件头无效")
        machine = struct.unpack("<H", header[4:])[0]
    if machine == 0x14C:
        return 32
    if machine == 0x8664:
        return 64
    raise ValueError(f"不支持的 DLL 架构：0x{machine:04X}，请使用 x86 或 x64 厂家库")

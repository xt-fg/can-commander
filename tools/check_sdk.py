"""Verify DLL architecture/loading without opening devices or sending frames."""
import argparse
import ctypes
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from can_tool.backends import ControlCANBackend
from can_tool.bridge import BridgeBackend
from can_tool.sdk_paths import default_dll_path, dll_architecture


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("dll_path", nargs="?", default=default_dll_path())
    args = parser.parse_args()
    bits = dll_architecture(args.dll_path)
    print(f"DLL: {args.dll_path}")
    print(f"Architecture: {bits}-bit")
    if bits != ctypes.sizeof(ctypes.c_void_p) * 8:
        print(BridgeBackend().probe(args.dll_path))
    else:
        backend = ControlCANBackend()
        try:
            backend.load_library(args.dll_path)
        finally:
            backend.close()
    print("DLL load and required VCI exports: OK (no device opened, no frames sent)")


if __name__ == "__main__":
    main()

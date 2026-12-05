"""Child process with no Qt dependencies. No hardware calls before 'connect'."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from can_tool.backends import ControlCANBackend, SimulatedBackend
from can_tool.bridge_protocol import decode_frame, encode_frame


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--simulation", action="store_true", help="Test IPC without a CAN device")
    args = parser.parse_args()
    # Keep the protocol on its own handle: Python/SDK stdout goes to stderr.
    protocol = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8", newline="\n", buffering=1)
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    backend = SimulatedBackend() if args.simulation else ControlCANBackend()
    connected = False
    bits = ctypes.sizeof(ctypes.c_void_p) * 8
    try:
        protocol.write(json.dumps({"ready": True, "version": 1, "bits": bits}) + "\n")
        for line in sys.stdin:
            request_id = None
            exit_after_response = False
            try:
                request = json.loads(line)
                request_id = request["id"]
                action = request["action"]
                payload = request.get("payload", {})
                result = None
                if action == "probe":
                    if connected:
                        raise RuntimeError("连接期间不能执行 DLL 检查")
                    if not args.simulation:
                        backend.load_library(payload["dll_path"])
                        backend.close()
                    result = {"bits": bits, "library_loaded": not args.simulation}
                elif action == "connect":
                    if connected:
                        raise RuntimeError("设备已经连接")
                    backend.connect(payload)
                    connected = True
                elif action == "send":
                    if not connected:
                        raise RuntimeError("设备尚未连接")
                    backend.send(decode_frame(payload))
                elif action == "receive":
                    if not connected:
                        raise RuntimeError("设备尚未连接")
                    result = [{**encode_frame(frame), "remote": remote} for frame, remote in backend.receive()]
                elif action == "close":
                    exit_after_response = True
                    backend.close()
                    connected = False
                else:
                    raise ValueError(f"未知通信操作：{action}")
                response = {"id": request_id, "ok": True, "result": result}
            except Exception as exc:
                response = {"id": request_id, "ok": False, "error": str(exc)}
            protocol.write(json.dumps(response, ensure_ascii=False) + "\n")
            if exit_after_response:
                break
    finally:
        backend.close()
        protocol.close()


if __name__ == "__main__":
    main()

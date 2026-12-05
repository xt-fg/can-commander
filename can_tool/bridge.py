from collections import deque
import json
import os
from pathlib import Path
import queue
import subprocess
import threading

from .bridge_protocol import decode_frame, encode_frame
from .sdk_paths import PROJECT_ROOT, PYTHON32


class BridgeBackend:
    """Bounded request/response IPC; used only by the CAN worker thread."""
    def __init__(self, python_path=None, simulation=False, expected_bits=32, timeout=5.0):
        self.python_path = Path(python_path or os.environ.get("CAN_PYTHON32", PYTHON32))
        self.simulation = simulation
        self.expected_bits = expected_bits
        self.timeout = timeout
        self.process = None
        self._reader = self._stderr_reader = None
        self._sequence = 0
        self._responses = queue.Queue()
        self._stderr = deque(maxlen=8)

    def _start(self):
        if self.process is not None:
            return
        if not self.python_path.is_file():
            raise RuntimeError("缺少 32 位通信运行环境，请先运行 setup_bridge32.cmd")
        command = [str(self.python_path), "-I", "-S", "-u", str(PROJECT_ROOT / "tools" / "controlcan_server.py")]
        if self.simulation:
            command.append("--simulation")
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        self._responses = queue.Queue()
        self._stderr.clear()
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                                        bufsize=1, cwd=PROJECT_ROOT, creationflags=creationflags)
        self._reader = threading.Thread(target=self._read_stdout, args=(self.process, self._responses), daemon=True)
        self._stderr_reader = threading.Thread(target=self._read_stderr, args=(self.process,), daemon=True)
        self._reader.start()
        self._stderr_reader.start()
        try:
            greeting = self._response()
            if greeting.get("ready") is not True or greeting.get("version") != 1:
                raise RuntimeError("通信进程启动协议不匹配")
            if greeting.get("bits") != self.expected_bits:
                raise RuntimeError(f"通信进程为 {greeting.get('bits')} 位，需要 {self.expected_bits} 位 Python")
        except Exception:
            self._terminate()
            raise

    @staticmethod
    def _read_stdout(process, responses):
        try:
            for line in process.stdout:
                try:
                    message = json.loads(line)
                    if not isinstance(message, dict):
                        raise ValueError("消息不是对象")
                    responses.put(message)
                except ValueError:
                    responses.put(RuntimeError("通信进程返回了无效 JSON"))
                    break
        except (OSError, ValueError):
            pass
        finally:
            responses.put(RuntimeError("通信进程已退出"))

    def _read_stderr(self, process):
        try:
            for line in process.stderr:
                self._stderr.append(line.strip()[:500])
        except (OSError, ValueError):
            pass

    def _response(self):
        try:
            result = self._responses.get(timeout=self.timeout)
        except queue.Empty:
            raise RuntimeError("通信进程响应超时，已停止本次连接；发送请求不会自动重试") from None
        if isinstance(result, Exception):
            detail = " · ".join(self._stderr)
            raise RuntimeError(str(result) + (f"：{detail}" if detail else ""))
        return result

    def _request(self, action, payload=None):
        if self.process is None:
            raise RuntimeError("通信进程尚未启动或已关闭")
        self._sequence += 1
        try:
            self.process.stdin.write(json.dumps({"id": self._sequence, "action": action,
                                                 "payload": payload or {}}, ensure_ascii=False) + "\n")
            self.process.stdin.flush()
            response = self._response()
            if response.get("id") != self._sequence or type(response.get("ok")) is not bool:
                raise RuntimeError("通信进程的响应序号或格式不匹配")
        except Exception as exc:
            self._terminate()
            if isinstance(exc, (BrokenPipeError, OSError)):
                raise RuntimeError(f"通信进程连接中断：{exc}") from exc
            raise
        if not response["ok"]:
            raise RuntimeError(response.get("error", "通信操作失败"))
        return response.get("result")

    def probe(self, dll_path):
        """Load the library and bind exports; never open a CAN device."""
        try:
            self._start()
            return self._request("probe", {"dll_path": str(dll_path)})
        finally:
            self.close()

    def connect(self, options):
        try:
            self._start()
            self._request("connect", options)
        except Exception:
            self.close()
            raise

    def send(self, frame):
        self._request("send", encode_frame(frame))

    def receive(self):
        messages = self._request("receive")
        if not isinstance(messages, list) or len(messages) > 256:
            raise RuntimeError("通信进程返回了无效接收数据")
        return [(decode_frame(message), bool(message["remote"])) for message in messages]

    def close(self):
        try:
            if self.process is not None:
                self._request("close")
        finally:
            self._terminate()

    def _terminate(self):
        process, self.process = self.process, None
        if process is None:
            return
        if process.stdin is not None:
            try:
                process.stdin.close()
            except OSError:
                pass
        try:
            process.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=2)
        for thread in (self._reader, self._stderr_reader):
            if thread is not None:
                thread.join(timeout=0.5)
        for stream in (process.stdout, process.stderr):
            stream.close()

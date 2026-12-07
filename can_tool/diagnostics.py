"""Check a shipped application without opening or transmitting to CAN hardware."""
import json
from pathlib import Path
import sys
import tempfile
import time

from .bridge import BridgeBackend
from .models import Command, Frame
from .sdk_paths import PROJECT_ROOT, PYTHON32, RESOURCE_ROOT, default_dll_path
from .storage import read_document
from .ui import MainWindow


def run_self_test(app, report_path, data_dir):
    report_path = Path(report_path).resolve()
    report = {"ok": False, "frozen": bool(getattr(sys, "frozen", False)),
              "application_root": str(PROJECT_ROOT), "resource_root": str(RESOURCE_ROOT),
              "data_dir": str(data_dir), "python32": str(PYTHON32), "checks": {}}
    window = None

    def wait_until(condition, timeout=5):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            app.processEvents()
            if condition():
                return
            time.sleep(0.01)
        raise RuntimeError("模拟收发检查超时")

    try:
        if app.windowIcon().isNull():
            raise RuntimeError("程序图标缺失")
        report["checks"]["icon"] = True
        if report["frozen"] and Path(data_dir) != PROJECT_ROOT / "data":
            raise RuntimeError("便携数据目录不在 EXE 旁")
        # Never modify the user's command table, including on failure.
        with tempfile.TemporaryDirectory(prefix="can-self-test-") as temporary:
            window = MainWindow(Path(temporary))
            window.populate([Command(name="便携检查", can_id="123", data="01 02 FF")])
            window.backend.setCurrentIndex(0)
            window.show()
            window.connect_button.click()
            wait_until(lambda: window._connected)
            window.table.cellWidget(0, 7).click()
            wait_until(lambda: window.tx_count == 1 and window.rx_count == 1)
            report["checks"]["gui_simulation"] = {"tx": window.tx_count, "rx": window.rx_count}
            window.close()
            app.processEvents()
            saved, _ = read_document(Path(temporary) / "commands.json")
            if saved[0].name != "便携检查":
                raise RuntimeError("指令自动保存检查失败")
            report["checks"]["command_save"] = True
            window = None
        backend = BridgeBackend(simulation=True)
        try:
            backend.connect({})
            frame = Frame(0x12345678, bytes([0, 255, 128]), True)
            backend.send(frame)
            if backend.receive() != [(frame, False)]:
                raise RuntimeError("32 位进程模拟回显不匹配")
            child = backend.process
        finally:
            backend.close()
        if child.poll() is None:
            raise RuntimeError("32 位进程未退出")
        report["checks"]["bridge32_roundtrip_and_shutdown"] = True
        # Probe binds exports only; it never calls VCI_OpenDevice.
        dll = PROJECT_ROOT / "sdk" / "ControlCAN.dll"
        if Path(default_dll_path()).resolve() != dll.resolve():
            raise RuntimeError("DLL 未从便携包加载")
        report["checks"]["bundled_sdk"] = BridgeBackend().probe(dll)
        report["ok"] = True
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        if window is not None:
            window.close()
            app.processEvents()
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if report["ok"] else 1

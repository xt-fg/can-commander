import argparse
import os
from pathlib import Path
import sys

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from can_tool.ui import MainWindow
from can_tool.sdk_paths import PROJECT_ROOT, RESOURCE_ROOT

ICON_PATH = RESOURCE_ROOT / "assets" / "can.ico"
APP_USER_MODEL_ID = "CANCommander.CANTool"


def default_data_dir():
    if getattr(sys, "frozen", False):
        return PROJECT_ROOT / "data"
    base = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share"))
    return base / "CANCommander"


def _set_app_user_model_id(app_id):
    """任务栏按 AppUserModelID 分组取图标，不设置会沿用 pythonw.exe 的图标。"""
    if os.name != "nt":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except Exception:
        pass


def main():
    parser = argparse.ArgumentParser(description="CANalyst-II 指令工具")
    parser.add_argument("--data-dir", type=Path, help="指令自动保存目录")
    parser.add_argument("--self-test", type=Path, metavar="REPORT.json",
                        help="检查便携环境并保存 JSON 报告（仅模拟收发，不连接设备）")
    args = parser.parse_args()
    _set_app_user_model_id(APP_USER_MODEL_ID)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("CAN 指令工具")
    app.setOrganizationName("CANCommander")
    if ICON_PATH.is_file():
        app.setWindowIcon(QIcon(str(ICON_PATH)))
    if args.self_test:
        from can_tool.diagnostics import run_self_test
        return run_self_test(app, args.self_test, default_data_dir())
    window = MainWindow(args.data_dir or default_data_dir())
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

import argparse
import os
from pathlib import Path
import sys

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from can_tool.ui import MainWindow

ICON_PATH = Path(__file__).resolve().parent / "assets" / "can.ico"
APP_USER_MODEL_ID = "CANCommander.CANTool"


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
    args = parser.parse_args()
    _set_app_user_model_id(APP_USER_MODEL_ID)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("CAN 指令工具")
    app.setOrganizationName("CANCommander")
    if ICON_PATH.is_file():
        app.setWindowIcon(QIcon(str(ICON_PATH)))
    base = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share"))
    window = MainWindow(args.data_dir or base / "CANCommander")
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

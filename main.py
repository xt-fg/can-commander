import argparse
import os
from pathlib import Path
import sys

from PySide6.QtWidgets import QApplication

from can_tool.ui import MainWindow


def main():
    parser = argparse.ArgumentParser(description="CANalyst-II 指令工具")
    parser.add_argument("--data-dir", type=Path, help="指令自动保存目录")
    args = parser.parse_args()
    app = QApplication(sys.argv[:1])
    app.setApplicationName("CAN 指令工具")
    app.setOrganizationName("CANCommander")
    base = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share"))
    window = MainWindow(args.data_dir or base / "CANCommander")
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

"""Render the actual Qt window without connecting any CAN hardware."""
import os
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QTimer
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication

from can_tool.ui import MainWindow
from can_tool.models import Command
from can_tool.storage import write_document


app = QApplication([])
# The offscreen Qt platform does not enumerate Windows system fonts.
font_path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "msyh.ttc"
if font_path.exists():
    QFontDatabase.addApplicationFont(str(font_path))
with tempfile.TemporaryDirectory() as directory:
    commands = [
        Command(name="接口板上电", can_id="1841B840", data="01 08 01 01 AA AA AA AA",
                note="接口板供电控制", extended=True, group="接口板"),
        Command(name="接口板下电", can_id="1841B840", data="01 08 02 01 AA AA AA AA",
                extended=True, enabled=False, group="接口板"),
        Command(name="存储上电", can_id="1841B840", data="01 03 01 01 AA AA AA AA",
                note="存储模块供电控制", extended=True, group="存储"),
        Command(name="存储下电", can_id="1841B840", data="01 03 02 01 AA AA AA AA",
                extended=True, enabled=False, group="存储"),
        Command(name="GPU1上电", can_id="1841B840", data="01 01 01 01 AA AA AA AA",
                note="GPU 模块供电控制", extended=True, group="GPU"),
        Command(name="GPU1下电", can_id="1841B840", data="01 01 02 01 AA AA AA AA",
                extended=True, group="GPU"),
    ]
    write_document(Path(directory) / "commands.json", commands, {"groups": ["接口板", "存储", "GPU"]})
    window = MainWindow(directory)
    window.show()
    window.connect_button.click()

    def send():
        window.table.cellWidget(0, 7).click()

    def capture():
        output = Path(__file__).resolve().parent.parent / "assets" / "preview.png"
        output.parent.mkdir(exist_ok=True)
        if not window.grab().save(str(output)):
            raise RuntimeError("Could not save preview")
        print(output)
        window.close()
        app.quit()

    QTimer.singleShot(100, send)
    QTimer.singleShot(350, capture)
    app.exec()

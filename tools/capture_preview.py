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


app = QApplication([])
# The offscreen Qt platform does not enumerate Windows system fonts.
font_path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "msyh.ttc"
if font_path.exists():
    QFontDatabase.addApplicationFont(str(font_path))
with tempfile.TemporaryDirectory() as directory:
    window = MainWindow(directory)
    window.show()
    window.connect_button.click()

    def send():
        window.table.cellWidget(0, 7).click()

    def capture():
        output = Path(__file__).resolve().parent.parent / "artifacts" / "preview.png"
        output.parent.mkdir(exist_ok=True)
        if not window.grab().save(str(output)):
            raise RuntimeError("Could not save preview")
        print(output)
        window.close()
        app.quit()

    QTimer.singleShot(100, send)
    QTimer.singleShot(350, capture)
    app.exec()

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import QMimeData, QPointF, Qt
from PySide6.QtGui import QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from can_tool.models import Command
from can_tool.bridge import BridgeBackend
from can_tool.sdk_paths import PYTHON32
from can_tool.storage import read_document, write_document
from can_tool.ui import MainWindow


class UITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.window = MainWindow(Path(self.directory.name))
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window.close()
        self.app.processEvents()
        self.directory.cleanup()

    def wait_until(self, condition, timeout=3):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.processEvents()
            if condition():
                return
            QTest.qWait(10)
        self.fail("Qt condition timed out")

    def connect_simulation(self):
        self.window.connect_button.click()
        self.wait_until(lambda: self.window._connected)

    def test_individual_button_and_note_persistence_after_reopening(self):
        window = self.window
        window.table.item(0, 1).setText("查询温度")
        window.table.item(0, 5).setText("返回单位为 0.1 摄氏度")
        window.table.item(1, 2).setText("1ABCDE")
        window.table.cellWidget(1, 3).setCurrentIndex(1)
        self.connect_simulation()
        window.table.cellWidget(1, 7).click()
        self.wait_until(lambda: window.tx_count == 1 and window.rx_count == 1)
        tx = next(row for row in range(window.logs.rowCount()) if window.logs.item(row, 1).text() == "TX")
        self.assertEqual(window.logs.item(tx, 2).text(), "001ABCDE")
        window.close()
        self.window = MainWindow(Path(self.directory.name))
        self.assertEqual(self.window.command(0).name, "查询温度")
        self.assertEqual(self.window.command(0).note, "返回单位为 0.1 摄氏度")
        self.assertTrue(self.window.command(1).extended)
        self.assertFalse(self.window._connected)

    def test_drag_reorders_complete_commands_and_persists(self):
        window = self.window
        window.populate([
            Command(name="第一条", can_id="101", data="01", note="甲", extended=True, enabled=False, period_ms="20"),
            Command(name="第二条", can_id="102", data="02", note="乙", period_ms="30"),
            Command(name="第三条", can_id="103", data="03", note="丙", period_ms="40"),
        ])
        target = window.table.visualRect(window.table.model().index(2, 1)).center()
        event = QDropEvent(QPointF(target), Qt.DropAction.CopyAction | Qt.DropAction.MoveAction, QMimeData(),
                           Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        window.table._drag_row = 0
        with patch.object(QDropEvent, "source", return_value=window.table):
            window.table.dropEvent(event)
        self.assertTrue(event.isAccepted())
        self.assertEqual(event.dropAction(), Qt.DropAction.CopyAction)
        self.app.processEvents()
        self.assertEqual(window.table.rowCount(), 3)
        self.assertEqual([item.name for item in window.commands()], ["第二条", "第一条", "第三条"])
        moved = window.command(1)
        self.assertEqual((moved.can_id, moved.data, moved.note, moved.extended, moved.enabled, moved.period_ms),
                         ("101", "01", "甲", True, False, "20"))
        self.assertTrue(window.save_timer.isActive())
        window.save()
        saved, _ = read_document(Path(self.directory.name) / "commands.json")
        self.assertEqual([item.name for item in saved], ["第二条", "第一条", "第三条"])

    def test_drag_up_to_first_row_does_not_lose_a_command(self):
        window = self.window
        window.populate([Command(name=f"第{row}条") for row in range(5)])
        target = window.table.visualRect(window.table.model().index(0, 1)).center()
        event = QDropEvent(QPointF(target), Qt.DropAction.CopyAction | Qt.DropAction.MoveAction, QMimeData(),
                           Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        window.table._drag_row = 4
        with patch.object(QDropEvent, "source", return_value=window.table):
            window.table.dropEvent(event)
        self.app.processEvents()
        self.assertEqual(window.table.rowCount(), 5)
        self.assertEqual([item.name for item in window.commands()],
                         ["第4条", "第0条", "第1条", "第2条", "第3条"])

    def test_batch_prevalidation_and_periodic_stops_on_edit_and_disconnect(self):
        window = self.window
        self.connect_simulation()
        window.table.item(1, 0).setCheckState(Qt.CheckState.Checked)
        window.table.item(1, 4).setText("0")
        with patch.object(QMessageBox, "warning") as warning:
            window.batch_button.click()
            warning.assert_called_once()
        self.app.processEvents()
        self.assertEqual(window.tx_count, 0)
        window.table.item(1, 4).setText("01")
        window.table.item(0, 6).setText("20")
        window.table.item(1, 6).setText("30")
        window.periodic_button.click()
        self.wait_until(lambda: window.tx_count >= 4)
        window.table.item(0, 5).setText("编辑时停止周期")
        self.assertFalse(window.periodic_timer.isActive())
        window.periodic_button.click()
        self.assertTrue(window.periodic_timer.isActive())
        window.connect_button.click()
        self.wait_until(lambda: not window._connected)
        self.assertFalse(window.periodic_timer.isActive())

    def test_import_backup_and_export_with_unicode(self):
        window = self.window
        path = Path(self.directory.name) / "import.json"
        write_document(path, [Command(name="导入：电机状态", note="轴二", extended=True)], {})
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
            window.import_commands()
        self.assertEqual(window.table.rowCount(), 1)
        self.assertEqual(window.command(0).note, "轴二")
        backup = read_document(Path(self.directory.name) / "commands.before-import.json")
        self.assertEqual(len(backup[0]), 2)
        export = Path(self.directory.name) / "export.json"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(export), "")):
            window.export_commands()
        self.assertEqual(read_document(export)[0], window.commands())

    def test_corrupt_startup_document_is_not_overwritten(self):
        self.window.close()
        path = Path(self.directory.name) / "commands.json"
        path.write_text("{broken", encoding="utf-8")
        with patch.object(QMessageBox, "warning"):
            self.window = MainWindow(Path(self.directory.name))
            self.app.processEvents()
        self.assertTrue(self.window._save_blocked)
        self.window.add_command()
        self.window.save()
        self.assertEqual(path.read_text(encoding="utf-8"), "{broken")

    @unittest.skipUnless(os.name == "nt" and PYTHON32.is_file(), "Requires 32-bit helper runtime")
    def test_ui_buttons_use_32_bit_process_and_disconnect_cleans_up(self):
        backend = BridgeBackend(simulation=True)
        window = self.window
        window.backend.setCurrentIndex(1)
        with patch("can_tool.worker.create_backend", return_value=backend):
            window.connect_button.click()
            self.wait_until(lambda: window._connected)
        self.assertIn("32 位通信进程", window.connection_status.text())
        process = backend.process
        window.table.cellWidget(0, 7).click()
        self.wait_until(lambda: window.tx_count == 1 and window.rx_count == 1)
        window.table.item(0, 6).setText("30")
        window.periodic_button.click()
        self.wait_until(lambda: window.tx_count >= 3)
        window.connect_button.click()
        self.wait_until(lambda: not window._connected)
        self.assertFalse(window.periodic_timer.isActive())
        self.assertIsNone(backend.process)
        self.assertIsNotNone(process.poll())

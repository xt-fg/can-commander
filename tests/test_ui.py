import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from PySide6.QtCore import QItemSelectionModel, QMimeData, QPointF, Qt
from PySide6.QtGui import QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractItemView, QApplication, QDialog, QFileDialog, QInputDialog, QMessageBox

from can_tool.models import Command
from can_tool.backends import SimulatedBackend
from can_tool.bridge import BridgeBackend
from can_tool.sdk_paths import PYTHON32
from can_tool.storage import read_document, write_document
from can_tool.ui import MainWindow, ReplyDialog


class ControlledBackend(SimulatedBackend):
    """Accepts TX, with RX explicitly injected by the test."""
    def __init__(self):
        super().__init__()
        self.sent = []

    def send(self, frame):
        self.sent.append(frame)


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

    def select_group(self, group):
        tabs = self.window.group_tabs
        index = next(index for index in range(tabs.count()) if tabs.tabData(index) == group)
        tabs.setCurrentIndex(index)

    def visible_names(self):
        return [self.window.command(row).name for row in range(self.window.table.rowCount())
                if not self.window.table.isRowHidden(row)]

    def test_group_filter_search_new_and_copy_keep_membership(self):
        window = self.window
        window.populate([Command(name="接口上电", group="接口板"), Command(name="GPU上电", group="GPU"),
                         Command(name="旧指令")])
        self.select_group("接口板")
        self.assertEqual(self.visible_names(), ["接口上电"])
        window.search.setText("GPU")
        self.assertEqual(self.visible_names(), [])
        self.select_group(None)
        self.assertEqual(self.visible_names(), ["GPU上电"])
        self.select_group("接口板")
        window.add_command()
        self.assertEqual(window.search.text(), "")
        self.assertEqual(window.command(3).group, "接口板")
        window.copy_command()
        self.assertEqual(window.command(4).group, "接口板")
        self.assertEqual(self.visible_names(), ["接口上电", "新指令", "新指令（副本）"])
        self.select_group("")
        self.assertEqual(self.visible_names(), ["旧指令"])
        self.assertEqual(window.selected_command_rows(), [])

    def test_group_creation_order_empty_groups_and_active_tab_persist(self):
        window = self.window
        with patch.object(QInputDialog, "getText", return_value=("测试台", True)):
            window.add_group()
        window.group_tabs.moveTab(4, 1)
        self.assertEqual(window.groups, ["测试台", "接口板", "存储", "GPU"])
        # The built-in tabs stay pinned when dragged.
        window.group_tabs.moveTab(0, 3)
        self.assertIsNone(window.group_tabs.tabData(0))
        self.assertEqual(window.group_tabs.tabData(window.group_tabs.count() - 1), "")
        order = list(window.groups)
        window.close()
        self.window = MainWindow(Path(self.directory.name))
        self.assertEqual(self.window.groups, order)
        self.assertEqual(self.window._active_group, "测试台")
        self.assertEqual(self.window.checked_rows(), [])

    def test_group_rename_delete_and_batch_move_preserve_command_content(self):
        window = self.window
        window.populate([Command(name="甲", can_id="123", note="备注", group="接口板", enabled=False),
                         Command(name="乙", group="GPU"), Command(name="丙", group="接口板")])
        self.select_group("接口板")
        with patch.object(QInputDialog, "getText", return_value=("控制板", True)):
            window.rename_group()
        self.assertEqual(window.command(0).group, "控制板")
        self.assertEqual(window.command(2).group, "控制板")
        self.assertNotIn("接口板", window.groups)
        selection = window.table.selectionModel()
        for row in (0, 2):
            selection.select(window.table.model().index(row, 1),
                             QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
        with patch.object(QInputDialog, "getItem", return_value=("GPU", True)):
            window.move_selected_commands()
        self.assertEqual(self.visible_names(), [])
        self.assertEqual([command.group for command in window.commands()], ["GPU", "GPU", "GPU"])
        self.select_group("GPU")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            window.delete_group()
        self.assertEqual(window._active_group, "")
        self.assertEqual([command.group for command in window.commands()], ["", "", ""])
        self.assertEqual((window.command(0).can_id, window.command(0).note, window.command(0).enabled),
                         ("123", "备注", False))

    def test_duplicate_reserved_and_cancelled_group_names_do_not_change_data(self):
        window = self.window
        original = list(window.groups)
        for name in ("gpu", "全部", "未分类", "  "):
            with self.subTest(name=name), patch.object(QInputDialog, "getText", return_value=(name, True)), \
                    patch.object(QMessageBox, "warning") as warning:
                window.add_group()
                warning.assert_called_once()
                self.assertEqual(window.groups, original)
        with patch.object(QInputDialog, "getText", return_value=("新组", False)):
            window.add_group()
        self.assertEqual(window.groups, original)

    def test_batch_scope_excludes_other_groups_and_search_keeps_scope(self):
        window = self.window
        window.populate([Command(name="接口上电", group="接口板"),
                         Command(name="隐藏的无效指令", data="0", group="GPU"),
                         Command(name="接口下电", group="接口板"), Command(name="未分类")])
        self.select_group("接口板")
        window.search.setText("上电")
        self.assertEqual(window.checked_rows(), [0, 2])
        self.assertIn("2 条", window.scope_label.text())
        self.connect_simulation()
        with patch.object(QMessageBox, "warning") as warning:
            window.send_checked()
            self.wait_until(lambda: window.tx_count == 2)
            warning.assert_not_called()
        tx = [window.logs.item(row, 6).text() for row in range(window.logs.rowCount())
              if window.logs.item(row, 1).text() == "TX"]
        self.assertTrue(all("接口" in name for name in tx))

    def test_periodic_scope_survives_tab_switch_with_global_stop(self):
        window = self.window
        window.populate([Command(name="接口", group="接口板", period_ms="20"),
                         Command(name="GPU", group="GPU", period_ms="20")])
        self.select_group("接口板")
        self.connect_simulation()
        window.toggle_periodic()
        jobs = list(window._jobs)
        self.select_group("GPU")
        self.assertTrue(window.periodic_timer.isActive())
        self.assertEqual(window._jobs, jobs)
        self.assertIn("接口板", window.periodic_status.text())
        self.assertEqual(window.periodic_button.text(), "停止周期发送")
        self.wait_until(lambda: window.tx_count >= 2)
        tx = [window.logs.item(row, 6).text() for row in range(window.logs.rowCount())
              if window.logs.item(row, 1).text() == "TX"]
        self.assertTrue(all("接口" in name for name in tx))
        window.periodic_button.click()
        self.assertFalse(window.periodic_timer.isActive())
        self.assertEqual(window._jobs, [])

    def test_group_export_and_import_restore_groups_without_changing_connection(self):
        window = self.window
        window.populate([Command(name="接口", group="接口板"), Command(name="GPU", group="GPU")])
        self.select_group("GPU")
        window.search.setText("不存在")
        current = Path(self.directory.name) / "group.json"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(current), "")):
            window.export_commands()
        commands, settings = read_document(current)
        self.assertEqual([command.name for command in commands], ["GPU"])
        self.assertEqual(settings["groups"], ["GPU"])
        all_groups = Path(self.directory.name) / "all.json"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(all_groups), "")):
            window.export_commands(all_groups=True)
        self.assertEqual(len(read_document(all_groups)[0]), 2)
        write_document(current, [Command(name="导入", group="控制")],
                       {"groups": ["空组", "控制"], "active_group": "控制", "baudrate": 125})
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(current), "")):
            window.import_commands()
        self.assertEqual(window.groups, ["空组", "控制"])
        self.assertEqual(window._active_group, "控制")
        self.assertEqual(self.visible_names(), ["导入"])
        self.assertEqual(window.baudrate.currentData(), 500)
        self.assertEqual(len(read_document(Path(self.directory.name) / "commands.before-import.json")[0]), 2)

    def test_drag_in_group_moves_only_visible_rows_in_both_directions(self):
        window = self.window
        window.populate([Command(name="甲", group="接口板"), Command(name="GPU1", group="GPU"),
                         Command(name="乙", group="接口板"), Command(name="GPU2", group="GPU"),
                         Command(name="丙", group="接口板")])
        self.select_group("接口板")
        target = window.table.visualRect(window.table.model().index(0, 1)).center()
        event = QDropEvent(QPointF(target), Qt.DropAction.CopyAction | Qt.DropAction.MoveAction, QMimeData(),
                           Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        window.table._drag_row = 4
        with patch.object(QDropEvent, "source", return_value=window.table), \
                patch.object(window.table, "dropIndicatorPosition",
                             return_value=QAbstractItemView.DropIndicatorPosition.BelowItem):
            window.table.dropEvent(event)
        self.app.processEvents()
        self.assertEqual([command.name for command in window.commands()], ["甲", "GPU1", "丙", "GPU2", "乙"])
        target = window.table.visualRect(window.table.model().index(4, 1)).center()
        event = QDropEvent(QPointF(target), Qt.DropAction.CopyAction | Qt.DropAction.MoveAction, QMimeData(),
                           Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        window.table._drag_row = 0
        with patch.object(QDropEvent, "source", return_value=window.table), \
                patch.object(window.table, "dropIndicatorPosition",
                             return_value=QAbstractItemView.DropIndicatorPosition.BelowItem):
            window.table.dropEvent(event)
        self.app.processEvents()
        self.assertEqual([command.name for command in window.commands()], ["丙", "GPU1", "乙", "GPU2", "甲"])

    def test_individual_button_and_note_persistence_after_reopening(self):
        window = self.window
        window.table.item(0, 1).setText("查询温度")
        window.table.item(0, 5).setText("返回单位为 0.1 摄氏度")
        window.table.item(1, 2).setText("1ABCDE")
        window.table.cellWidget(1, 3).setCurrentIndex(1)
        self.connect_simulation()
        window.table.cellWidget(1, 8).click()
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

    def test_reply_settings_dialog_copy_reorder_and_reopen_preserve_configuration(self):
        window = self.window
        dialog = ReplyDialog(window.command(0), window)
        dialog.enabled.setChecked(True)
        dialog.reply_id.setText("201")
        dialog.data.setText("01 ??")
        dialog.timeout.setText("200")
        dialog.maximum.setText("0")
        dialog.validate_and_accept()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        with patch.object(ReplyDialog, "exec", return_value=QDialog.DialogCode.Accepted), \
                patch.object(ReplyDialog, "values", return_value=dialog.values()):
            window.table.cellWidget(0, 7).click()
        self.assertTrue(window.command(0).reply_enabled)
        self.assertIn("201", window.table.cellWidget(0, 7).text())
        window.table.selectRow(0)
        window.copy_command()
        self.assertEqual(window.command(1).reply_policy(), window.command(0).reply_policy())
        window.move_command(1, 2)
        self.assertEqual(window.command(2).reply_data, "01 ??")
        window.close()
        self.window = MainWindow(Path(self.directory.name))
        self.assertEqual(self.window.command(2).reply_timeout_ms, "200")
        self.assertFalse(self.window._retry_tasks)

    def test_simulated_matching_echo_stops_after_one_transmission(self):
        window = self.window
        window.populate([Command(reply_enabled=True, reply_id="100", reply_data="00", reply_timeout_ms="100")])
        self.connect_simulation()
        window.table.cellWidget(0, 8).click()
        self.wait_until(lambda: window.tx_count == 1 and not window._retry_tasks)
        QTest.qWait(150)
        self.assertEqual(window.tx_count, 1)
        self.assertTrue(any("收到匹配应答" in window.logs.item(row, 6).text()
                            for row in range(window.logs.rowCount())))
        self.assertEqual(window.table.cellWidget(0, 8).text(), "发送")
        self.assertFalse(window.stop_retries_button.isEnabled())

    def test_retry_waits_for_specific_response_and_stops_without_extra_send(self):
        from can_tool.models import Frame
        window = self.window
        backend = ControlledBackend()
        window.populate([Command(reply_enabled=True, reply_id="201", reply_data="01 ??", reply_timeout_ms="60")])
        with patch("can_tool.worker.create_backend", return_value=backend):
            self.connect_simulation()
        window.send_row(0)
        self.wait_until(lambda: window.tx_count >= 2)
        backend.pending.append((Frame(0x201, b"\x02\x77"), False))
        self.wait_until(lambda: window.rx_count == 1)
        self.assertTrue(window._retry_tasks)
        self.assertIn("停止", window.table.cellWidget(0, 8).text())
        backend.pending.append((Frame(0x201, b"\x01\x77"), False))
        self.wait_until(lambda: not window._retry_tasks)
        sent = len(backend.sent)
        QTest.qWait(120)
        self.assertEqual(len(backend.sent), sent)

    def test_retry_survives_tab_switch_and_stops_on_edit_manual_stop_and_disconnect(self):
        window = self.window
        backend = ControlledBackend()
        window.populate([Command(group="接口板", reply_enabled=True, reply_id="201", reply_timeout_ms="50"),
                         Command(group="GPU", reply_enabled=True, reply_id="202", reply_timeout_ms="50")])
        self.select_group("接口板")
        with patch("can_tool.worker.create_backend", return_value=backend):
            self.connect_simulation()
        window.send_row(0)
        self.wait_until(lambda: window.tx_count >= 2)
        self.select_group("GPU")
        self.assertTrue(window._retry_tasks)
        window.stop_retries_button.click()
        self.wait_until(lambda: not window.worker.retry_jobs)
        stopped = len(backend.sent)
        QTest.qWait(100)
        self.assertEqual(len(backend.sent), stopped)
        window.send_row(1)
        self.wait_until(lambda: bool(window.worker.retry_jobs))
        window.table.cellWidget(1, 8).click()
        self.wait_until(lambda: not window.worker.retry_jobs)
        self.assertFalse(window._retry_tasks)
        window.send_row(1)
        self.wait_until(lambda: bool(window.worker.retry_jobs))
        window.table.item(1, 5).setText("编辑时停止")
        self.wait_until(lambda: not window.worker.retry_jobs)
        window.send_row(1)
        self.wait_until(lambda: bool(window.worker.retry_jobs))
        window.connect_button.click()
        self.wait_until(lambda: not window._connected)
        self.assertFalse(window._retry_tasks)
        self.assertFalse(window.worker.retry_jobs)

    def test_overlapping_reply_rules_and_periodic_mode_are_rejected_before_send(self):
        window = self.window
        window.populate([Command(reply_enabled=True, reply_id="201"), Command(reply_enabled=True, reply_id="201")])
        self.connect_simulation()
        with patch.object(QMessageBox, "warning") as warning:
            window.send_checked()
            warning.assert_called_once()
        self.assertEqual(window.tx_count, 0)
        self.assertFalse(window._retry_tasks)
        with patch.object(QMessageBox, "warning") as warning:
            window.toggle_periodic()
            warning.assert_called_once()
        self.assertFalse(window.periodic_timer.isActive())

    @unittest.skipUnless(os.name == "nt" and PYTHON32.is_file(), "Requires 32-bit helper runtime")
    def test_reply_matching_works_through_32_bit_bridge(self):
        window = self.window
        backend = BridgeBackend(simulation=True)
        window.populate([Command(reply_enabled=True, reply_id="100", reply_data="??", reply_timeout_ms="150")])
        with patch("can_tool.worker.create_backend", return_value=backend):
            self.connect_simulation()
        window.send_checked()
        self.wait_until(lambda: window.tx_count == 1 and not window._retry_tasks)
        self.assertTrue(any("收到匹配应答" in window.logs.item(row, 6).text()
                            for row in range(window.logs.rowCount())))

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
        window.table.cellWidget(0, 8).click()
        self.wait_until(lambda: window.tx_count == 1 and window.rx_count == 1)
        window.table.item(0, 6).setText("30")
        window.periodic_button.click()
        self.wait_until(lambda: window.tx_count >= 3)
        window.connect_button.click()
        self.wait_until(lambda: not window._connected)
        self.assertFalse(window.periodic_timer.isActive())
        self.assertIsNone(backend.process)
        self.assertIsNotNone(process.poll())

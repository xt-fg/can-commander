import csv
from pathlib import Path
import shutil
import time

from PySide6.QtCore import QMetaObject, QThread, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QMainWindow, QMessageBox, QPushButton,
    QSpinBox, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .models import Command
from .sdk_paths import default_dll_path
from .storage import read_document, write_document
from .worker import CANWorker


class MainWindow(QMainWindow):
    request_connect = Signal(dict)
    request_disconnect = Signal()
    request_send = Signal(list)

    def __init__(self, data_dir):
        super().__init__()
        self.setFont(QFont("Microsoft YaHei UI", 9))
        self.setWindowTitle("CAN 指令工具 · CANalyst-II")
        self.resize(1240, 800)
        self.data_path = Path(data_dir) / "commands.json"
        self._loading = True
        self._connected = False
        self._connecting = False
        self._send_pending = False
        self._save_blocked = False
        self._jobs = []
        self.tx_count = self.rx_count = 0
        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(350)
        self.save_timer.timeout.connect(self.save)
        self.periodic_timer = QTimer(self)
        self.periodic_timer.setInterval(10)
        self.periodic_timer.timeout.connect(self.periodic_tick)
        self.build_ui()
        self.thread = QThread(self)
        self.worker = CANWorker()
        self.worker.moveToThread(self.thread)
        self.thread.finished.connect(self.worker.deleteLater)
        self.request_connect.connect(self.worker.connect_device)
        self.request_disconnect.connect(self.worker.disconnect_device)
        self.request_send.connect(self.worker.send_batch)
        self.worker.connection_changed.connect(self.connection_changed)
        self.worker.events.connect(self.append_events)
        self.worker.error.connect(self.worker_error)
        self.worker.batch_finished.connect(self.batch_finished)
        self.thread.start()
        load_error = None
        commands = [Command("示例：读取状态", "101", "01 00", "演示指令，请按设备协议修改"),
                    Command("示例：心跳", "301", "00", "演示指令，请按设备协议修改", enabled=False)]
        settings = {}
        if self.data_path.exists():
            try:
                commands, settings = read_document(self.data_path)
            except (OSError, ValueError) as exc:
                commands = []
                self._save_blocked = True
                load_error = str(exc)
        self.apply_settings(settings)
        self.populate(commands)
        self._loading = False
        self.update_connection_controls()
        self.statusBar().showMessage(f"指令保存位置：{self.data_path}")
        if load_error:
            QTimer.singleShot(0, lambda: QMessageBox.warning(
                self, "指令文件读取失败",
                f"{load_error}\n\n原文件已保留，自动保存已暂停。请修复文件后重启，或导入有效指令集。\n{self.data_path}"))
        else:
            self.save_timer.start()

    @staticmethod
    def button(text, callback, layout=None):
        button = QPushButton(text)
        button.clicked.connect(callback)
        if layout is not None:
            layout.addWidget(button)
        return button

    def build_ui(self):
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(18, 16, 18, 12)
        layout.setSpacing(12)
        title = QLabel("CAN 指令工作台")
        title.setStyleSheet("font-size: 23px; font-weight: 600;")
        layout.addWidget(title)
        connection = QHBoxLayout()
        self.backend = QComboBox()
        self.backend.addItem("模拟设备", "simulation")
        self.backend.addItem("CANalyst-II", "controlcan")
        connection.addWidget(QLabel("设备"))
        connection.addWidget(self.backend)
        self.device_index = QSpinBox()
        self.device_index.setRange(0, 31)
        connection.addWidget(QLabel("设备索引"))
        connection.addWidget(self.device_index)
        self.channel = QComboBox()
        self.channel.addItems(["CAN1", "CAN2"])
        connection.addWidget(QLabel("通道"))
        connection.addWidget(self.channel)
        self.baudrate = QComboBox()
        for rate in (125, 250, 500, 1000):
            self.baudrate.addItem(f"{rate} kbit/s", rate)
        self.baudrate.setCurrentIndex(2)
        connection.addWidget(QLabel("波特率"))
        connection.addWidget(self.baudrate)
        connection.addStretch()
        self.connection_status = QLabel("未连接")
        connection.addWidget(self.connection_status)
        self.connect_button = self.button("连接", self.toggle_connection, connection)
        layout.addLayout(connection)
        sdk = QHBoxLayout()
        sdk.addWidget(QLabel("厂家 SDK"))
        self.dll_path = QLineEdit(default_dll_path())
        self.dll_path.setPlaceholderText("选择厂家 ControlCAN.dll（自动适配 32 / 64 位）")
        sdk.addWidget(self.dll_path)
        self.browse_button = self.button("选择 DLL", self.browse_dll, sdk)
        layout.addLayout(sdk)

        commands_panel = QWidget()
        command_layout = QVBoxLayout(commands_panel)
        command_layout.setContentsMargins(0, 0, 0, 0)
        toolbar = QHBoxLayout()
        self.button("＋ 新增", self.add_command, toolbar)
        self.button("复制", self.copy_command, toolbar)
        self.button("删除", self.delete_commands, toolbar)
        self.import_button = self.button("导入", self.import_commands, toolbar)
        self.button("导出", self.export_commands, toolbar)
        toolbar.addStretch()
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索名称、ID 或备注")
        self.search.setMaximumWidth(250)
        self.search.textChanged.connect(self.filter_rows)
        toolbar.addWidget(self.search)
        command_layout.addLayout(toolbar)
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(["勾选", "指令名称", "CAN ID · HEX", "帧格式", "数据 · HEX", "备注", "周期 · ms", "操作"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setDefaultSectionSize(40)
        widths = [52, 180, 110, 90, 190, 260, 95, 80]
        for column, width in enumerate(widths):
            self.table.setColumnWidth(column, width)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.table.itemChanged.connect(self.changed)
        command_layout.addWidget(self.table)
        sending = QHBoxLayout()
        self.batch_button = self.button("发送勾选指令", self.send_checked, sending)
        self.periodic_button = self.button("开始周期发送", self.toggle_periodic, sending)
        sending.addWidget(QLabel("双击单元格编辑；ID 和数据均为十六进制；数据长度自动计算"))
        sending.addStretch()
        command_layout.addLayout(sending)

        logs_panel = QWidget()
        logs_layout = QVBoxLayout(logs_panel)
        logs_layout.setContentsMargins(0, 0, 0, 0)
        logs_toolbar = QHBoxLayout()
        self.counters = QLabel("收发日志   TX 0 / RX 0")
        logs_toolbar.addWidget(self.counters)
        logs_toolbar.addStretch()
        self.autoscroll = QCheckBox("自动滚动")
        self.autoscroll.setChecked(True)
        logs_toolbar.addWidget(self.autoscroll)
        self.button("导出日志", self.export_logs, logs_toolbar)
        self.button("清空", self.clear_logs, logs_toolbar)
        logs_layout.addLayout(logs_toolbar)
        self.logs = QTableWidget(0, 7)
        self.logs.setHorizontalHeaderLabels(["时间", "方向", "CAN ID", "帧格式", "字节数", "数据 · HEX", "说明"])
        self.logs.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.logs.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.logs.setAlternatingRowColors(True)
        self.logs.verticalHeader().hide()
        for column, width in enumerate([125, 60, 105, 85, 65, 215, 300]):
            self.logs.setColumnWidth(column, width)
        self.logs.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        logs_layout.addWidget(self.logs)
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(commands_panel)
        splitter.addWidget(logs_panel)
        splitter.setSizes([400, 240])
        layout.addWidget(splitter)
        self.setCentralWidget(central)
        self.setStyleSheet("""
            QMainWindow { background: #f5f7fa; }
            QPushButton { padding: 7px 12px; }
            QLineEdit, QComboBox, QSpinBox { padding: 5px; }
            QTableWidget { background: white; gridline-color: #e5e9ef; }
            QHeaderView::section { padding: 7px; border: 0; background: #e9edf4; }
        """)
        self.backend.currentIndexChanged.connect(self.settings_changed)
        self.device_index.valueChanged.connect(self.changed)
        self.channel.currentIndexChanged.connect(self.changed)
        self.baudrate.currentIndexChanged.connect(self.changed)
        self.dll_path.textChanged.connect(self.changed)

    def settings(self):
        return {"backend": self.backend.currentData(), "device_index": self.device_index.value(),
                "channel": self.channel.currentIndex(), "baudrate": self.baudrate.currentData(),
                "dll_path": self.dll_path.text().strip()}

    def apply_settings(self, settings):
        if settings.get("backend") == "controlcan":
            self.backend.setCurrentIndex(1)
        if type(settings.get("device_index")) is int:
            self.device_index.setValue(settings["device_index"])
        if settings.get("channel") in (0, 1):
            self.channel.setCurrentIndex(settings["channel"])
        baud_index = self.baudrate.findData(settings.get("baudrate", 500))
        if baud_index >= 0:
            self.baudrate.setCurrentIndex(baud_index)
        if isinstance(settings.get("dll_path"), str):
            saved_path = settings["dll_path"]
            old_default = Path(__file__).resolve().parent.parent / "sdk" / "ControlCAN.dll"
            if saved_path and (Path(saved_path).is_file() or Path(saved_path) != old_default):
                self.dll_path.setText(saved_path)

    def populate(self, commands):
        previous = self._loading
        self._loading = True
        self.table.setRowCount(0)
        for command in commands:
            row = self.table.rowCount()
            self.table.insertRow(row)
            enabled = QTableWidgetItem()
            enabled.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
            enabled.setCheckState(Qt.CheckState.Checked if command.enabled else Qt.CheckState.Unchecked)
            self.table.setItem(row, 0, enabled)
            for column, value in ((1, command.name), (2, command.can_id), (4, command.data), (5, command.note), (6, command.period_ms)):
                self.table.setItem(row, column, QTableWidgetItem(value))
            frame_type = QComboBox()
            frame_type.addItems(["标准帧", "扩展帧"])
            frame_type.setCurrentIndex(int(command.extended))
            frame_type.currentIndexChanged.connect(self.changed)
            self.table.setCellWidget(row, 3, frame_type)
            send = QPushButton("发送")
            send.clicked.connect(lambda _checked=False, button=send: self.send_row(self.table.indexAt(button.pos()).row()))
            send.setEnabled(self._connected)
            self.table.setCellWidget(row, 7, send)
        self._loading = previous
        self.filter_rows()

    def command(self, row):
        return Command(name=self.table.item(row, 1).text(), can_id=self.table.item(row, 2).text(),
                       data=self.table.item(row, 4).text(), note=self.table.item(row, 5).text(),
                       extended=bool(self.table.cellWidget(row, 3).currentIndex()),
                       enabled=self.table.item(row, 0).checkState() == Qt.CheckState.Checked,
                       period_ms=self.table.item(row, 6).text())

    def commands(self):
        return [self.command(row) for row in range(self.table.rowCount())]

    def changed(self, *_):
        if self._loading:
            return
        self.stop_periodic()
        self.save_timer.start()
        self.filter_rows()

    def settings_changed(self, *_):
        self.update_connection_controls()
        self.changed()

    def save(self):
        if self._save_blocked:
            self.statusBar().showMessage("原文件读取失败，自动保存已暂停；请导入有效指令集或修复文件")
            return
        try:
            write_document(self.data_path, self.commands(), self.settings())
            self.statusBar().showMessage(f"已自动保存 · {self.data_path}")
        except (OSError, ValueError) as exc:
            self.statusBar().showMessage(f"保存失败：{exc}")
            self.append_log(["", "错误", "", "", "", "", f"保存失败：{exc}"])

    def filter_rows(self):
        text = self.search.text().strip().casefold()
        for row in range(self.table.rowCount()):
            fields = [self.table.item(row, column) for column in (1, 2, 5)]
            self.table.setRowHidden(row, bool(text) and not any(text in item.text().casefold() for item in fields if item))

    def add_command(self):
        self.populate(self.commands() + [Command()])
        self.changed()
        row = self.table.rowCount() - 1
        self.table.selectRow(row)
        self.table.scrollToItem(self.table.item(row, 1))

    def copy_command(self):
        row = self.table.currentRow()
        if row < 0:
            return
        commands = self.commands()
        copy = self.command(row)
        copy.name += "（副本）"
        commands.insert(row + 1, copy)
        self.populate(commands)
        self.table.selectRow(row + 1)
        self.changed()

    def delete_commands(self):
        rows = {index.row() for index in self.table.selectionModel().selectedRows()}
        if rows:
            self.populate([command for row, command in enumerate(self.commands()) if row not in rows])
            self.changed()

    def browse_dll(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择厂家 CAN SDK", self.dll_path.text(), "DLL (*.dll)")
        if path:
            self.dll_path.setText(path)

    def update_connection_controls(self):
        for widget in (self.backend, self.device_index, self.channel, self.baudrate, self.import_button):
            widget.setEnabled(not self._connected and not self._connecting)
        real = self.backend.currentData() == "controlcan"
        self.dll_path.setEnabled(not self._connected and not self._connecting and real)
        self.browse_button.setEnabled(not self._connected and not self._connecting and real)
        self.batch_button.setEnabled(self._connected)
        self.periodic_button.setEnabled(self._connected)
        for row in range(self.table.rowCount()):
            self.table.cellWidget(row, 7).setEnabled(self._connected)

    def toggle_connection(self):
        self.connect_button.setEnabled(False)
        if self._connected:
            self.stop_periodic()
            self.request_disconnect.emit()
        else:
            self._connecting = True
            self.update_connection_controls()
            self.connection_status.setText("正在连接…")
            self.request_connect.emit(self.settings())

    def connection_changed(self, connected, message):
        self._connected = connected
        self._connecting = False
        self.connect_button.setEnabled(True)
        self.connect_button.setText("断开" if connected else "连接")
        self.connection_status.setText(message if connected else "未连接")
        self.connection_status.setStyleSheet("color: #137c55;" if connected else "color: #677487;")
        if not connected:
            self.stop_periodic()
        self.update_connection_controls()
        self.append_log(["", "系统", "", "", "", "", message])
        self.statusBar().showMessage(message)

    def validated_items(self, rows):
        items = []
        for row in rows:
            command = self.command(row)
            try:
                items.append((command.name or f"第 {row + 1} 条指令", command.frame()))
            except ValueError as exc:
                self.table.selectRow(row)
                raise ValueError(f"第 {row + 1} 行 · {command.name}：{exc}") from exc
        return items

    def submit(self, items):
        if not self._connected or self._send_pending:
            return False
        self._send_pending = True
        self.request_send.emit(items)
        return True

    def send_row(self, row):
        if row < 0 or not self._connected:
            return
        try:
            if not self.submit(self.validated_items([row])):
                self.statusBar().showMessage("上一批指令仍在发送，请稍后重试")
        except ValueError as exc:
            QMessageBox.warning(self, "指令格式错误", str(exc))

    def checked_rows(self):
        return [row for row in range(self.table.rowCount()) if self.command(row).enabled]

    def send_checked(self):
        rows = self.checked_rows()
        if not rows:
            self.statusBar().showMessage("请先勾选需要发送的指令")
            return
        try:
            if not self.submit(self.validated_items(rows)):
                self.statusBar().showMessage("上一批指令仍在发送，请稍后重试")
        except ValueError as exc:
            QMessageBox.warning(self, "指令格式错误", str(exc))

    def toggle_periodic(self):
        if self.periodic_timer.isActive():
            self.stop_periodic()
            return
        if not self._connected:
            return
        rows = self.checked_rows()
        try:
            items = self.validated_items(rows)
            now = time.monotonic()
            jobs = []
            for row, item in zip(rows, items):
                interval = self.command(row).interval() / 1000
                jobs.append([item, interval, now])
            if not jobs:
                self.statusBar().showMessage("请先勾选需要周期发送的指令")
                return
            self._jobs = jobs
            self.periodic_button.setText("停止周期发送")
            self.periodic_timer.start()
        except ValueError as exc:
            QMessageBox.warning(self, "周期发送设置错误", str(exc))

    def periodic_tick(self):
        if self._send_pending or not self._connected:
            return
        now = time.monotonic()
        due = []
        for job in self._jobs:
            if now >= job[2]:
                due.append(job[0])
                job[2] = now + job[1]
        if due:
            self.submit(due)

    def stop_periodic(self):
        self.periodic_timer.stop()
        self._jobs = []
        self.periodic_button.setText("开始周期发送")

    def batch_finished(self):
        self._send_pending = False

    def worker_error(self, message):
        self.stop_periodic()
        self.append_log(["", "错误", "", "", "", "", message])
        self.statusBar().showMessage(message)

    def append_events(self, events):
        for stamp, direction, frame, name, remote in events:
            if direction == "TX":
                self.tx_count += 1
            else:
                self.rx_count += 1
            self.append_log([stamp, direction, f"{frame.can_id:08X}" if frame.extended else f"{frame.can_id:03X}",
                             "扩展帧" if frame.extended else "标准帧", str(len(frame.data)),
                             "" if remote else frame.data.hex(" ").upper(),
                             "远程帧" if remote else (f"{name} · 已提交适配器" if direction == "TX" else "")])
        self.counters.setText(f"收发日志   TX {self.tx_count} / RX {self.rx_count}")

    def append_log(self, values):
        if self.logs.rowCount() >= 1500:
            self.logs.removeRow(0)
        row = self.logs.rowCount()
        self.logs.insertRow(row)
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            if values[1] == "错误":
                item.setForeground(QColor("#b42318"))
            self.logs.setItem(row, column, item)
        if self.autoscroll.isChecked():
            self.logs.scrollToBottom()

    def clear_logs(self):
        self.logs.setRowCount(0)
        self.tx_count = self.rx_count = 0
        self.counters.setText("收发日志   TX 0 / RX 0")

    def import_commands(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入指令集（替换当前指令表）", "", "JSON (*.json)")
        if not path:
            return
        try:
            commands, _settings = read_document(path)
            # Keep an export of the current document before replacing its commands.
            if not self._save_blocked:
                write_document(self.data_path.with_name("commands.before-import.json"), self.commands(), self.settings())
            elif self.data_path.exists():
                shutil.copy2(self.data_path, self.data_path.with_name("commands.before-import.json"))
            self.stop_periodic()
            self.populate(commands)
            self._save_blocked = False
            self.changed()
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "导入失败", str(exc))

    def export_commands(self):
        path, _ = QFileDialog.getSaveFileName(self, "导出指令集", "CAN指令.json", "JSON (*.json)")
        if path:
            try:
                write_document(path, self.commands(), self.settings())
                self.statusBar().showMessage(f"已导出 · {path}")
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self, "导出失败", str(exc))

    def export_logs(self):
        path, _ = QFileDialog.getSaveFileName(self, "导出当前日志", "CAN日志.csv", "CSV (*.csv)")
        if path:
            try:
                with open(path, "w", encoding="utf-8-sig", newline="") as stream:
                    writer = csv.writer(stream)
                    writer.writerow([self.logs.horizontalHeaderItem(col).text() for col in range(self.logs.columnCount())])
                    for row in range(self.logs.rowCount()):
                        writer.writerow([self.logs.item(row, col).text() for col in range(self.logs.columnCount())])
                self.statusBar().showMessage(f"已导出 · {path}")
            except OSError as exc:
                QMessageBox.warning(self, "日志导出失败", str(exc))

    def closeEvent(self, event):
        self.stop_periodic()
        self.save_timer.stop()
        self.save()
        QMetaObject.invokeMethod(self.worker, "disconnect_device", Qt.ConnectionType.BlockingQueuedConnection)
        self.thread.quit()
        self.thread.wait()
        event.accept()

import csv
from pathlib import Path
import shutil
import time

from PySide6.QtCore import QMetaObject, QThread, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout,
    QHeaderView, QInputDialog, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
    QPushButton, QSpinBox, QSplitter, QTabBar, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from .models import Command, SendRequest, normalize_group_name
from .sdk_paths import default_dll_path, resolve_saved_dll_path
from .storage import read_document, write_document
from .worker import CANWorker


REPLY_FIELDS = ("reply_enabled", "reply_id", "reply_extended", "reply_data", "reply_timeout_ms", "reply_max_attempts")
REPLY_ROLE = int(Qt.ItemDataRole.UserRole) + 1


class ReplyDialog(QDialog):
    def __init__(self, command, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"应答重发设置 · {command.name}")
        self.setMinimumWidth(490)
        layout = QVBoxLayout(self)
        self.enabled = QCheckBox("启用：点击发送后，未收到匹配应答就自动重发")
        self.enabled.setChecked(command.reply_enabled)
        layout.addWidget(self.enabled)
        form = QFormLayout()
        self.reply_id = QLineEdit(command.reply_id)
        self.reply_id.setPlaceholderText("如 201；填 * 表示任意 ID / 帧格式")
        form.addRow("应答 CAN ID · HEX", self.reply_id)
        self.extended = QComboBox()
        self.extended.addItems(["标准帧", "扩展帧"])
        self.extended.setCurrentIndex(int(command.reply_extended))
        form.addRow("应答帧格式", self.extended)
        self.data = QLineEdit(command.reply_data)
        self.data.setPlaceholderText("留空匹配任意数据；如 01 ?? FF")
        form.addRow("应答数据 · HEX", self.data)
        self.timeout = QLineEdit(command.reply_timeout_ms)
        form.addRow("等待 / 重发间隔 · ms", self.timeout)
        self.maximum = QLineEdit(command.reply_max_attempts)
        form.addRow("最大发送次数", self.maximum)
        layout.addLayout(form)
        hint = QLabel("0 次表示无限重发，次数包含首次发送。\n"
                      "数据非空时必须长度一致；?? 匹配任意一个字节。远程帧不算应答。\n"
                      "ID 为 * 且数据留空时，收到任意数据帧即停止。")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("保存设置")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self.validate_and_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.enabled.toggled.connect(self.update_fields)
        self.reply_id.textChanged.connect(self.update_fields)
        self.update_fields()

    def update_fields(self, *_):
        enabled = self.enabled.isChecked()
        for widget in (self.reply_id, self.data, self.timeout, self.maximum):
            widget.setEnabled(enabled)
        self.extended.setEnabled(enabled and self.reply_id.text().strip() != "*")

    def values(self):
        return dict(reply_enabled=self.enabled.isChecked(), reply_id=self.reply_id.text(),
                    reply_extended=bool(self.extended.currentIndex()), reply_data=self.data.text(),
                    reply_timeout_ms=self.timeout.text(), reply_max_attempts=self.maximum.text())

    def validate_and_accept(self):
        try:
            Command(**self.values()).reply_policy()
        except ValueError as exc:
            QMessageBox.warning(self, "应答设置错误", str(exc))
            return
        self.accept()


class CommandTable(QTableWidget):
    rows_moved = Signal(int, int)

    def __init__(self):
        super().__init__(0, 9)
        self._drag_row = -1

    def mousePressEvent(self, event):
        self._drag_row = self.indexAt(event.position().toPoint()).row()
        super().mousePressEvent(event)

    def dropEvent(self, event):
        source = self._drag_row
        if event.source() is not self or source < 0:
            event.ignore()
            return
        row = self.indexAt(event.position().toPoint()).row()
        position = self.dropIndicatorPosition()
        visible = [index for index in range(self.rowCount()) if not self.isRowHidden(index)]
        if source not in visible:
            event.ignore()
            return
        if position == QAbstractItemView.DropIndicatorPosition.OnViewport:
            destination = len(visible)
        elif row not in visible:
            event.ignore()
            return
        else:
            destination = visible.index(row) + int(position == QAbstractItemView.DropIndicatorPosition.BelowItem)
        if visible.index(source) < destination:
            destination -= 1
        destination = visible[destination]
        if destination == source:
            event.ignore()
            return
        # We reorder the commands ourselves. Do not let Qt delete the source row
        # after the drop, and rebuild only after its drag handling has finished.
        event.accept()
        event.setDropAction(Qt.DropAction.CopyAction)
        QTimer.singleShot(0, lambda: self.rows_moved.emit(source, destination))


class MainWindow(QMainWindow):
    request_connect = Signal(dict)
    request_disconnect = Signal()
    request_send = Signal(list)
    request_stop_retries = Signal()
    request_stop_retry = Signal(int)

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
        self._retry_tasks = {}
        self._retry_token = 0
        self.groups = ["接口板", "存储", "GPU"]
        self._active_group = None
        self._periodic_scope = ""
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
        self.request_stop_retries.connect(self.worker.stop_retries)
        self.request_stop_retry.connect(self.worker.stop_retry)
        self.worker.connection_changed.connect(self.connection_changed)
        self.worker.events.connect(self.append_events)
        self.worker.error.connect(self.worker_error)
        self.worker.batch_finished.connect(self.batch_finished)
        self.worker.retry_changed.connect(self.retry_changed)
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
        self.apply_groups(settings, commands)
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
    def button(text, callback, layout=None, role=None):
        button = QPushButton(text)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        if role:
            button.setProperty("role", role)
        button.clicked.connect(callback)
        if layout is not None:
            layout.addWidget(button)
        return button

    def build_ui(self):
        central = QWidget()
        central.setObjectName("workspace")
        layout = QVBoxLayout(central)
        layout.setContentsMargins(16, 14, 16, 10)
        layout.setSpacing(10)

        connection_card = QFrame()
        connection_card.setObjectName("card")
        connection_card_layout = QVBoxLayout(connection_card)
        connection_card_layout.setContentsMargins(14, 12, 14, 12)
        connection_card_layout.setSpacing(10)
        connection = QHBoxLayout()
        connection.setSpacing(8)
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
        self.connection_status.setObjectName("connectionStatus")
        connection.addWidget(self.connection_status)
        self.connect_button = self.button("连接", self.toggle_connection, connection, "primary")
        self.connect_button.setMinimumWidth(82)
        connection_card_layout.addLayout(connection)
        sdk = QHBoxLayout()
        sdk.setSpacing(8)
        sdk.addWidget(QLabel("厂家 SDK"))
        self.dll_path = QLineEdit(default_dll_path())
        self.dll_path.setPlaceholderText("选择厂家 ControlCAN.dll（自动适配 32 / 64 位）")
        sdk.addWidget(self.dll_path)
        self.browse_button = self.button("选择 DLL", self.browse_dll, sdk)
        connection_card_layout.addLayout(sdk)
        layout.addWidget(connection_card)

        commands_panel = QFrame()
        commands_panel.setObjectName("card")
        command_layout = QVBoxLayout(commands_panel)
        command_layout.setContentsMargins(12, 10, 12, 12)
        command_layout.setSpacing(10)
        group_bar = QHBoxLayout()
        group_bar.setSpacing(6)
        self.group_tabs = QTabBar()
        self.group_tabs.setObjectName("groupTabs")
        self.group_tabs.setExpanding(False)
        self.group_tabs.setDrawBase(False)
        self.group_tabs.setMovable(True)
        self.group_tabs.setUsesScrollButtons(True)
        self.group_tabs.currentChanged.connect(self.group_changed)
        self.group_tabs.tabMoved.connect(self.group_tab_moved)
        self.group_tabs.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.group_tabs.customContextMenuRequested.connect(self.group_context_menu)
        group_bar.addWidget(self.group_tabs, 1)
        self.button("＋ 分组", self.add_group, group_bar)
        self.manage_group_button = self.button("管理分组", lambda: None, group_bar)
        group_menu = QMenu(self.manage_group_button)
        self.rename_group_action = group_menu.addAction("重命名当前分组", self.rename_group)
        self.delete_group_action = group_menu.addAction("删除当前分组（指令移至未分类）", self.delete_group)
        self.manage_group_button.setMenu(group_menu)
        command_layout.addLayout(group_bar)
        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)
        self.button("＋ 新增", self.add_command, toolbar, "primary")
        self.button("复制", self.copy_command, toolbar)
        self.button("删除", self.delete_commands, toolbar)
        self.move_group_button = self.button("移动到分组", self.move_selected_commands, toolbar)
        self.move_group_button.setToolTip("选中表格行后移动；Ctrl / Shift 可多选，勾选框用于发送")
        self.import_button = self.button("导入", self.import_commands, toolbar)
        self.export_button = self.button("导出", lambda: None, toolbar)
        export_menu = QMenu(self.export_button)
        export_menu.addAction("导出当前分组", lambda: self.export_commands())
        export_menu.addAction("导出全部分组", lambda: self.export_commands(all_groups=True))
        self.export_button.setMenu(export_menu)
        toolbar.addStretch()
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索名称、ID 或备注")
        self.search.setMaximumWidth(250)
        self.search.textChanged.connect(self.filter_rows)
        toolbar.addWidget(self.search)
        command_layout.addLayout(toolbar)
        self.table = CommandTable()
        self.table.setHorizontalHeaderLabels(["勾选", "指令名称", "CAN ID · HEX", "帧格式", "数据 · HEX", "备注", "周期 · ms", "应答重发", "操作"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setDragEnabled(True)
        self.table.setAcceptDrops(True)
        self.table.setDropIndicatorShown(True)
        self.table.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.table.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.table.setDragDropOverwriteMode(False)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setDefaultSectionSize(42)
        self.table.horizontalHeader().setHighlightSections(False)
        widths = [52, 160, 110, 90, 170, 160, 95, 145, 90]
        for column, width in enumerate(widths):
            self.table.setColumnWidth(column, width)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.table.itemChanged.connect(self.changed)
        self.table.itemSelectionChanged.connect(self.update_move_button)
        self.table.rows_moved.connect(self.move_command)
        command_layout.addWidget(self.table)
        sending = QHBoxLayout()
        sending.setSpacing(8)
        self.batch_button = self.button("发送勾选指令", self.send_checked, sending, "primary")
        self.periodic_button = self.button("开始周期发送", self.toggle_periodic, sending)
        self.stop_retries_button = self.button("停止应答重发", self.stop_retries, sending)
        self.stop_retries_button.setEnabled(False)
        self.scope_label = QLabel()
        self.scope_label.setObjectName("hint")
        sending.addWidget(self.scope_label)
        sending.addStretch()
        self.periodic_status = QLabel("周期发送未启动")
        self.periodic_status.setObjectName("periodicStatus")
        sending.addWidget(self.periodic_status)
        command_layout.addLayout(sending)

        logs_panel = QFrame()
        logs_panel.setObjectName("card")
        logs_layout = QVBoxLayout(logs_panel)
        logs_layout.setContentsMargins(12, 10, 12, 12)
        logs_layout.setSpacing(8)
        logs_toolbar = QHBoxLayout()
        logs_toolbar.setSpacing(8)
        logs_title = QLabel("收发日志")
        logs_title.setObjectName("sectionTitle")
        logs_toolbar.addWidget(logs_title)
        self.counters = QLabel()
        self.counters.setTextFormat(Qt.TextFormat.RichText)
        self.update_counters()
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
        self.logs.setAlternatingRowColors(False)
        self.logs.setShowGrid(False)
        self.logs.verticalHeader().hide()
        self.logs.verticalHeader().setDefaultSectionSize(32)
        self.logs.horizontalHeader().setHighlightSections(False)
        for column, width in enumerate([125, 70, 105, 85, 65, 215, 300]):
            self.logs.setColumnWidth(column, width)
        self.logs.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        logs_layout.addWidget(self.logs)
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(commands_panel)
        splitter.addWidget(logs_panel)
        splitter.setSizes([450, 240])
        layout.addWidget(splitter)
        self.setCentralWidget(central)
        self.setStyleSheet("""
            QMainWindow, QWidget#workspace { background: #f3f6fb; }
            QFrame#card {
                background: #ffffff;
                border: 1px solid #e2e8f0;
                border-radius: 10px;
            }
            QLabel { color: #344054; background: transparent; }
            QLabel#sectionTitle { color: #101828; font-size: 14px; font-weight: 600; }
            QLabel#hint { color: #98a2b3; font-size: 12px; }
            QLabel#periodicStatus { color: #98a2b3; font-size: 12px; }
            QTabBar#groupTabs::tab {
                color: #667085;
                background: #f8fafc;
                border: 1px solid #e4e7ec;
                border-radius: 6px;
                padding: 8px 14px;
                margin-right: 6px;
            }
            QTabBar#groupTabs::tab:selected {
                color: #175cd3;
                background: #eff4ff;
                border-color: #b2ccff;
                font-weight: 600;
            }
            QTabBar#groupTabs::tab:hover { background: #eef4ff; }
            QLabel#connectionStatus { font-weight: 600; padding-right: 4px; }
            QPushButton {
                background: #ffffff;
                color: #344054;
                border: 1px solid #d0d5dd;
                border-radius: 6px;
                padding: 7px 13px;
                min-height: 18px;
            }
            QPushButton:hover { background: #f8fafc; border-color: #98a2b3; }
            QPushButton:pressed { background: #eef2f6; }
            QPushButton:disabled {
                color: #b0b7c3;
                background: #f5f6f8;
                border-color: #e4e7ec;
            }
            QPushButton[role="primary"] {
                color: #ffffff;
                background: #246bfd;
                border-color: #246bfd;
                font-weight: 600;
            }
            QPushButton[role="primary"]:hover { background: #175cd3; border-color: #175cd3; }
            QPushButton[role="primary"]:pressed { background: #1849a9; border-color: #1849a9; }
            QPushButton[role="primary"]:disabled {
                color: #e4e7ec;
                background: #b2ccff;
                border-color: #b2ccff;
            }
            QPushButton[role="tableAction"] {
                color: #175cd3;
                background: #eff4ff;
                border-color: #d1e0ff;
                padding: 5px 10px;
            }
            QPushButton[role="tableAction"]:hover { background: #e0eaff; border-color: #b2ccff; }
            QLineEdit, QComboBox, QSpinBox {
                color: #1d2939;
                background: #ffffff;
                border: 1px solid #d9e0ea;
                border-radius: 6px;
                padding: 6px 8px;
                min-height: 18px;
                selection-background-color: #175cd3;
                selection-color: #ffffff;
            }
            QLineEdit:focus, QComboBox:focus, QSpinBox:focus { border-color: #246bfd; }
            QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {
                color: #98a2b3;
                background: #f5f6f8;
                border-color: #e4e7ec;
            }
            QTableWidget {
                color: #344054;
                background: #ffffff;
                alternate-background-color: #f8fafc;
                border: 0;
                outline: 0;
                selection-background-color: #c7dcff;
                selection-color: #101828;
            }
            QTableWidget::item { padding: 6px; border: 0; }
            QHeaderView::section {
                color: #475467;
                background: #f8fafc;
                font-weight: 600;
                padding: 8px;
                border: 0;
                border-bottom: 1px solid #e4e7ec;
            }
            QTableWidget QComboBox {
                background: transparent;
                border-color: transparent;
                padding: 4px 6px;
            }
            QTableWidget QComboBox:hover { background: #ffffff; border-color: #d0d5dd; }
            QCheckBox { color: #475467; background: transparent; spacing: 6px; }
            QStatusBar { color: #667085; background: #f3f6fb; }
            QSplitter::handle { background: transparent; height: 8px; }
            QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
            QScrollBar::handle:vertical { background: #d0d5dd; border-radius: 4px; min-height: 28px; }
            QScrollBar::handle:vertical:hover { background: #98a2b3; }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
            QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
            QScrollBar::handle:horizontal { background: #d0d5dd; border-radius: 4px; min-width: 28px; }
            QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
        """)
        self.backend.currentIndexChanged.connect(self.settings_changed)
        self.device_index.valueChanged.connect(self.changed)
        self.channel.currentIndexChanged.connect(self.changed)
        self.baudrate.currentIndexChanged.connect(self.changed)
        self.dll_path.textChanged.connect(self.changed)

    def settings(self):
        return {"backend": self.backend.currentData(), "device_index": self.device_index.value(),
                "channel": self.channel.currentIndex(), "baudrate": self.baudrate.currentData(),
                "dll_path": self.dll_path.text().strip(), "groups": list(self.groups),
                "active_group": self._active_group}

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
            self.dll_path.setText(resolve_saved_dll_path(settings["dll_path"]))

    def apply_groups(self, settings, commands):
        self.groups = list(settings.get("groups", ["接口板", "存储", "GPU"]))
        names = {name.casefold(): name for name in self.groups}
        for command in commands:
            if command.group:
                key = command.group.casefold()
                if key not in names:
                    self.groups.append(command.group)
                    names[key] = command.group
                command.group = names[key]
        active = settings.get("active_group")
        self._active_group = active if active == "" or active in self.groups else None

    def scope_name(self):
        return "全部" if self._active_group is None else (self._active_group or "未分类")

    def in_current_group(self, row):
        return self._active_group is None or self.table.item(row, 1).data(Qt.ItemDataRole.UserRole) == self._active_group

    def refresh_group_tabs(self):
        counts = {name: 0 for name in ["", *self.groups]}
        for row in range(self.table.rowCount()):
            name = self.table.item(row, 1).data(Qt.ItemDataRole.UserRole) or ""
            counts[name] = counts.get(name, 0) + 1
        self.group_tabs.blockSignals(True)
        while self.group_tabs.count():
            self.group_tabs.removeTab(0)
        for name in [None, *self.groups, ""]:
            label = "全部" if name is None else (name or "未分类")
            count = self.table.rowCount() if name is None else counts[name]
            index = self.group_tabs.addTab(f"{label} ({count})")
            self.group_tabs.setTabData(index, name)
            self.group_tabs.setTabToolTip(index, f"{label} · {count} 条指令；拖动分组可调整顺序")
            if name == self._active_group:
                self.group_tabs.setCurrentIndex(index)
        self.group_tabs.blockSignals(False)
        self.update_group_controls()

    def update_group_controls(self):
        editable = bool(self._active_group)
        self.rename_group_action.setEnabled(editable)
        self.delete_group_action.setEnabled(editable)
        self.manage_group_button.setEnabled(editable)
        self.search.setPlaceholderText(f"搜索{self.scope_name()}的名称、ID 或备注")

    def group_changed(self, index):
        if index < 0 or self._loading:
            return
        self._active_group = self.group_tabs.tabData(index)
        self.table.clearSelection()
        self.table.setCurrentItem(None)
        self.update_group_controls()
        self.filter_rows()
        self.save_timer.start()

    def group_tab_moved(self, _source, _destination):
        self.groups = [self.group_tabs.tabData(index) for index in range(self.group_tabs.count())
                       if self.group_tabs.tabData(index)]
        # Keep the two built-in views pinned, even if they were dragged.
        self.refresh_group_tabs()
        self.save_timer.start()

    def group_context_menu(self, position):
        index = self.group_tabs.tabAt(position)
        if index < 0 or not self.group_tabs.tabData(index):
            return
        self.group_tabs.setCurrentIndex(index)
        self.manage_group_button.menu().exec(self.group_tabs.mapToGlobal(position))

    def prompt_group_name(self, title, current=""):
        name, accepted = QInputDialog.getText(self, title, "分组名称：", text=current)
        if not accepted:
            return None
        try:
            name = normalize_group_name(name)
            if any(group.casefold() == name.casefold() for group in self.groups if group != current):
                raise ValueError("已有同名分组，请使用其他名称")
        except ValueError as exc:
            QMessageBox.warning(self, title, str(exc))
            return None
        return name

    def add_group(self):
        name = self.prompt_group_name("新增分组")
        if name is None:
            return
        self.groups.append(name)
        self._active_group = name
        self.table.clearSelection()
        self.table.setCurrentItem(None)
        self.refresh_group_tabs()
        self.filter_rows()
        self.save_timer.start()

    def rename_group(self):
        old = self._active_group
        if not old:
            return
        name = self.prompt_group_name("重命名分组", old)
        if name is None or name == old:
            return
        commands = self.commands()
        for command in commands:
            if command.group == old:
                command.group = name
        self.groups[self.groups.index(old)] = name
        self._active_group = name
        self.populate(commands)
        self.changed()

    def delete_group(self):
        name = self._active_group
        if not name:
            return
        commands = self.commands()
        count = sum(command.group == name for command in commands)
        result = QMessageBox.question(self, "删除分组",
                                      f"删除“{name}”？其中 {count} 条指令会移至“未分类”，指令内容会保留。",
                                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                      QMessageBox.StandardButton.No)
        if result != QMessageBox.StandardButton.Yes:
            return
        for command in commands:
            if command.group == name:
                command.group = ""
        self.groups.remove(name)
        self._active_group = ""
        self.populate(commands)
        self.changed()

    def selected_command_rows(self):
        return [index.row() for index in self.table.selectionModel().selectedRows()
                if not self.table.isRowHidden(index.row())]

    def update_move_button(self):
        self.move_group_button.setEnabled(bool(self.selected_command_rows()))

    def move_selected_commands(self):
        rows = self.selected_command_rows()
        if not rows:
            return
        choices = ["未分类", *self.groups]
        target, accepted = QInputDialog.getItem(self, "移动指令", f"将选中的 {len(rows)} 条指令移动到：",
                                               choices, editable=False)
        if not accepted:
            return
        target = "" if target == "未分类" else target
        commands = self.commands()
        for row in rows:
            commands[row].group = target
        self.populate(commands)
        self.changed()
        self.statusBar().showMessage(f"已将 {len(rows)} 条指令移至“{target or '未分类'}”")

    def populate(self, commands):
        self.stop_retries()
        previous = self._loading
        self._loading = True
        self.table.setRowCount(0)
        for command in commands:
            if command.group and command.group not in self.groups:
                self.groups.append(command.group)
            row = self.table.rowCount()
            self.table.insertRow(row)
            enabled = QTableWidgetItem()
            enabled.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
            enabled.setCheckState(Qt.CheckState.Checked if command.enabled else Qt.CheckState.Unchecked)
            self.table.setItem(row, 0, enabled)
            for column, value in ((1, command.name), (2, command.can_id), (4, command.data), (5, command.note), (6, command.period_ms)):
                self.table.setItem(row, column, QTableWidgetItem(value))
            self.table.item(row, 1).setData(Qt.ItemDataRole.UserRole, command.group)
            self.table.item(row, 1).setData(REPLY_ROLE, {key: getattr(command, key) for key in REPLY_FIELDS})
            self.table.item(row, 1).setToolTip(f"分组：{command.group or '未分类'}")
            frame_type = QComboBox()
            frame_type.addItems(["标准帧", "扩展帧"])
            frame_type.setCurrentIndex(int(command.extended))
            frame_type.currentIndexChanged.connect(self.changed)
            self.table.setCellWidget(row, 3, frame_type)
            send = QPushButton("发送")
            send.setCursor(Qt.CursorShape.PointingHandCursor)
            send.setProperty("role", "tableAction")
            send.clicked.connect(lambda _checked=False, button=send: self.send_row(self.table.indexAt(button.pos()).row()))
            send.setEnabled(self._connected)
            self.table.setCellWidget(row, 8, send)
            reply = QPushButton()
            reply.setCursor(Qt.CursorShape.PointingHandCursor)
            reply.setProperty("role", "tableAction")
            reply.clicked.connect(lambda _checked=False, button=reply:
                                  self.configure_reply(self.table.indexAt(button.pos()).row()))
            self.table.setCellWidget(row, 7, reply)
            self.update_reply_button(row)
        self._loading = previous
        self.refresh_group_tabs()
        self.filter_rows()

    def command(self, row):
        return Command(name=self.table.item(row, 1).text(), can_id=self.table.item(row, 2).text(),
                       data=self.table.item(row, 4).text(), note=self.table.item(row, 5).text(),
                       extended=bool(self.table.cellWidget(row, 3).currentIndex()),
                       enabled=self.table.item(row, 0).checkState() == Qt.CheckState.Checked,
                       period_ms=self.table.item(row, 6).text(),
                       group=self.table.item(row, 1).data(Qt.ItemDataRole.UserRole) or "",
                       **(self.table.item(row, 1).data(REPLY_ROLE) or {}))

    def configure_reply(self, row):
        if row < 0 or self.table.isRowHidden(row):
            return
        dialog = ReplyDialog(self.command(row), self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.table.item(row, 1).setData(REPLY_ROLE, dialog.values())
            self.update_reply_button(row)

    def update_reply_button(self, row):
        command = self.command(row)
        button = self.table.cellWidget(row, 7)
        button.setText(f"ID {command.reply_id} · 设置" if command.reply_enabled else "未启用 · 设置")
        button.setToolTip(f"等待 {command.reply_timeout_ms} ms 后重发；最大发送 {command.reply_max_attempts} 次（0 为无限）；"
                          f"应答数据：{command.reply_data or '任意'}" if command.reply_enabled else "设置收到应答后停止重发的条件")
        self.table.cellWidget(row, 8).setToolTip("发送直到收到匹配应答" if command.reply_enabled else "发送一次")

    def commands(self):
        return [self.command(row) for row in range(self.table.rowCount())]

    def changed(self, *_):
        if self._loading:
            return
        self.stop_periodic()
        self.stop_retries()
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
            matches = not text or any(text in item.text().casefold() for item in fields if item)
            self.table.setRowHidden(row, not self.in_current_group(row) or not matches)
        self.scope_label.setText(f"{self.scope_name()} · 已勾选 {len(self.checked_rows())} 条")
        self.scope_label.setToolTip("批量和周期发送作用于当前分组的勾选指令；搜索仅过滤显示，不改变发送范围")
        self.update_move_button()

    def add_command(self):
        self.search.clear()
        self.populate(self.commands() + [Command(group=self._active_group or "")])
        self.changed()
        row = self.table.rowCount() - 1
        self.table.selectRow(row)
        self.table.scrollToItem(self.table.item(row, 1))

    def move_command(self, source, destination):
        if source == destination or not (0 <= source < self.table.rowCount() and 0 <= destination < self.table.rowCount()):
            return
        commands = self.commands()
        # Reorder only visible slots, preserving the order of every other group.
        visible = [row for row in range(self.table.rowCount()) if not self.table.isRowHidden(row)]
        if source not in visible or destination not in visible:
            return
        target = visible.index(destination)
        reordered = [commands[row] for row in visible]
        command = reordered.pop(visible.index(source))
        reordered.insert(target, command)
        for row, item in zip(visible, reordered):
            commands[row] = item
        destination = visible[target]
        self.populate(commands)
        self.table.selectRow(destination)
        self.table.scrollToItem(self.table.item(destination, 1))
        self.changed()

    def copy_command(self):
        row = self.table.currentRow()
        if row < 0 or self.table.isRowHidden(row):
            return
        commands = self.commands()
        copy = self.command(row)
        copy.name += "（副本）"
        commands.insert(row + 1, copy)
        self.populate(commands)
        self.table.selectRow(row + 1)
        self.changed()

    def delete_commands(self):
        rows = set(self.selected_command_rows())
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
            self.table.cellWidget(row, 8).setEnabled(self._connected)

    def toggle_connection(self):
        self.connect_button.setEnabled(False)
        if self._connected:
            self.stop_periodic()
            self.stop_retries()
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
            self.stop_retries()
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
        if row < 0 or not self._connected or self.table.isRowHidden(row):
            return
        task = next((task for task in self._retry_tasks.values() if task["row"] == row), None)
        if task:
            self.stop_retry(task["token"])
            return
        try:
            if not self.submit_commands([row]):
                self.statusBar().showMessage("上一批指令仍在发送，请稍后重试")
        except ValueError as exc:
            QMessageBox.warning(self, "指令格式错误", str(exc))

    def checked_rows(self):
        return [row for row in range(self.table.rowCount()) if self.in_current_group(row)
                and self.table.item(row, 0).checkState() == Qt.CheckState.Checked]

    def send_checked(self):
        rows = self.checked_rows()
        if not rows:
            self.statusBar().showMessage("请先勾选需要发送的指令")
            return
        try:
            if not self.submit_commands(rows):
                self.statusBar().showMessage("上一批指令仍在发送，请稍后重试")
        except ValueError as exc:
            QMessageBox.warning(self, "指令格式错误", str(exc))

    def submit_commands(self, rows):
        if not self._connected or self._send_pending:
            return False
        items = self.validated_items(rows)
        rules = [task["policy"].rule for task in self._retry_tasks.values()]
        prepared = []
        for row, (name, frame) in zip(rows, items):
            try:
                policy = self.command(row).reply_policy()
                if policy and any(task["row"] == row for task in self._retry_tasks.values()):
                    raise ValueError("该指令正在等待应答，请先停止")
                if policy and any(policy.rule.overlaps(rule) for rule in rules):
                    raise ValueError("应答条件与其他指令重叠，请使用不同 ID 或数据区分，或逐条发送")
                if policy:
                    rules.append(policy.rule)
                prepared.append((row, name, frame, policy))
            except ValueError as exc:
                self.table.selectRow(row)
                raise ValueError(f"第 {row + 1} 行 · {name}：{exc}") from exc
        if any(policy for _, _, _, policy in prepared):
            self.stop_periodic()
        requests = []
        for row, name, frame, policy in prepared:
            token = 0
            if policy:
                self._retry_token += 1
                token = self._retry_token
                self._retry_tasks[token] = dict(token=token, row=row, name=name, policy=policy, attempts=0)
            requests.append(SendRequest(name, frame, token, policy))
        self.update_retry_controls()
        return self.submit(requests)

    def toggle_periodic(self):
        if self.periodic_timer.isActive():
            self.stop_periodic()
            return
        if not self._connected:
            return
        rows = self.checked_rows()
        try:
            if self._retry_tasks:
                raise ValueError("请先停止正在等待应答的任务，再启动周期发送")
            if any(self.command(row).reply_enabled for row in rows):
                raise ValueError("勾选指令已启用应答重发，请点击“发送勾选指令”；持续周期发送需先关闭应答重发设置")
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
            self._periodic_scope = self.scope_name()
            self.periodic_status.setText(f"正在发送：{self._periodic_scope} · {len(jobs)} 条")
            self.periodic_status.setStyleSheet("color: #067647;")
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
        self._periodic_scope = ""
        self.periodic_button.setText("开始周期发送")
        self.periodic_status.setText("周期发送未启动")
        self.periodic_status.setStyleSheet("")

    def batch_finished(self):
        self._send_pending = False

    def worker_error(self, message):
        self.stop_periodic()
        self.stop_retries()
        self.append_log(["", "错误", "", "", "", "", message])
        self.statusBar().showMessage(message)

    def update_retry_controls(self):
        by_row = {task["row"]: task for task in self._retry_tasks.values()}
        for row in range(self.table.rowCount()):
            button = self.table.cellWidget(row, 8)
            if button is not None:
                task = by_row.get(row)
                button.setText(f"停止 ({task['attempts']})" if task else "发送")
        self.stop_retries_button.setEnabled(bool(self._retry_tasks))

    def retry_changed(self, token, state, attempts, message):
        task = self._retry_tasks.get(token)
        if task is None:
            return
        task["attempts"] = attempts
        if state != "waiting":
            del self._retry_tasks[token]
            self.append_log(["", "错误" if state == "failed" else "系统", "", "", "", "", message])
            self.statusBar().showMessage(message)
        self.update_retry_controls()

    def stop_retry(self, token):
        task = self._retry_tasks.pop(token)
        self.request_stop_retry.emit(token)
        message = f"{task['name']}：已停止应答重发"
        self.append_log(["", "系统", "", "", "", "", message])
        self.update_retry_controls()

    def stop_retries(self):
        if not self._retry_tasks:
            return
        count = len(self._retry_tasks)
        self._retry_tasks.clear()
        self.request_stop_retries.emit()
        message = f"已停止 {count} 条指令的应答重发"
        self.append_log(["", "系统", "", "", "", "", message])
        self.update_retry_controls()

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
        self.update_counters()

    def update_counters(self):
        self.counters.setText(
            f'<span style="color:#175cd3">● TX 发送 {self.tx_count}</span>'
            '<span style="color:#c0c7d1">　/　</span>'
            f'<span style="color:#067647">● RX 接收 {self.rx_count}</span>'
        )

    def append_log(self, values):
        if self.logs.rowCount() >= 1500:
            self.logs.removeRow(0)
        row = self.logs.rowCount()
        self.logs.insertRow(row)
        direction = values[1]
        row_colors = {
            "TX": ("#edf4ff", "#175cd3"),
            "RX": ("#ecf9f2", "#067647"),
            "错误": ("#fff1f0", "#b42318"),
            "系统": ("#f8fafc", "#667085"),
        }
        background, accent = row_colors.get(direction, ("#ffffff", "#344054"))
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            item.setBackground(QColor(background))
            if column == 1 or direction == "错误":
                item.setForeground(QColor(accent))
            if column == 1:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if column in (2, 5):
                item.setFont(QFont("Consolas", 9))
            self.logs.setItem(row, column, item)
        if self.autoscroll.isChecked():
            self.logs.scrollToBottom()

    def clear_logs(self):
        self.logs.setRowCount(0)
        self.tx_count = self.rx_count = 0
        self.update_counters()

    def import_commands(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入指令集（替换全部分组，原数据会备份）", "", "JSON (*.json)")
        if not path:
            return
        try:
            commands, imported_settings = read_document(path)
            # Keep an export of the current document before replacing its commands.
            if not self._save_blocked:
                write_document(self.data_path.with_name("commands.before-import.json"), self.commands(), self.settings())
            elif self.data_path.exists():
                shutil.copy2(self.data_path, self.data_path.with_name("commands.before-import.json"))
            self.stop_periodic()
            self.apply_groups(imported_settings, commands)
            self.search.clear()
            self.populate(commands)
            self._save_blocked = False
            self.changed()
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "导入失败", str(exc))

    def export_commands(self, all_groups=False):
        scope = "全部" if all_groups else self.scope_name()
        path, _ = QFileDialog.getSaveFileName(self, f"导出{scope}指令集", "CAN指令.json", "JSON (*.json)")
        if path:
            try:
                commands = self.commands()
                settings = self.settings()
                if not all_groups and self._active_group is not None:
                    commands = [command for command in commands if command.group == self._active_group]
                    settings["groups"] = [self._active_group] if self._active_group else []
                write_document(path, commands, settings)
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
        self.stop_retries()
        self.save_timer.stop()
        self.save()
        QMetaObject.invokeMethod(self.worker, "disconnect_device", Qt.ConnectionType.BlockingQueuedConnection)
        self.thread.quit()
        self.thread.wait()
        event.accept()

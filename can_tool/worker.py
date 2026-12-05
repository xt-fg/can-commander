from datetime import datetime

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from .backends import create_backend
from .bridge import BridgeBackend


class CANWorker(QObject):
    connection_changed = Signal(bool, str)
    events = Signal(list)
    error = Signal(str)
    batch_finished = Signal()

    def __init__(self):
        super().__init__()
        self.backend = None
        self.timer = None

    @Slot(dict)
    def connect_device(self, options):
        if self.backend is not None:
            return
        try:
            backend = create_backend(options)
            backend.connect(options)
            self.backend = backend
            if self.timer is None:
                self.timer = QTimer(self)
                self.timer.setInterval(25)
                self.timer.timeout.connect(self.poll)
            self.timer.start()
            label = "模拟设备（发送后回显）" if options["backend"] == "simulation" else f"CANalyst-II / CAN{options['channel'] + 1}"
            if isinstance(backend, BridgeBackend):
                label += "（32 位通信进程）"
            self.connection_changed.emit(True, label)
        except Exception as exc:
            self.connection_changed.emit(False, str(exc))

    @Slot()
    def disconnect_device(self):
        if self.timer is not None:
            self.timer.stop()
        if self.backend is not None:
            try:
                self.backend.close()
            except Exception as exc:
                self.error.emit(f"关闭设备失败：{exc}")
            self.backend = None
        self.connection_changed.emit(False, "已断开")

    @Slot(list)
    def send_batch(self, items):
        events = []
        try:
            if self.backend is None:
                self.error.emit("设备尚未连接")
                return
            for name, frame in items:
                try:
                    self.backend.send(frame)
                    events.append(self.event("TX", frame, name, False))
                except Exception as exc:
                    self.error.emit(f"{name}：{exc}")
                    break
            if events:
                self.events.emit(events)
        finally:
            self.batch_finished.emit()

    @Slot()
    def poll(self):
        if self.backend is None:
            return
        try:
            frames = self.backend.receive()
            if frames:
                self.events.emit([self.event("RX", frame, "", remote) for frame, remote in frames])
        except Exception as exc:
            self.error.emit(str(exc))
            self.disconnect_device()

    @staticmethod
    def event(direction, frame, name, remote):
        return (datetime.now().strftime("%H:%M:%S.%f")[:-3], direction, frame, name, remote)

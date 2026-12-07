from datetime import datetime
from dataclasses import dataclass
import time

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from .backends import create_backend
from .bridge import BridgeBackend
from .models import SendRequest


@dataclass
class RetryJob:
    request: SendRequest
    attempts: int = 0
    deadline: float = 0


class CANWorker(QObject):
    connection_changed = Signal(bool, str)
    events = Signal(list)
    error = Signal(str)
    batch_finished = Signal()
    retry_changed = Signal(int, str, int, str)

    def __init__(self):
        super().__init__()
        self.backend = None
        self.timer = None
        self.retry_jobs = {}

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
        self.cancel_retries("连接已断开")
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
        requests = [item if isinstance(item, SendRequest) else SendRequest(*item) for item in items]
        try:
            if self.backend is None:
                for request in requests:
                    if request.reply:
                        self.retry_changed.emit(request.token, "failed", 0, f"{request.name}：设备尚未连接")
                self.error.emit("设备尚未连接")
                return
            rules = [job.request.reply.rule for job in self.retry_jobs.values()]
            for request in requests:
                if request.reply:
                    if request.token in self.retry_jobs or any(request.reply.rule.overlaps(rule) for rule in rules):
                        for item in requests:
                            if item.reply:
                                self.retry_changed.emit(item.token, "failed", 0, f"{item.name}：应答条件与其他任务重叠")
                        return
                    rules.append(request.reply.rule)
            # Drain already queued RX before registering new requests, so an old
            # response cannot immediately complete a command that has not sent.
            if any(request.reply for request in requests):
                try:
                    self.receive_pending()
                except Exception as exc:
                    for request in requests:
                        if request.reply:
                            self.retry_changed.emit(request.token, "failed", 0, f"{request.name}：{exc}")
                    self.error.emit(str(exc))
                    self.disconnect_device()
                    return
            for index, request in enumerate(requests):
                try:
                    self.backend.send(request.frame)
                    events.append(self.event("TX", request.frame, request.name, False))
                    if request.reply:
                        job = RetryJob(request, 1, time.monotonic() + request.reply.timeout_ms / 1000)
                        self.retry_jobs[request.token] = job
                        self.retry_changed.emit(request.token, "waiting", 1, f"{request.name}：等待应答 · 已发送 1 次")
                except Exception as exc:
                    self.cancel_retries("发送失败", "failed")
                    for item in requests[index:]:
                        if item.reply:
                            self.retry_changed.emit(item.token, "failed", 0, f"{item.name}：发送失败（{exc}）")
                    self.error.emit(f"{request.name}：{exc}")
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
            self.receive_pending()
            for token, job in list(self.retry_jobs.items()):
                if time.monotonic() < job.deadline:
                    continue
                request = job.request
                if request.reply.max_attempts and job.attempts >= request.reply.max_attempts:
                    self.finish_retry(token, "failed", "达到最大发送次数，未收到匹配应答")
                    continue
                self.backend.send(request.frame)
                job.attempts += 1
                job.deadline = time.monotonic() + request.reply.timeout_ms / 1000
                self.events.emit([self.event("TX", request.frame, request.name, False)])
                self.retry_changed.emit(token, "waiting", job.attempts,
                                        f"{request.name}：等待应答 · 已发送 {job.attempts} 次")
        except Exception as exc:
            self.cancel_retries(f"通信失败（{exc}）", "failed")
            self.error.emit(str(exc))
            self.disconnect_device()

    def receive_pending(self):
        frames = self.backend.receive()
        if frames:
            self.events.emit([self.event("RX", frame, "", remote) for frame, remote in frames])
        for frame, remote in frames:
            for token, job in list(self.retry_jobs.items()):
                if job.request.reply.rule.matches(frame, remote):
                    self.finish_retry(token, "completed", "收到匹配应答，已停止重发")

    def finish_retry(self, token, state, reason):
        job = self.retry_jobs.pop(token)
        self.retry_changed.emit(token, state, job.attempts,
                                f"{job.request.name}：{reason} · 共发送 {job.attempts} 次")

    def cancel_retries(self, reason="已手动停止", state="stopped"):
        for token in list(self.retry_jobs):
            self.finish_retry(token, state, reason)

    @Slot()
    def stop_retries(self):
        self.cancel_retries()

    @Slot(int)
    def stop_retry(self, token):
        if token in self.retry_jobs:
            self.finish_retry(token, "stopped", "已手动停止")

    @staticmethod
    def event(direction, frame, name, remote):
        return (datetime.now().strftime("%H:%M:%S.%f")[:-3], direction, frame, name, remote)

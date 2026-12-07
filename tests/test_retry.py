from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from can_tool.models import Command, Frame, SendRequest
from can_tool.storage import read_document, write_document
from can_tool.worker import CANWorker


class ReplyRuleTests(unittest.TestCase):
    def rule(self, **values):
        return Command(reply_enabled=True, reply_id="201", **values).reply_policy().rule

    def test_id_format_payload_length_wildcards_and_remote_frames(self):
        rule = self.rule(reply_data="01 ?? FF")
        self.assertTrue(rule.matches(Frame(0x201, b"\x01\x99\xff")))
        for frame, remote in ((Frame(0x202, b"\x01\x99\xff"), False),
                              (Frame(0x201, b"\x01\x99\xff", True), False),
                              (Frame(0x201, b"\x02\x99\xff"), False),
                              (Frame(0x201, b"\x01\x99\xff\x00"), False),
                              (Frame(0x201, b"\x01\x99\xff"), True)):
            with self.subTest(frame=frame, remote=remote):
                self.assertFalse(rule.matches(frame, remote))
        self.assertTrue(self.rule().matches(Frame(0x201, b"")))
        any_frame = Command(reply_enabled=True, reply_id="*").reply_policy().rule
        self.assertTrue(any_frame.matches(Frame(0x12345, b"\x01", True)))
        self.assertFalse(any_frame.matches(Frame(0x123, b""), remote=True))

    def test_overlap_detection_prevents_one_response_completing_two_commands(self):
        wildcard = self.rule(reply_data="01 ??")
        self.assertTrue(wildcard.overlaps(self.rule(reply_data="01 FF")))
        self.assertTrue(wildcard.overlaps(self.rule()))
        self.assertFalse(wildcard.overlaps(self.rule(reply_data="02 FF")))
        self.assertFalse(wildcard.overlaps(self.rule(reply_data="01")))
        self.assertFalse(wildcard.overlaps(self.rule(reply_extended=True)))
        self.assertTrue(wildcard.overlaps(Command(reply_enabled=True, reply_id="*").reply_policy().rule))

    def test_validation_and_legacy_settings_roundtrip(self):
        for values in ({"reply_id": ""}, {"reply_id": "800"}, {"reply_data": "0 1"},
                       {"reply_data": "? ?"}, {"reply_data": "00 " * 9}, {"reply_data": "0x01"},
                       {"reply_timeout_ms": "9"}, {"reply_timeout_ms": "1.5"},
                       {"reply_max_attempts": "-1"}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                Command(**({"reply_enabled": True, "reply_id": "201"} | values)).reply_policy()
        self.assertIsNone(Command.from_dict({"name": "旧指令"}).reply_policy())
        command = Command(reply_enabled=True, reply_id="12345", reply_extended=True,
                          reply_data="01??FF", reply_timeout_ms="200", reply_max_attempts="3")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "commands.json"
            write_document(path, [command], {})
            self.assertEqual(read_document(path)[0], [command])


class ScriptedBackend:
    def __init__(self):
        self.sent = []
        self.pending = []
        self.fail_send = False
        self.fail_receive = False
        self.closed = False

    def send(self, frame):
        if self.fail_send:
            raise RuntimeError("send failed")
        self.sent.append(frame)

    def receive(self):
        if self.fail_receive:
            raise RuntimeError("receive failed")
        frames, self.pending = self.pending, []
        return frames

    def close(self):
        self.closed = True


class RetryWorkerTests(unittest.TestCase):
    def setUp(self):
        self.worker = CANWorker()
        self.backend = ScriptedBackend()
        self.worker.backend = self.backend
        self.states = []
        self.events = []
        self.errors = []
        self.worker.retry_changed.connect(lambda *args: self.states.append(args))
        self.worker.events.connect(self.events.extend)
        self.worker.error.connect(self.errors.append)
        self.clock = patch("can_tool.worker.time.monotonic", return_value=100.0)
        self.now = self.clock.start()
        self.addCleanup(self.clock.stop)

    @staticmethod
    def request(token=1, reply_id="201", maximum="0", data="01 ??"):
        command = Command(name=f"指令{token}", can_id="101", data="01", reply_enabled=True,
                          reply_id=reply_id, reply_data=data, reply_timeout_ms="100", reply_max_attempts=maximum)
        return SendRequest(command.name, command.frame(), token, command.reply_policy())

    def test_no_response_repeats_and_matching_response_wins_at_deadline(self):
        self.worker.send_batch([self.request()])
        self.now.return_value = 100.09
        self.worker.poll()
        self.assertEqual(len(self.backend.sent), 1)
        self.now.return_value = 100.1
        self.backend.pending = [(Frame(0x202, b"\x01\xff"), False),
                                (Frame(0x201, b"\x02\xff"), False),
                                (Frame(0x201, b"\x01\xff", True), False),
                                (Frame(0x201, b"\x01\xff"), True)]
        self.worker.poll()
        self.assertEqual(len(self.backend.sent), 2)
        self.now.return_value = 100.2
        self.backend.pending = [(Frame(0x201, b"\x01\x88"), False)]
        self.worker.poll()
        self.assertEqual(len(self.backend.sent), 2)
        self.assertEqual(self.worker.retry_jobs, {})
        self.assertEqual(self.states[-1][1:3], ("completed", 2))
        self.now.return_value = 200
        self.worker.poll()
        self.assertEqual(len(self.backend.sent), 2)

    def test_unlimited_retry_and_manual_single_and_global_stop(self):
        self.worker.send_batch([self.request(), self.request(2, "202")])
        for moment in (100.2, 100.4, 100.6, 100.8):
            self.now.return_value = moment
            self.worker.poll()
        self.assertEqual(len(self.backend.sent), 10)
        self.worker.stop_retry(1)
        self.now.return_value = 101
        self.worker.poll()
        self.assertEqual(len(self.backend.sent), 11)
        self.worker.stop_retries()
        self.now.return_value = 102
        self.worker.poll()
        self.assertEqual(len(self.backend.sent), 11)
        self.assertEqual(self.worker.retry_jobs, {})

    def test_attempt_limit_waits_for_final_response_and_is_per_command(self):
        self.worker.send_batch([self.request(maximum="2"), self.request(2, "202")])
        self.now.return_value = 100.1
        self.worker.poll()
        self.assertEqual(len(self.backend.sent), 4)
        self.now.return_value = 100.2
        self.worker.poll()
        self.assertEqual(len(self.backend.sent), 5)
        self.assertEqual(set(self.worker.retry_jobs), {2})
        self.assertTrue(any(token == 1 and state == "failed" and attempts == 2
                            for token, state, attempts, _ in self.states))
        self.assertEqual(self.errors, [])

    def test_final_attempt_can_still_complete(self):
        self.worker.send_batch([self.request(maximum="1")])
        self.now.return_value = 100.1
        self.backend.pending = [(Frame(0x201, b"\x01\x77"), False)]
        self.worker.poll()
        self.assertEqual(self.states[-1][1:3], ("completed", 1))

    def test_old_buffered_response_is_drained_before_first_send(self):
        self.backend.pending = [(Frame(0x201, b"\x01\x77"), False)]
        self.worker.send_batch([self.request()])
        self.assertIn(1, self.worker.retry_jobs)
        self.assertEqual(self.states[-1][1], "waiting")
        self.now.return_value = 100.1
        self.worker.poll()
        self.assertEqual(len(self.backend.sent), 2)

    def test_overlapping_batch_rejected_before_any_transmission(self):
        self.worker.send_batch([self.request(), self.request(2)])
        self.assertEqual(self.backend.sent, [])
        self.assertEqual(self.worker.retry_jobs, {})
        self.assertEqual([state[1] for state in self.states], ["failed", "failed"])

    def test_send_failure_cancels_all_jobs_and_never_retries_failed_submission(self):
        self.worker.send_batch([self.request()])
        self.backend.fail_send = True
        self.now.return_value = 100.1
        self.worker.poll()
        self.assertEqual(len(self.backend.sent), 1)
        self.assertEqual(self.worker.retry_jobs, {})
        self.assertTrue(self.errors)
        self.assertTrue(self.backend.closed)
        self.assertEqual(self.states[-1][1], "failed")

    def test_receive_failure_and_disconnect_clear_jobs(self):
        self.worker.send_batch([self.request()])
        self.backend.fail_receive = True
        self.worker.poll()
        self.assertEqual(self.worker.retry_jobs, {})
        self.assertEqual(self.states[-1][1], "failed")
        self.assertTrue(self.backend.closed)
        self.worker.backend = ScriptedBackend()
        self.worker.send_batch([self.request(2)])
        self.worker.disconnect_device()
        self.assertEqual(self.worker.retry_jobs, {})
        self.assertEqual(self.states[-1][1], "stopped")

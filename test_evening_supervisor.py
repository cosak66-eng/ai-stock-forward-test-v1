"""Synthetic time; no network, dispatch or production data."""
import datetime as dt
import os
from pathlib import Path
import sqlite3
import tempfile
from time import sleep
import unittest
from evening_claim import DDL, KST, execute_once
from evening_supervisor import supervise

DAY = dt.date(2026, 12, 11)
END = dt.datetime.combine(DAY, dt.time(22), KST)


def near_close():
    return END - dt.timedelta(seconds=2)


def work(deadline, path, mode):
    path.write_bytes(b"start")
    if mode == "lost":
        os._exit(0)
    if mode == "crash":
        os._exit(9)
    if mode == "stall":
        # Repeated progress below the socket idle timeout must not extend the job.
        for _ in range(200):
            sleep(0.03)
            with path.open("ab") as f:
                f.write(b".")
    path.write_bytes(b"finished")


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "stage"
        self.connect = lambda: sqlite3.connect(str(self.path) + ".sqlite")
        db = self.connect()
        db.execute(DDL)
        db.close()

    def attempt(self, mode, owner):
        return execute_once(self.connect, repo="test", workflow="offline", day=DAY,
                            sessions={DAY}, phase="collect", owner=owner, clock=near_close,
                            budget_seconds=1, test_sqlite=True,
                            action=lambda end: supervise(end, work, (self.path, mode),
                                                         reserve=1, clock=near_close))

    def test_absolute_deadline(self):
        with self.assertRaises(TimeoutError):
            self.attempt("stall", "runner1")
        partial = self.path.read_bytes()
        self.assertTrue(partial.startswith(b"start."))
        self.assertFalse(self.attempt("success", "runner2"))
        sleep(.1)
        self.assertEqual(partial, self.path.read_bytes())

    def test_crash(self):
        with self.assertRaises(RuntimeError):
            self.attempt("crash", "runner1")
        self.assertFalse(self.attempt("success", "runner2"))

    def test_unacknowledged_exit_zero(self):
        with self.assertRaisesRegex(RuntimeError, "lost acknowledgement"):
            self.attempt("lost", "runner1")
        self.assertFalse(self.attempt("success", "runner2"))

    def test_acknowledged(self):
        self.assertTrue(self.attempt("success", "runner1"))
        self.assertEqual(self.path.read_bytes(), b"finished")
        self.assertFalse(self.attempt("success", "runner2"))

    def test_deadline_validation(self):
        for wrong in (END.replace(tzinfo=None), END + dt.timedelta(seconds=1)):
            with self.assertRaises(ValueError):
                supervise(wrong, work, reserve=1, clock=near_close)
        for wrong in (END, END + dt.timedelta(days=1)):
            with self.assertRaises(TimeoutError):
                supervise(wrong, work, reserve=2, clock=near_close)

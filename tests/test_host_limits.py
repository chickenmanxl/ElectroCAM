import asyncio
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError

from electrocam import compute, host_limits, storage
from electrocam.server import watch_memory


class HostLimitsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ, ELECTROCAM_DATA_DIR=folder.name)
        env.start()
        self.addCleanup(env.stop)
        storage.initialize()
        self.initial = host_limits.read()
        self.values = {k: self.initial["limits"][k] for k in self.initial["maximum"]}

    def save(self, revision=0, **changes):
        return host_limits.save(host_limits.Edit(revision=revision, limits=self.values | changes))

    def test_persistence_conflicts_snapshot_and_reset(self):
        first = self.save(cells=2345678, threads=1, timeout=73)
        storage.initialize()
        self.assertEqual(first, host_limits.read())
        with self.assertRaises(HTTPException) as err:
            self.save(cells=42)
        self.assertEqual(err.exception.status_code, 409)
        second = host_limits.save(host_limits.Edit(revision=1, limits=None))
        self.assertEqual(second["limits"], self.initial["defaults"])
        self.assertEqual(first["limits"]["timeout"], 73)
        self.assertEqual(first["limits"]["cells"], 2345678)
        self.assertEqual(host_limits.worker_env(first["limits"])["ELECTROCAM_MAX_THREADS"], "1")

    def test_worker_enforces_snapshot(self):
        for settings, changes, text in [
            ({}, {"cells": 1000}, "1,000 limit"),
            ({"scope": "window"}, {"export": 1000}, "1,000 limit"),
            ({"domain": "jet"}, {"segments": 1}, "Exceeded 1 segments"),
            ({"domain": "jet"}, {"solves": 1}, "Exceeded 1 field solves"),
        ]:
            with self.subTest(changes=changes):
                limits = self.save(host_limits.read()["revision"], **changes)["limits"]
                run = subprocess.run([sys.executable, "-m", "electrocam.worker", "--monitor"],
                                     input=json.dumps(["run", json.dumps(settings), "G1 X-2 F10", {}]),
                                     env=host_limits.worker_env(limits), capture_output=True, text=True)
                rows = list(map(json.loads, run.stdout.splitlines()))
                self.assertEqual(rows[0]["limits"], limits)
                self.assertEqual(rows[-1]["kind"], "error")
                self.assertIn(text, rows[-1]["message"])

    def test_reject_bad_limits(self):
        for changes in [{"cells": 0}, {"threads": self.initial["maximum"]["threads"]+1},
                        {"memory": -1}, {"segments": 100001}, {"timeout": 0}, {"other": 1}]:
            with self.assertRaises(HTTPException) as err:
                self.save(**changes)
            self.assertEqual(err.exception.status_code, 400)
        with self.assertRaises(ValidationError):
            self.save(solves=1.5)
        self.assertEqual(host_limits.read()["revision"], 0)

    def test_smaller_vm_and_quota(self):
        with patch.object(compute, "cpu_capacity", return_value=1):
            self.assertEqual(host_limits.read()["limits"]["threads"], 1)
        with patch("pathlib.Path.read_text", return_value="150000 100000"):
            self.assertEqual(compute.cpu_capacity(), 1)

    def test_memory_watch_interrupts_deadline(self):
        async def run():
            async with asyncio.timeout(10) as deadline:
                self.assertTrue(await watch_memory(os.getpid(), 1, deadline))
                await asyncio.sleep(.1)
        with self.assertRaises(TimeoutError):
            asyncio.run(run())

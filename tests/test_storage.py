import base64
import io
import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi import HTTPException

from electrocam import storage as db


class HostStorageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ, ELECTROCAM_DATA_DIR=folder.name)
        env.start()
        self.addCleanup(env.stop)
        db.initialize()
        self.files = {"stock":["workpiece.stl",base64.b64encode(b"\x00\xfftest").decode()]}
        self.project = db.Record(name="Trial one",kind="project",code="G21\nG1 X1 F12",
                                 controls={"pitch":"0.1","autoZ":False}, settings={"pitch":.1})

    def test_restart_model_bytes_conflict_and_delete(self):
        saved = db.save(self.project,self.files)
        db.initialize()
        latest = db.read(saved["id"])
        self.assertEqual(latest["files"],self.files)
        self.assertEqual(latest["controls"],self.project.controls)
        self.assertEqual(latest["code"],self.project.code)
        self.project.id = saved["id"]
        self.project.revision = saved["revision"]
        self.project.name = "Trial two"
        updated = db.save(self.project,{})
        self.assertEqual(updated["revision"],2)
        with self.assertRaises(HTTPException) as collision:
            db.save(self.project,self.files)
        self.assertEqual(collision.exception.status_code,409)
        self.assertEqual(db.read(saved["id"])["files"],{})
        with self.assertRaises(HTTPException):
            db.remove(saved["id"],1)
        db.remove(saved["id"],2)
        self.assertFalse(db.catalog())

    def test_run_requires_matching_inputs_and_survives_cache_expiry(self):
        stream = io.BytesIO()
        stream.write(b"cached response")
        self.project.run = db.cache_run(stream,db.signature(
            {"pitch":.1},"G21\r\nG1 X1 F12",self.files))
        for field in ({"settings":{"pitch":.2}},{"code":"G1 X10 F123"}):
            with self.assertRaises(HTTPException):
                db.save(self.project.model_copy(update=field),self.files)
        with self.assertRaises(HTTPException):
            db.save(self.project,{})
        summary = db.save(self.project,self.files)
        self.assertTrue(summary["completed"])
        with db.database() as conn:
            conn.execute("UPDATE runs SET created=0")
        db.initialize()
        with db.database() as conn:
            self.assertEqual(conn.execute("SELECT content FROM runs").fetchone()[0],b"cached response")
        db.remove(summary["id"],1)
        with db.database() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0],0)

    def test_startup_is_unique_and_duplicate_rolls_back(self):
        a = db.Record(kind="settings",name="Jet",controls={"domain":"jet"},startup=True)
        first = db.save(a,{})
        second = db.save(a.model_copy(update={"name":"Bath"}),{})
        with self.assertRaises(HTTPException):
            db.save(a,{})
        self.assertFalse(db.read(first["id"])["startup"])
        self.assertTrue(db.read(second["id"])["startup"])
        with self.assertRaises(HTTPException):
            db.save(a,self.files)

    def test_profile_and_named_project_share_no_state(self):
        cfg = db.Record(name=self.project.name,kind="calibration",controls={"measurement":"2.2"},
                        calibration={"tip":1.9,"widths":[2.2]})
        row = db.save(cfg,{})
        db.save(self.project,self.files)
        self.assertEqual(len(db.catalog()),2)
        self.assertEqual(db.read(row["id"])["calibration"],cfg.calibration)

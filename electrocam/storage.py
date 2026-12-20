"""Shared, single-host project store. Names and upload filenames are never paths."""
import base64
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool

ROLES = ("stock", "tool", "mask", "sleeve")
LIMIT = 32*1024**2
CACHE_TTL = 86400


def data_dir():
    path = Path(os.environ.get("ELECTROCAM_DATA_DIR") or Path.home()/".electrocam")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


@contextmanager
def database():
    with closing(sqlite3.connect(data_dir()/"electrocam.sqlite3", timeout=15)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        with db:
            yield db


def initialize():
    with database() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS host_limits(
                id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL,
                overrides TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS runs(
                token TEXT UNIQUE NOT NULL, created INTEGER NOT NULL,
                signature TEXT NOT NULL, content BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS records(
                id TEXT PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL COLLATE NOCASE,
                revision INTEGER NOT NULL, updated INTEGER NOT NULL, payload TEXT NOT NULL,
                run TEXT REFERENCES runs(token), startup INTEGER NOT NULL DEFAULT 0,
                UNIQUE(kind, name));
            CREATE TABLE IF NOT EXISTS uploads(
                owner TEXT REFERENCES records(id) ON DELETE CASCADE, role TEXT NOT NULL,
                filename TEXT NOT NULL, content BLOB NOT NULL, PRIMARY KEY(owner,role));
        """)
        expire(db)


def expire(db):
    db.execute("""DELETE FROM runs WHERE created < ?
                  AND NOT EXISTS (SELECT 1 FROM records WHERE run = runs.token)""",
               (int(time.time())-CACHE_TTL,))


def signature(settings, code, files):
    """Bind replay to the exact numerical inputs, source text and uploaded solids."""
    # Multipart text fields use CRLF even when the editor contains LF.
    code = code.replace("\r\n","\n").replace("\r","\n")
    data = json.dumps([settings, code, files], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(data.encode()).hexdigest()


def cache_run(stream, digest):
    token = uuid4().hex
    size = stream.tell()
    stream.seek(0)
    with database() as db:
        expire(db)
        row = db.execute("INSERT INTO runs VALUES(?,?,?,zeroblob(?))",
                         (token, int(time.time()), digest, size))
        with db.blobopen("runs", "content", row.lastrowid) as blob:
            while chunk := stream.read(256*1024):
                blob.write(chunk)
    return token


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["project", "settings", "calibration"]
    name: str = Field(min_length=1, max_length=100)
    id: str | None = Field(None, pattern=r"^[a-f0-9]{32}$")
    revision: int = Field(0, ge=0)
    startup: bool = False
    controls: dict[str, str | bool] = Field(max_length=160)
    code: str = Field("", max_length=500000)
    settings: dict | None = None
    run: str | None = Field(None, pattern=r"^[a-f0-9]{32}$")
    calibration: dict | None = None


SUMMARY = "id,kind,name,updated,revision,startup,run IS NOT NULL AS completed"


def record(db, key):
    row = db.execute("SELECT * FROM records WHERE id=?", (key,)).fetchone()
    if row is None:
        raise HTTPException(404, "Saved item no longer exists.")
    return row


def check_version(row, revision):
    if revision != row["revision"]:
        raise HTTPException(409, "Changed in another window. Reopen or save a copy.")


def save(item, files):
    name = item.name.strip()
    if not name or any(ord(c)<32 for c in name):
        raise HTTPException(400, "Enter a name.")
    if item.kind != "project" and (item.code or files or item.run):
        raise HTTPException(400, "Only projects may include files and results.")
    if item.startup and item.kind != "settings":
        raise HTTPException(400, "Only settings may be a startup profile.")
    if item.kind == "calibration" and not item.calibration:
        raise HTTPException(400, "Missing calibration measurements.")
    key = item.id or uuid4().hex
    payload = item.model_dump_json(include={"controls", "code", "calibration", "settings"})
    try:
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            if item.id:
                previous = record(db, key)
                check_version(previous, item.revision)
                if previous["kind"] != item.kind:
                    raise HTTPException(400, "Save as a new item of this type.")
            if item.run:
                saved = db.execute("SELECT signature FROM runs WHERE token=?", (item.run,)).fetchone()
                if not saved or saved[0] != signature(item.settings, item.code, files):
                    raise HTTPException(409, "Result expired or inputs changed. Save without results or rerun.")
            if item.startup:
                db.execute("UPDATE records SET startup=0,revision=revision+1 WHERE startup=1 AND id<>?", (key,))
            db.execute("""INSERT INTO records VALUES(?,?,?,?,?,?,?,?)
                       ON CONFLICT(id) DO UPDATE SET name=excluded.name,revision=excluded.revision,
                       updated=excluded.updated,payload=excluded.payload,run=excluded.run,
                       startup=excluded.startup""",
                       (key, item.kind, name, item.revision+1, int(time.time()), payload, item.run, item.startup))
            db.execute("DELETE FROM uploads WHERE owner=?", (key,))
            for role, (filename, data) in files.items():
                db.execute("INSERT INTO uploads VALUES(?,?,?,?)",
                           (key,role,filename,base64.b64decode(data)))
            expire(db)
            return dict(db.execute(f"SELECT {SUMMARY} FROM records WHERE id=?", (key,)).fetchone())
    except sqlite3.IntegrityError as error:
        raise HTTPException(409, "That name is already used. Choose another or update the existing item.") from error


def client(request: Request):
    if request.headers.get("x-electrocam") != "1":
        raise HTTPException(400, "Missing client header")


def check_length(request):
    size = request.headers.get("content-length", "")
    if not size.isdecimal() or not 0 < int(size) <= LIMIT:
        raise HTTPException(413, "Send a job smaller than 32 MiB")


async def uploads(form):
    files = {}
    for role in ROLES:
        if role in form:
            file = form[role]
            if not getattr(file, "filename", None) or len(file.filename)>512:
                raise HTTPException(400, "Expected a named model file")
            files[role] = [file.filename, base64.b64encode(await file.read()).decode()]
    return files


router = APIRouter(prefix="/api/library", dependencies=[Depends(client)])


@router.get("")
def catalog():
    with database() as db:
        return [dict(row) for row in db.execute(f"SELECT {SUMMARY} FROM records ORDER BY updated DESC,name")]


@router.post("")
async def write(request: Request):
    check_length(request)
    async with request.form(max_files=4, max_fields=2, max_part_size=3*1024**2) as form:
        try:
            item = Record.model_validate_json(form.get("record"))
        except (ValidationError, TypeError) as error:
            raise HTTPException(400, "Invalid saved data. Check name, fields and program size.") from error
        files = await uploads(form)
    return await run_in_threadpool(save, item, files)


@router.get("/{key}")
def read(key: str):
    with database() as db:
        db.execute("BEGIN")
        data = dict(record(db, key))
        data.update(json.loads(data.pop("payload")))
        data["files"] = {r["role"]: [r["filename"],base64.b64encode(r["content"]).decode()]
                         for r in db.execute("SELECT * FROM uploads WHERE owner=?", (key,))}
        return data


@router.delete("/{key}")
def remove(key: str, revision: int):
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        check_version(record(db, key), revision)
        db.execute("DELETE FROM records WHERE id=?", (key,))
        expire(db)
    return {"deleted": True}


@router.get("/{key}/result")
def replay(key: str, revision: int):
    with database() as db:
        row = record(db, key)
        check_version(row, revision)
        token = row["run"]
        if not token:
            raise HTTPException(404, "No saved simulation.")

    def chunks():
        # One short query per block. Do not keep a write lock or open blob
        # across a slow network transfer.
        offset = 0
        while True:
            with database() as db:
                row = db.execute("SELECT rowid FROM runs WHERE token=?", (token,)).fetchone()
                if row is None:
                    return
                with db.blobopen("runs", "content", row[0], readonly=True) as blob:
                    blob.seek(offset)
                    chunk = blob.read(256*1024)
            if not chunk:
                break
            yield chunk
            offset += len(chunk)

    return StreamingResponse(chunks(), media_type="application/x-ndjson",
                             headers={"Content-Encoding":"gzip", "X-Accel-Buffering":"no"})

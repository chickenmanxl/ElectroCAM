"""Streaming web interface with one disposable worker per CAD session."""
import asyncio
import base64
from contextlib import asynccontextmanager
import gzip
import hmac
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile

import psutil
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from . import host_limits, storage
from .physics import Settings
from .presets import ELECTROLYTES, MATERIALS
from .simulation import DEMO


@asynccontextmanager
async def lifespan(app):
    storage.initialize()
    yield


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.include_router(storage.router)
app.include_router(host_limits.router)
slots = asyncio.Semaphore(1)


async def watch_memory(pid, mib, deadline):
    """Interrupt the worker stream even while native code holds the worker GIL."""
    try:
        process = psutil.Process(pid)
        while True:
            if process.memory_info().rss > mib*2**20:
                deadline.reschedule(asyncio.get_running_loop().time())
                return True
            await asyncio.sleep(.2)
    except psutil.NoSuchProcess:
        return


@app.middleware("http")
async def access(request: Request, call_next):
    password = os.getenv("ELECTROCAM_PASSWORD")
    if password and request.url.path != "/health":
        expected = b"Basic "+base64.b64encode(("electrocam:"+password).encode())
        if not hmac.compare_digest(request.headers.get("authorization", "").encode(), expected):
            return JSONResponse({"detail":"Sign in required"}, 401,
                                headers={"WWW-Authenticate":'Basic realm="ElectroCAM", charset="UTF-8"'})
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/api/defaults")
def defaults():
    return {"limits": host_limits.read()["limits"], "settings": Settings().model_dump(), "code": DEMO,
            "materials": MATERIALS, "electrolytes": ELECTROLYTES}


@app.post("/api/{task}", dependencies=[Depends(storage.client)])
async def process(task: str, request: Request):
    if task not in {"preview", "run"}:
        raise HTTPException(404)
    storage.check_length(request)
    async with request.form(max_files=4, max_fields=2, max_part_size=3*1024**2) as form:
        code = form.get("code")
        if not isinstance(code, str) or len(code) > 500000:
            raise HTTPException(400, "Expected G-code under 500,000 characters")
        files = await storage.uploads(form)
        settings = form.get("settings")
        if not isinstance(settings, str):
            raise HTTPException(400, "Missing simulation settings.")
        payload = json.dumps([task, settings, code, files]).encode()
        digest = None
        if task == "run" and request.headers.get("x-electrocam-cache") == "1":
            try:
                digest = storage.signature(json.loads(settings), code, files)
            except ValueError as error:
                raise HTTPException(400, "Invalid simulation settings.") from error

    limits = (await run_in_threadpool(host_limits.read))["limits"]

    async def stream():
        monitor = request.headers.get("x-electrocam-monitor") == "1"
        if monitor and slots.locked():
            yield b'{"kind":"queued"}\n'
        async with slots:
            if monitor:
                yield b'{"kind":"starting"}\n'
            worker = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "electrocam.worker", *(["--monitor"] if monitor else []),
                env=host_limits.worker_env(limits),
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
            cache = archive = watcher = None
            partial = False
            try:
                if digest:
                    cache = tempfile.TemporaryFile(dir=storage.data_dir())
                    archive = gzip.GzipFile(fileobj=cache, mode="wb", compresslevel=1)
                async with asyncio.timeout(limits["timeout"]) as deadline:
                    if limits["memory"]:
                        watcher = asyncio.create_task(watch_memory(worker.pid, limits["memory"], deadline))
                    worker.stdin.write(payload)
                    await worker.stdin.drain()
                    worker.stdin.close()
                    while chunk := await worker.stdout.read(65536):
                        if archive:
                            archive.write(chunk)
                        partial = not chunk.endswith(b"\n")
                        yield chunk
                    status = await worker.wait()
                    if status not in (0, 2):
                        yield b'{"kind":"error","message":"CAD or solver worker stopped unexpectedly."}\n'
                    elif status == 0 and archive:
                        archive.close()
                        token = await run_in_threadpool(storage.cache_run, cache, digest)
                        yield (json.dumps(dict(kind="cached",token=token))+"\n").encode()
            except TimeoutError:
                if watcher and watcher.done() and watcher.result():
                    message = f"Worker RAM exceeded {limits['memory']:,} MiB. Review Settings or use a smaller grid."
                else:
                    message = f"Job exceeded {limits['timeout']:,} seconds. Review the time limit in Settings."
                if partial:
                    yield b"\n"
                yield (json.dumps(dict(kind="error", message=message))+"\n").encode()
            except (OSError, sqlite3.Error):
                yield b'{"kind":"error","message":"Could not store the run. Check available disk space and data directory permissions."}\n'
            finally:
                if watcher:
                    watcher.cancel()
                if worker.returncode is None:
                    worker.kill()
                    # A paused pipe can otherwise keep wait() blocked on a large mesh.
                    while await worker.stdout.read(65536):
                        pass
                    await worker.wait()
                if cache:
                    try:
                        if archive:
                            archive.close()
                    finally:
                        cache.close()

    return StreamingResponse(stream(), media_type="application/x-ndjson",
                             headers={"X-Accel-Buffering": "no"})


app.mount("/", StaticFiles(directory=Path(__file__).parent/"static", html=True))

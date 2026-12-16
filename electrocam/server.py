"""Local streaming web interface. A disposable worker owns each CAD session."""
import asyncio
import base64
import json
import os
from pathlib import Path
import sys

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles

from .physics import Settings
from .presets import ELECTROLYTES, MATERIALS
from .simulation import DEMO

app = FastAPI(docs_url=None, redoc_url=None)
slots = asyncio.Semaphore(1)
LIMIT = 32*1024**2
TIMEOUT = max(1, int(os.getenv("ELECTROCAM_TIMEOUT_SECONDS", "1800")))


@app.get("/api/defaults")
def defaults():
    return {"settings": Settings().model_dump(), "code": DEMO,
            "materials": MATERIALS, "electrolytes": ELECTROLYTES}


@app.post("/api/{task}")
async def process(task: str, request: Request):
    if task not in {"preview", "run"}:
        raise HTTPException(404)
    if request.headers.get("x-electrocam") != "1":
        raise HTTPException(400, "Missing client header")
    if not 0 < int(request.headers.get("content-length", "0")) <= LIMIT:
        raise HTTPException(413, "Send a job smaller than 32 MiB")
    async with request.form(max_files=4, max_fields=2) as form:
        code = form.get("code")
        if not isinstance(code, str) or len(code) > 500000:
            raise HTTPException(400, "Expected G-code under 500,000 characters")
        files = {}
        for role in ("stock", "tool", "mask", "sleeve"):
            if role in form:
                file = form[role]
                if not getattr(file, "filename", None):
                    raise HTTPException(400, "Expected a named model file")
                files[role] = [file.filename, base64.b64encode(await file.read()).decode()]
        payload = json.dumps([task, form.get("settings"), code, files]).encode()

    async def stream():
        async with slots:
            worker = await asyncio.create_subprocess_exec(
                sys.executable, "-m", "electrocam.worker",
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
            try:
                async with asyncio.timeout(TIMEOUT):
                    worker.stdin.write(payload)
                    await worker.stdin.drain()
                    worker.stdin.close()
                    while chunk := await worker.stdout.read(65536):
                        yield chunk
                    if await worker.wait():
                        yield b'{"kind":"error","message":"CAD or solver worker stopped unexpectedly."}\n'
            except TimeoutError:
                yield b'{"kind":"error","message":"Job exceeded the configured time limit. Check ELECTROCAM_TIMEOUT_SECONDS."}\n'
            finally:
                if worker.returncode is None:
                    worker.kill()
                    await worker.wait()

    return StreamingResponse(stream(), media_type="application/x-ndjson",
                             headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"})


app.mount("/", StaticFiles(directory=Path(__file__).parent/"static", html=True))

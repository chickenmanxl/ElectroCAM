import base64
import json
import os
import sys
import threading
import time

import psutil
from pydantic import ValidationError

from .compute import LIMITS
from .physics import Settings
from .simulation import Assembly


def main():
    # Keep native CAD library messages out of the JSON stream. Serialize
    # writes, since a single mesh record can span thousands of pipe reads.
    channel = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)
    lock = threading.Lock()
    monitor = "--monitor" in sys.argv
    stopped = threading.Event()
    started = time.monotonic()
    job = None

    def emit(row):
        with lock:
            if monitor:
                row["wall"] = time.monotonic()-started
            print(json.dumps(row, allow_nan=False, separators=(",", ":")), file=channel, flush=True)

    def sample():
        nonlocal previous
        now = time.monotonic(), time.process_time()
        cpu = 100*(now[1]-previous[1])/max(1e-6, now[0]-previous[0])
        previous = now
        row = dict(kind="usage", rss=process.memory_info().rss, cpu=cpu)
        if job is not None:
            row.update(line=job.line, solves=job.solves, field=job.last_field,
                       samples=job.substeps, hits=job.hits, retries=job.retries,
                       activity=job.activity)
        emit(row)

    def heartbeat():
        if not stopped.wait(.25):
            sample()
        while not stopped.wait(1):
            sample()

    def finish(row):
        if monitor and not stopped.is_set():
            stopped.set()
            thread.join()
            sample()
        emit(row)

    if monitor:
        process = psutil.Process()
        previous = time.monotonic(), time.process_time()
        emit(dict(kind="setup", limits=LIMITS))
        thread = threading.Thread(target=heartbeat, daemon=True)
        thread.start()

    try:
        task, settings, code, files = json.load(sys.stdin)
        cfg = Settings.model_validate_json(settings)
        job = Assembly(cfg, code, {k: (name, base64.b64decode(data))
                                   for k, (name, data) in files.items()})
        if task == "preview":
            finish(job.preview())
        else:
            if monitor:
                emit(dict(kind="model", pilot=bool(job.plan), window=bool(job.window),
                          **job.model_info()))
            for row in job.run():
                if row["kind"] == "done":
                    finish(row)
                else:
                    emit(row)
    except ValidationError as err:
        e = err.errors()[0]
        finish(dict(kind="error", message=" ".join(map(str, (*e["loc"], e["msg"])))))
        return 2
    except Exception as err:
        finish(dict(kind="error", message=str(err) or type(err).__name__))
        return 2


if __name__ == "__main__":
    sys.exit(main())

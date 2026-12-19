import base64
import json
import os
import sys

from pydantic import ValidationError

from .physics import Settings
from .simulation import Assembly


def main():
    # Keep native CAD library messages out of the JSON stream.
    channel = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)

    def emit(row):
        print(json.dumps(row, allow_nan=False, separators=(",", ":")), file=channel, flush=True)

    try:
        task, settings, code, files = json.load(sys.stdin)
        cfg = Settings.model_validate_json(settings)
        job = Assembly(cfg, code, {k: (name, base64.b64decode(data))
                                   for k, (name, data) in files.items()})
        if task == "preview":
            emit(job.preview())
        else:
            for row in job.run():
                emit(row)
    except ValidationError as err:
        e = err.errors()[0]
        emit(dict(kind="error", message=" ".join(map(str, (*e["loc"], e["msg"])))))
        return 2
    except Exception as err:
        emit(dict(kind="error", message=str(err) or type(err).__name__))
        return 2


if __name__ == "__main__":
    sys.exit(main())

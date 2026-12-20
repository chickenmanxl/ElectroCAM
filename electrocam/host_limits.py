"""Persistent, shared simulation limits. Each worker gets an immutable snapshot."""
import json
import os
from pathlib import Path

import psutil
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import compute, storage


def resources():
    cpus = compute.cpu_capacity()
    ram = psutil.virtual_memory().total // 2**20
    container = None
    try:
        container = int(Path("/sys/fs/cgroup/memory.max").read_text()) // 2**20
    except (OSError, ValueError):
        pass
    maximum = {key: spec[2] for key, spec in compute.BUDGETS.items()}
    maximum.update(threads=min(cpus, 64) if compute.kernel else 1,
                   memory=min(ram, container) if container is not None else ram)
    return dict(cpus=cpus, ram=ram, container=container, maximum=maximum)


def snapshot(db):
    row = db.execute("SELECT revision, overrides FROM host_limits WHERE id=1").fetchone()
    saved = json.loads(row["overrides"]) if row else {}
    info = resources()
    # A restored database may be used on a smaller VM, or without OpenMP.
    defaults = compute.LIMITS.copy()
    effective = defaults | saved
    for key, maximum in info["maximum"].items():
        defaults[key] = min(defaults[key], maximum)
        effective[key] = min(effective[key], maximum)
    return dict(revision=row["revision"] if row else 0, limits=effective,
                defaults=defaults, **info)


router = APIRouter(prefix="/api/limits", dependencies=[Depends(storage.client)])


@router.get("")
def read():
    with storage.database() as db:
        return snapshot(db)


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    revision: int = Field(ge=0)
    # A null value restores all installation defaults.
    limits: dict[str, int] | None


@router.put("")
def save(edit: Edit):
    with storage.database() as db:
        db.execute("BEGIN IMMEDIATE")
        current = snapshot(db)
        if edit.revision != current["revision"]:
            raise HTTPException(409, "Limits changed in another window. Reopen Settings to reload.")
        overrides = {}
        if edit.limits is not None:
            maximum = current["maximum"]
            if edit.limits.keys() != maximum.keys():
                raise HTTPException(400, "Provide the complete set of simulation limits.")
            for key, value in edit.limits.items():
                low = 0 if key == "memory" else 1
                if not low <= value <= maximum[key]:
                    raise HTTPException(400, f"{key} must be between {low} and {maximum[key]:,}.")
                if value != current["defaults"][key]:
                    overrides[key] = value
        db.execute("INSERT OR REPLACE INTO host_limits VALUES (1, ?, ?)",
                   (edit.revision+1, json.dumps(overrides)))
        return snapshot(db)


def worker_env(limits):
    env = os.environ.copy()
    for key, (name, _, _) in compute.BUDGETS.items():
        env["ELECTROCAM_"+name] = str(limits[key])
    env["ELECTROCAM_MAX_THREADS"] = str(limits["threads"])
    env["ELECTROCAM_WORKER_MIB"] = str(limits["memory"])
    return env

"""Host resource budgets and optional OpenMP field kernel."""
import ctypes as ct
import os
from pathlib import Path

import numpy as np


def budget(name, default, maximum):
    value = int(os.getenv("ELECTROCAM_"+name, default))
    if not 1 <= value <= maximum:
        raise ValueError(f"ELECTROCAM_{name} must be between 1 and {maximum:,}")
    return value


def cpu_capacity():
    cores = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count() or 1
    try:
        quota, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()
        cores = min(cores, max(1, int(quota)//int(period)))
    except (OSError, ValueError, ZeroDivisionError):
        pass
    return cores


def capacity():
    return min(cpu_capacity(), budget("MAX_THREADS", 4, 64))


def load():
    mode = os.getenv("ELECTROCAM_SOLVER", "auto")
    if mode == "scipy":
        return None
    if mode not in ("auto", "openmp"):
        raise ValueError("ELECTROCAM_SOLVER must be auto, openmp or scipy")
    try:
        kernel = ct.CDLL(str(Path(__file__).with_name("_pcg.so"))).pcg
    except OSError:
        if mode == "auto":
            return None
        raise
    vector = np.ctypeslib.ndpointer(dtype=np.float64, ndim=1, flags="C_CONTIGUOUS")
    adjacency = np.ctypeslib.ndpointer(dtype=np.int32, ndim=2, flags="C_CONTIGUOUS")
    kernel.argtypes = [ct.c_int, adjacency, vector, vector, vector, ct.c_int,
                       ct.c_int, ct.c_double, ct.POINTER(ct.c_int)]
    kernel.restype = ct.c_int
    return kernel


kernel = load()
MAX_THREADS = capacity() if kernel else 1
# Each entry is the environment suffix, installation default and accepted maximum.
BUDGETS = {
    "cells": ("MAX_CELLS", 2_000_000, 100_000_000),
    "export": ("MAX_EXPORT_CELLS", 64_000_000, 512_000_000),
    "solves": ("MAX_SOLVES", 3000, 1_000_000),
    "segments": ("MAX_SEGMENTS", 5000, 100_000),
    "timeout": ("TIMEOUT_SECONDS", 1800, 2**31-1),
}
LIMITS = {key: budget(*spec) for key, spec in BUDGETS.items()}
LIMITS.update(threads=MAX_THREADS, engine="OpenMP" if kernel else "SciPy",
              memory=int(os.getenv("ELECTROCAM_WORKER_MIB", "0")))


def accelerated(adj, diag, rhs, guess, threads, maxiter, tol):
    n = len(diag)
    if (not 0 < n <= 100_000_000 or adj.shape != (n, 6) or adj.min() < 0
            or adj.max() > n or rhs.shape != (n,) or guess.shape != (n,)):
        raise ValueError("Invalid compact field arrays")
    # Avoid synchronization costs on small local windows.
    team = min(threads or MAX_THREADS, MAX_THREADS, max(1, n//20000))
    x = np.append(guess, 0.)
    used = ct.c_int()
    iterations = kernel(n, adj, diag, rhs, x, team, maxiter, tol, ct.byref(used))
    if iterations == -2:
        raise MemoryError("Not enough memory for the field solver")
    # Recompute the true residual independently of the iterative recurrence.
    error = diag*x[:-1] - rhs
    for col in adj.T:
        error -= x[col]
    residual = np.sqrt(np.sum(error**2)/np.sum(rhs**2))
    return x[:-1], iterations, residual, used.value

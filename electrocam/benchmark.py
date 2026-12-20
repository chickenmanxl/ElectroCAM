"""Compare the same cold-start bath field at several solver thread counts."""
from statistics import median
from time import perf_counter

import numpy as np

from . import compute, host_limits, storage
from .physics import Settings
from .simulation import Assembly, DEMO


def main():
    native = compute.kernel
    old_max = compute.MAX_THREADS
    if (storage.data_dir()/"electrocam.sqlite3").exists():
        storage.initialize()
        compute.MAX_THREADS = host_limits.read()["limits"]["threads"]
    cases = [("SciPy", 1)]
    if native:
        cases += [("OpenMP", t) for t in sorted({1, 2, 4, compute.MAX_THREADS})
                  if t <= compute.MAX_THREADS]
    print("Serpentine start, 0.15 mm bath. Median of three fields after warmup.")
    print("Solver  Threads  Wet cells  Iterations   Current [A]  Seconds")
    reference = None
    try:
        for name, threads in cases:
            compute.kernel = native if name == "OpenMP" else None
            job = Assembly(Settings(pitch=.15, threads=threads), DEMO, {})
            times = []
            for _ in range(4):
                job.cache = job.previous = None
                start = perf_counter()
                field = job.field(job.position)
                times.append(perf_counter()-start)
            if reference is None:
                reference = field
            np.testing.assert_allclose(field.potential, reference.potential, atol=1e-8)
            np.testing.assert_allclose(field.amps, reference.amps, rtol=1e-8)
            print(f"{name:7} {field.threads:7} {field.cells:10,} {field.iterations:11}"
                  f" {field.amps:13.8f} {median(times[1:]):8.3f}")
    finally:
        compute.kernel = native
        compute.MAX_THREADS = old_max


if __name__ == "__main__":
    main()

# Sizing and monitoring an ElectroCAM job

Start with **4 vCPUs and 8 GiB of guest RAM** on a dedicated Proxmox VM. Keep the default Compose budgets for the first job. If the VM also runs OpenFOAM, benchmark when the other solver is idle, then repeat under your usual load. The Docker image builds its own CPU solver. No GPU, OpenFOAM installation or MPI configuration is needed.

## Check a new part before a long run

1. Load the models and program. Select **Assembly → Moving tool window** for a large part and try a short representative cut at your intended pitch. A wide bath can need a larger margin than a local jet. [Check the margin and pitch](process.md) against current, clearance and removal.
2. Click **Update preview → Status**. Check stock dimensions, triangle count, grid dimensions and cell counts. The model panel shows the padded calculation grid and the grid needed for final STL extraction. A unit error can make either count enormous.
3. Click **Run simulation**. You can switch between **3D preview** and **Status** without stopping the job. The progress bar measures distance along the current pass. A dwell takes time without moving the bar. Variable overcut and automatic Z use a measurement pass, then a fresh corrected pass. Counters restart for the second pass. Rebuilding the stock and writing the mesh can continue after the path reaches 100%.
4. Use **Save log** for the current statistics and up to 200 recent events. **Export → Segment data** gives the completed path in CSV. Save the project with results to reopen its recorded statistics. Older saved runs may lack resource samples.

**Worker time** measures elapsed seconds in the simulation worker after startup, shown as minutes and seconds. The top **Simulated time** is motion and dwell time on the path. Worker CPU is sampled across all worker threads, so 250% is about 2.5 cores. RAM shows resident memory of that process. Both readings exclude the browser, web server and other jobs on the VM. After completion the readings show the last sample. The peak is the highest sample, so brief memory spikes can be missed. For the whole container, run `sudo docker compose stats electrocam` in the checkout.

**Solver** shows the active liquid cells, thread count, conjugate gradient iterations and relative residual for the latest completed field. Only liquid connected to both electrodes enters this solve. A new field can be in progress while the previous field's statistics are visible. A high iteration count indicates more work per field. More threads do not reduce the number of physical steps required.

## Why there are separate limits

The defaults are engineering budgets for a small shared installation. They are neither physical constants nor guaranteed fits. Memory also depends on the fraction of wet cells, CAD complexity, number of edited tiles and surface area. Halving pitch at fixed dimensions gives roughly **8×** as many grid cells and often **2×** as many path segments, even before extra iterations and retries.

| Host setting in `.env` | Default | What consumes it |
| --- | ---: | --- |
| `ELECTROCAM_MAX_CELLS` | 2,000,000 | Full assembly or local window with padding. Occupancy, masks, labels, distance searches and potentials share memory with the field solver. |
| `ELECTROCAM_MAX_EXPORT_CELLS` | 64,000,000 | Window mode rebuilds the entire stock once for the STL. A single float32 buffer at this size takes about 244 MiB, plus temporary arrays and surface triangles. |
| `ELECTROCAM_MAX_SEGMENTS` | 5,000 | Per pass, including travel. Also bounds compensation station expansion. Playback, trace size and browser work grow with each segment. |
| `ELECTROCAM_MAX_SOLVES` | 3,000 | Per pass, counting field recalculations during erosion and feed retries. Several segments can reuse one field. A single long dwell can require many fields. |
| `ELECTROCAM_TIMEOUT_SECONDS` | 1,800 | Worker deadline shared by import, both passes and export. Queue time is separate. Check reverse proxy timeouts too. |
| `ELECTROCAM_MEMORY` | 3g | Compose memory limit shared by the server and worker. Exceeding it can kill a job before a software limit triggers. |
| `ELECTROCAM_MAX_THREADS` | 4 | Host ceiling for the OpenMP field solve. CPU affinity and a visible cgroup v2 CPU quota can lower it. |
| `ELECTROCAM_SOLVER` | auto | Load OpenMP if available and fall back to SciPy otherwise. Use `scipy` for reference runs or `openmp` to require the compiled kernel. |

At 0.1 mm, a 50 × 50 × 10 mm block has **25 million** unpadded stock cells. The example cathode with a 1.5 mm margin uses **303,104** local cells. Export uses **506 × 506 × 106 = 27,139,816** padded cells. Reducing the margin cannot fix an export overrun. At 0.05 mm the same stock alone has 200 million cells. Check available memory and triangle count before attempting a rebuild at that pitch.

The request size (32 MiB), source size (500,000 characters), expanded program (10,000 blocks) and triangle limits (1 million per input, 2 million final) bound parsing, CAD import, meshing and transfer costs independently. These stay fixed. The 24 MB playback mesh budget limits intermediate surface snapshots. It leaves the erosion calculation and final STL resolution unchanged.

## Tune the VM

Start with **Assembly → Field solver threads → Auto**. The worker uses at most one thread per 20,000 active cells, rounded down with a minimum of one. A small window can run on one thread even on a large VM. For a comparison, limit the job to one or two threads. This choice is saved with project inputs and settings. The host ceiling still applies after restoring them.

Run the following inside the Ubuntu checkout when no simulation is running. This benchmark starts a separate process in the container and does not use the web queue.

```bash
sudo docker compose exec electrocam python -m electrocam.benchmark
```

The benchmark times the first field at 0.15 mm, including connectivity, assembly and current calculation. It checks potentials and total current against SciPy, discards a warmup and reports the median of three solves per configuration. Compare the seconds column, then time a full representative job using the Status tab. On a multi-socket host, additional threads may contend for memory bandwidth or wait at synchronization barriers.

OpenMP divides the six-neighbor matrix operation and vector updates across threads. Fixed blocks sum dot products in a consistent order. The original SciPy path and the accelerated path use the same interface resistance, warm start and Jacobi-preconditioned conjugate gradient method. Both target a relative residual of 1e-9, allow up to 1,500 iterations and check the true residual and electrode current balance. A failed numerical check stops the simulation. Motion stays in order because erosion, feed and clearance all depend on the previous stock state. The service still runs one web job at a time.

### Raise only the budget you hit

For example, if the working grid fits comfortably and a long path reaches the step budget, edit the existing `.env` entries in the checkout. Preserve your network and authentication settings.

```dotenv
ELECTROCAM_MAX_SEGMENTS=15000
ELECTROCAM_MAX_SOLVES=10000
ELECTROCAM_TIMEOUT_SECONDS=7200
```

For a larger grid, increase guest memory and the Compose memory budget first if measurements warrant it. Leave room for Ubuntu, other services and mesh extraction. Raise one cell budget at a time and retest the short cut through export. Configuration validation accepts positive integers up to 100 million solve cells, 512 million export cells, 100,000 segments, 1 million solves and 64 threads. These upper bounds catch input mistakes. They are not sizing recommendations.

After changing `.env`, wait for current jobs to finish and apply the settings. If upgrading the software, [rebuild the image first](setup.md#update-an-installation).

```bash
sudo docker compose config --quiet
sudo docker compose up -d --wait
sudo docker compose logs --tail 50 electrocam
```

Refresh the page. The effective limits are also available at `GET /api/defaults` under `limits`. API clients can set `threads` in settings (0 for automatic) and send `X-ElectroCAM-Monitor: 1` alongside `X-ElectroCAM: 1` for status records. Leave the monitor header off to keep the usual stream sequence.

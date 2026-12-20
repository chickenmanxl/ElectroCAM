# Sizing and monitoring an ElectroCAM job

Start with **4 vCPUs and 8 GiB of guest RAM** on a dedicated Proxmox VM. Keep the default Compose budgets for the first job. If the VM also runs OpenFOAM, benchmark when the other solver is idle, then repeat under your usual load. The Docker image builds its own CPU solver. No GPU, OpenFOAM installation or MPI configuration is needed.

## Change limits in the web app

1. Open **Settings** in the top bar. The resource summary shows the solver, usable logical CPU count, system RAM and any detected cgroup v2 memory cap.
2. Change the relevant fields. Grid entries are cell counts, time is in seconds and the optional RAM cutoff is in MiB. The summary formats large counts and shows time as hours, minutes and seconds.
3. Click **Save limits**. New previews and simulations use the saved values immediately. Running and queued jobs retain the limits in effect at submission. Replayed results show the recorded limits.
4. To undo all overrides, choose **Restore defaults**, review the values, then click **Save limits**. Closing without saving discards edits.

These limits apply to all users of the host. Anyone with access to the app can change them. ElectroCAM saves overrides in the same SQLite database as projects and includes them in [database backups](host.md#back-up-the-workspace). **Projects → Settings** stores reusable job inputs. Opening a project or profile leaves the shared limits alone.

**RAM has two controls.** Leave **Worker RAM cutoff** blank to disable the extra check. A value such as 2048 stops a job when the worker's resident memory exceeds 2 GiB at a sample. The server polls about every 200 ms. This cannot catch every spike or account for other processes. The Docker memory limit covers the entire container and stays under Compose control. If Docker allows 3 GiB, giving the VM 16 GiB still leaves the container at 3 GiB. To allocate more, see [deployment settings](#deployment-settings).

## Check a new part before a long run

1. Load the models and program. Select **Assembly → Moving tool window** for a large part and try a short representative cut at your intended pitch. A wide bath can need a larger margin than a local jet. [Check the margin and pitch](process.md) against current, clearance and removal.
2. Click **Update preview → Status**. Check stock dimensions, triangle count, grid dimensions and cell counts. The model panel shows the padded calculation grid and the grid needed for final STL extraction. A unit error can make either count enormous.
3. Click **Run simulation**. You can switch between **3D preview** and **Status** without stopping the job. The progress bar measures distance along the current pass. A dwell takes time without moving the bar. Variable overcut and automatic Z use a measurement pass, then a fresh corrected pass. Counters restart for the second pass. Rebuilding the stock and writing the mesh can continue after the path reaches 100%.
4. Use **Save log** for current statistics and the full event history of this run. **Export → Segment data** gives the completed path in CSV. Save the project with results to reopen its recorded statistics. Older saved runs may lack resource samples.

**Worker time** measures elapsed seconds in the simulation worker after startup, shown as minutes and seconds. The top **Simulated time** is motion and dwell time on the path. Worker CPU is sampled across all worker threads, so 250% is about 2.5 cores. RAM shows resident memory of that process. Both readings exclude the browser, web server and other jobs on the VM. After completion the readings show the last sample. The peak is the highest sample, so brief memory spikes can be missed. For the whole container, run `sudo docker compose stats electrocam` in the checkout.

**Solver** shows the active liquid cells, thread count, conjugate gradient iterations and relative residual for the latest completed field. Only liquid connected to both electrodes enters this solve. A new field can be in progress while the previous field's statistics are visible. A high iteration count indicates more work per field. More threads do not reduce the number of physical steps required.

## Reading the activity log

Open **Status → Expand** for a larger terminal view. New lines appear at the bottom. Scrolling up pauses automatic scrolling. Select **Follow latest** to return to the newest entry. The screen retains the most recent 1,000 entries. **Save log** includes earlier entries too.

![Expanded activity log during a sample run](activity-log.png)

- The opening entries describe each model, grid, process, target spacing and resource limits. During long calculations the worker reports the current operation, source line, CPU and memory.
- Each output segment records its source line, endpoint, length, power, feed or dwell, simulated time, conservative gap, removal and electrical statistics. Correction vectors appear on the revised pass. Counts marked with a plus sign are new field solves for this segment. A cache hit reuses a field, including the common lookup between feed planning and integration.
- **Removed** gives the volume lost during this segment and the cumulative total for this pass. Use the difference between successive `removed_mm3` values in the segment CSV for the same check. Current can flow below the dissolution threshold, so check removal as well as amps.
- **Last field** shows how many stock cells had a nonzero dissolution rate. In jet mode it also reports the center used for the last field in that segment, in work coordinates. The solver samples during motion and snaps to the grid. A 0.025 mm move at 0.05 mm pitch can share a center with adjacent moves.
- **Stock updated** identifies a new playback surface. The 3D view labels its segment and any extra volume removed since then. For example, a 19.4 mm path at 0.05 mm pitch targets a snapshot about every 0.40 mm, at the next eligible segment. This can take many solves. In moving window mode use the cube to view the local cut. The overview shows the original assembly until the full stock is rebuilt.
- **Pass time [s]** reports cumulative measured time in clearance queries, field construction and solve, dissolution updates, window shifts and playback mesh extraction. Other costs include import, feed planning, output encoding and final mesh export. A segment can contain many internal samples even if the feed stays constant.

### Why CPU usage varies

Electrical solves share work across OpenMP threads. Clearance searches first reject tool surface points whose distance to the stock bounding box already exceeds a known nearest distance. Large remaining batches can use several CPU threads. Tiny searches, sequential feed decisions, voxel bookkeeping and portions of geometry processing can still occupy a single CPU. Additional cores help most when large field solves dominate.

Dissolution touches only cells with nonzero removal rates and any immediate neighbors receiving excess loss. Fractional loss alone leaves the electrical boundary in place. The solver can reuse the field at the same snapped tool position while solid occupancy and masks stay unchanged. After a window shift it keeps overlapping voxels, samples incoming slices and can reuse the previous local potential as an initial guess. A changed interface still requires new connectivity checks and a coupled solve across the connected liquid. Some operations still scan the local grid, and STL export reconstructs the full workpiece once.

## Why there are separate limits

The defaults are engineering budgets for a small shared installation. They are neither physical constants nor guaranteed fits. Memory also depends on the fraction of wet cells, CAD complexity, number of edited tiles and surface area. Halving pitch at fixed dimensions gives roughly **8×** as many grid cells and often **2×** as many internal motion samples, even before extra iterations and retries.

| Setting | Default | What consumes it |
| --- | ---: | --- |
| Solve grid cells | 2,000,000 | Full assembly or local window with padding. Occupancy, masks, labels, distance searches and potentials share memory with the field solver. |
| Export grid cells | 64,000,000 | Window mode rebuilds the entire stock once for the STL. A single float32 buffer at this size takes about 244 MiB, plus temporary arrays and surface triangles. |
| Segments per pass | 5,000 | Per pass, including travel. Also bounds compensation station expansion. Playback, trace size and browser work grow with each segment. |
| Field solves per pass | 3,000 | Per pass, counting field recalculations during erosion and feed retries. Several segments can reuse one field. A single long dwell can require many fields. |
| Job time limit [s] | 1,800 | Worker deadline shared by import, both passes and export. Queue time is separate. Check reverse proxy timeouts too. |
| Worker RAM cutoff [MiB] | Off | Stops the current worker when its sampled resident memory exceeds the cutoff. |
| `ELECTROCAM_MEMORY` (Compose) | 3g | Compose memory limit shared by the server and worker. Exceeding it can kill a job before a software limit triggers. |
| Maximum solver threads | 4 | Host ceiling for the OpenMP field solve. CPU affinity and a visible cgroup v2 CPU quota can lower it. |
| `ELECTROCAM_SOLVER` (Compose) | auto | Load OpenMP if available and fall back to SciPy otherwise. Use `scipy` for reference runs or `openmp` to require the compiled kernel. |

At 0.1 mm, a 50 × 50 × 10 mm block has **25 million** unpadded stock cells. The example cathode with a 1.5 mm margin uses **215,784** local cells. Export uses **506 × 506 × 106 = 27,139,816** padded cells. Reducing the margin cannot fix an export overrun. At 0.05 mm the same stock alone has 200 million cells. Check available memory and triangle count before attempting a rebuild at that pitch.

The request size (32 MiB), source size (500,000 characters), expanded program (10,000 blocks) and triangle limits (1 million per input, 2 million final) bound parsing, CAD import, meshing and transfer costs independently. These stay fixed. The worker shares 24 MB across intermediate surfaces, spacing them by at least one voxel pitch or 1/48 of the path, whichever is larger. It simplifies oversized snapshots for display. Small surface details may be lost in playback. The erosion calculation and final STL keep the requested pitch. Previously saved runs retain their original snapshots. Rerun to generate missing frames.

## Tune the VM

In Proxmox, one socket with eight enabled virtual cores gives Ubuntu eight vCPUs. Each can run one software thread at a time. Host scheduling, simultaneous multithreading and other VMs affect throughput. ElectroCAM uses CPU affinity and any visible Linux cgroup v2 CPU quota to estimate usable CPUs. Fractional quotas round down to a minimum of one. SciPy uses one solver thread.

For an eight-vCPU VM, try **Settings → Maximum solver threads → 8** and leave the project on **Auto**. Compare four and eight threads on the same part. If another solver is busy on that VM, try fewer threads to leave it CPU time. A worker reading of 400% represents about four logical CPUs in use.

Start with **Assembly → Field solver threads → Auto**. The worker uses at most one thread per 20,000 active cells, rounded down with a minimum of one. A small window can run on one thread even on a large VM. For a comparison, limit the job to one or two threads. This choice is saved with project inputs and settings. The host ceiling still applies after restoring them.

Run the following inside the Ubuntu checkout when no simulation is running. This benchmark starts a separate process in the container and does not use the web queue.

```bash
sudo docker compose exec electrocam python -m electrocam.benchmark
```

The benchmark times the first field at 0.15 mm, including connectivity, assembly and current calculation. It checks potentials and total current against SciPy, discards a warmup and reports the median of three solves per configuration. Compare the seconds column, then time a full representative job using the Status tab. On a multi-socket host, additional threads may contend for memory bandwidth or wait at synchronization barriers.

OpenMP divides the six-neighbor matrix operation and vector updates across threads. Fixed blocks sum dot products in a consistent order. The original SciPy path and the accelerated path use the same interface resistance, warm start and Jacobi-preconditioned conjugate gradient method. Both target a relative residual of 1e-9, allow up to 1,500 iterations and check the true residual and electrode current balance. A failed numerical check stops the simulation. Motion stays in order because erosion, feed and clearance all depend on the previous stock state. The service still runs one web job at a time.

### Raise only the budget you hit

If a long path reaches the step budget, try **Settings → Segments per pass** at 15,000. If necessary, change **Field solves per pass** to 10,000 and **Job time limit** to 7,200 seconds. Click **Save limits**.

For a larger grid, increase guest memory and the Compose memory budget first if measurements warrant it. Leave room for Ubuntu, other services and mesh extraction. Raise one cell budget at a time and retest the short cut through export. Configuration validation accepts positive integers up to 100 million solve cells, 512 million export cells, 100,000 segments, 1 million solves and 64 threads. These upper bounds catch input mistakes. They are not sizing recommendations.

### Deployment settings

The `.env.example` file lists installation defaults. The UI overrides only fields that differ from those defaults. Saved overrides take precedence when you edit `.env`. The server clips thread and RAM settings to detected resources when loading a database on a smaller host.

To change Docker's container memory allocation, edit `ELECTROCAM_MEMORY` in `.env` (for example, `12g` on a dedicated 16 GiB VM with adequate free RAM). The app has no access to the Docker socket. After changing `.env`, wait for current jobs to finish and apply the settings. If upgrading the software, [rebuild the image first](setup.md#update-an-installation).

```bash
sudo docker compose config --quiet
sudo docker compose up -d --wait
sudo docker compose logs --tail 50 electrocam
```

Refresh the page. API clients with the `X-ElectroCAM: 1` header can read `GET /api/limits` and submit `PUT /api/limits` with the returned revision and a limits object containing exactly the integer fields listed in `maximum`. Send `limits` as null to restore defaults. A stale revision returns HTTP 409. The effective limits are also available at `GET /api/defaults` under `limits`. API clients can set `threads` in settings (0 for automatic) and send `X-ElectroCAM-Monitor: 1` alongside `X-ElectroCAM: 1` for status records. Leave the monitor header off to keep the usual stream sequence.

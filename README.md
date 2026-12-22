# ElectroCAM

ElectroCAM is a self-hosted, three-axis electrochemical machining simulator and G-code postprocessor. Load stock, a translating cathode, optional insulation and a toolpath. Inspect the voxel model, simulate dissolution, replay the feed schedule, and export a normalized NC program, the final STL and a CSV trace.

![ElectroCAM showing the example workpiece, 2 mm cylindrical cathode and feed-colored pass](docs/preview.png)

**Use the results for simulation and process development.** The example material and interface parameters are illustrative. A computed clearance cannot guarantee a short-free cut. Verify geometry, power control, work offsets, feeds and machine behavior independently. ElectroCAM has no machine connection or hardware interlock.

## Start on Ubuntu with Docker Compose

**[Install ElectroCAM on an Ubuntu or Proxmox VM](docs/setup.md)** covers Docker installation, LAN access, a first simulation and reopening a saved project. For an existing host, use the [update instructions](docs/setup.md#update-an-installation) or [troubleshooting table](docs/setup.md#troubleshooting).

For a quick start on a trusted private network with Docker Engine and the Compose plugin already installed, run the following on your x86-64 VM. Check the bind address before starting.

```sh
git clone https://github.com/chickenmanxl/ElectroCAM.git
cd ElectroCAM
cp -n .env.example .env
chmod 600 .env
nano .env
sudo docker compose up --build -d --wait
```

Open **http://VM-LAN-IP:8080** from your LAN or Twingate client. For example, use [http://192.168.1.50:8080](http://192.168.1.50:8080) for a VM at 192.168.1.50. Use `hostname -I` on the VM to find its LAN address. Click **Run simulation** to run the built-in example. The viewer uses WebGL 2 with a Canvas fallback.

**Network change for existing installations.** Compose now publishes 8080 on all IPv4 interfaces by default. Use a private VM and restrict network access. Anyone who can reach an unprotected host can read and edit the shared workspace. To bind a specific VM address, change the port or enable a password, see [.env.example](.env.example) and the [LAN, Twingate and reverse proxy guide](docs/host.md). Use `ELECTROCAM_BIND=127.0.0.1` for loopback only.

## Projects, settings and calibration

- **Projects → Projects** saves input geometry, source G-code and settings on the host. Include completed results to reopen playback, STL, NC, Klipper and CSV exports without solving again. Use **Update** or **Save a copy** after edits.
- **Projects → Settings** saves reusable setups. Mark one as the host startup profile to load it automatically in future sessions. Powered Klipper output always requires a fresh selection.
- **Process → Calibration profiles** accepts measured slot widths once by entry or CSV import. It averages the readings and calculates radial overcut. Optionally fit efficiency from measured mass loss and a matching simulation. Apply a profile to future jobs or save it in a startup setup.

The named Docker volume survives container recreation. Keep it when upgrading. [Read the calibration and backup instructions](docs/host.md#record-a-calibration). The app does not autosave unsaved edits.

## Fusion and other milling CAM programs → Klipper

1. Post one three-axis setup and tool. For Fusion choose **Grbl** and **Safe Retracts → Clearance Height**. For a nominal wall use **2D Contour → Passes → Compensation Type → Off** with no leads, overlap, stock allowance or ramps. For an existing tool-center path keep **In computer**.
2. Open **G-code → Milling CAM · Fusion / Grbl** and load the posted file. **Path reference** defaults to **Tool center** each time you open a file. For a wall choose **Inside** or **Outside** for a closed profile, or **Wall left · tool right** or **Wall right · tool left** relative to travel. For +X travel along a wall at Y0, a Ø2 mm tool with 0.10 mm overcut runs at Y−1.10 for a left wall and Y+1.10 for a right wall. Older saved jobs preserve the previous tool side under a Legacy label. Reselect the desired wall side to change it. Enter the round active tip diameter and either the radial overcut per side or the measured width of a straight test slot.
3. Enter the actual starting XYZ in Assembly. Preview the dashed pink nominal wall and the colored compensated centerline. By default the XY offset is the active radius plus radial overcut and the tool follows posted Z. Try **Edge sample** with the default assembly for an [8 × 5 mm wall](electrocam/static/edge-example.nc), or **Milling sample** for a [centerline example](electrocam/static/milling-example.nc).
4. Check power states, simulate, then open **Export → Klipper · .gcode**. Map the origin and check travel. Start with **Motion only** and electrically isolate the loads. **Two fan headers · ECM + pump** uses separate Klipper digital outputs with adjustable prime and flush times. The pump runs through travel while ECM power follows the simulation. Single-output and macro options remain available.

The [milling-to-Klipper guide](docs/klipper.md) covers the input dialect, safe-retract replacements, power timing, start position, travel checks and output examples. Set **Assembly → Target segment length** to control output spacing (1 mm for new web jobs). ElectroCAM retains finer internal clearance and erosion steps, splits at feed changes, and keeps the segment budget as a ceiling. See [motion sampling and segment length](docs/process.md#target-segment-length). The Klipper file is built from the simulated segments. A separate Generic NC download retains the original milling-style output format.

## Variable overcut and automatic Z

In **G-code → Milling CAM**, choose either or both of these options. They default to off when you open a file.

- **Variable overcut from simulation** needs an edge and cut side. The first simulation measures the width of the dissolved region toward the wall at your chosen depth. ElectroCAM adjusts the centerline along the pass. Enter a measured initial overcut if available or leave the radial value blank to start at zero.
- **Automatic Z** offers two cut goals. **Blind cut** targets the posted floor. **Through cut** accepts breakthrough and lowers the tip where the first simulation leaves metal. In both modes the trial tip height is posted Z plus **Initial Z lift**, which defaults to the target gap. Leave Automatic Z off for files that already specify cathode heights.

The tool center can run outside the stock. ElectroCAM samples toward the wall or searches around a tool-center path. If it cannot measure Z, it keeps the starting lift there and reports the missing measurement. Both simulations still check clearance against the stock, masks and tool insulation.

Try **G-code → Try variable XY + Z sample → Run simulation** with the default assembly. **Update preview** shows the starting estimate. A run measures dissolution and then simulates the revised path from fresh stock. Pink dashes show the nominal wall, amber dashes show the initial path, and the colored line shows the path used for export.

Use flat passes with separate vertical approaches and retracts. If a blind trial cuts through the stock, try a larger lift to start the electrode higher without changing the programmed floor or feed controller's gap settings. Inspect the reported correction ranges, warnings, floor error or remaining metal, and final surface before using any output. This is one bounded correction, so residual errors can remain or increase. Read the [setup, assumptions and worked example](docs/klipper.md#variable-overcut-and-automatic-z) before applying it to your own part.

## Larger parts and finer resolution

In **Assembly → Simulation region**, choose **Moving tool window** for a local cut on large stock. Enter the voxel pitch and the margin around the tool. **Update preview** reports separate cell counts for the solve and the final STL. Use the viewport cube to switch between a close-up of the voxel window and the original assembly with the window outlined.

A test with a 50 × 50 × 10 mm workpiece, the example cathode, 0.1 mm pitch and a 1.5 mm margin used **215,784 cells per window**. The full stock reconstruction used 27,139,816 cells once at export. The test was a short jet pass. A smaller tool also passed a 0.05 mm pitch test. Runtime still grows with tool size, wet volume, path length and resolution.

The window moves on a fixed world lattice. It stores fractional changes so a return pass cuts the previously eroded surface. The window walls block current and only material inside the window can dissolve. **Keep Full assembly for a bath whenever feasible.** Repeat local studies with a wider margin to check current, volume and gap sensitivity.

## Materials and electrolytes

Open **Process** to choose iron, aluminum, copper, nickel or titanium. Choose a conductivity preset for aqueous NaCl or NaNO₃ at 5, 10 or 15 wt% and 20 °C, or enter a measured conductivity. All values remain editable. Workpiece presets populate mass, density and assumed valence. Salt presets populate conductivity. Efficiency, passivation and polarization require separate calibration.

See the **[process and resolution guide](docs/process.md)** for a worked example, option definitions, reference values, model assumptions, checks for window size and troubleshooting.

## Set up a part

1. In **Assembly**, click each example model to replace it. Use closed, manifold solids. STL and OBJ coordinates are in mm. STEP uses Open CASCADE's millimeter transfer. Core 3MF supports model units, build transforms and components in one model file. Boolean-union overlapping solids within a role before exporting. Avoid self-intersections and coincident faces.
2. Position the workpiece and fixed mask in work coordinates. Put the active cathode and moving sleeve in the same local tool coordinates. The local origin follows the program. A flat tip centered at local XYZ zero is convenient. Enter the tool's actual initial work coordinates under **Tool start**. The built-in tool is a flat-ended Ø2 × 4 mm cylinder with its tip at local Z zero. The example stock spans X ±6, Y ±4 and Z −2 to 0 mm.
3. Under **Process**, choose bath, jet or film. Enter the measured electrode, electrolyte and material parameters. The passive-film resistance models the anode interface. The wetting film depth describes the physical extent of liquid.
4. In **G-code**, open or paste the source program. Choose voxel pitch ≤ minimum gap < target gap. Use several cells through important gaps and the thinnest insulation. Start coarse, then repeat with smaller pitch to check sensitivity.
5. Click **Update preview**. Inspect the initial gap, model alignment and toolpath. The cube button switches between original and voxel-derived surfaces. Eye buttons hide geometry without changing the simulation. Drag to orbit, shift-drag to pan, scroll to zoom. The path is drawn over the solids for visibility. Preview checks initial clearance only.
6. Run, then scrub the timeline. The top gap is the smallest swept lower bound so far. The timeline shows the selected segment's bound. White dashed lines are rapids. Gray dotted lines are unpowered feeds. The chart is indexed by segment, and playback speed is in segments per second. The stock label shows which segment supplied the latest Marching Cubes surface and how much more material has dissolved since then. Large playback surfaces are simplified to keep snapshots available throughout the pass. The STL keeps the requested pitch. See [reading the activity log](docs/performance.md#reading-the-activity-log) to check removal and jet motion.
7. Use **Export** for Klipper `.gcode`, generic `.nc`, binary `.stl` in mm or `.csv`. The CSV includes source line, endpoint, feed, elapsed time, segment and cumulative clearance bounds, mean current, peak current density, removed volume, active cells, residual and solve count. A failed run leaves diagnostic steps available and withholds exports. Editing inputs invalidates prior results.

## Strict ECM program dialect

These rules apply to **Strict ECM program**, the original API default. The browser defaults to the [milling importer](docs/klipper.md), which accepts additional words and manages power across rapids.

| Input | Interpretation |
| --- | --- |
| G20, G21, G90, G91, G94 | Inch or mm, absolute or incremental XYZ, feed per minute. Defaults are mm and absolute. |
| G0 | Unpowered linear travel. The rapid setting estimates time for generic NC and becomes an explicit travel feed in Klipper output. Controllers that use dogleg rapids can follow a different path. |
| G1, G2, G3 | Feed moves require a positive modal F. XY arcs use incremental I/J or signed R, with optional helical Z. G17 and G91.1 are supported. |
| G4 P | Dwell in seconds, up to 3600 per block. |
| M3, M4, M5 | Explicit power on, on and off. Place commands on separate lines. Explicit mode starts off. Turn power off before rapids. Optional S on M3/M4 is preserved and has no effect on simulated voltage. |
| M2, M30 | Program end. No executable blocks may follow. |

If the source contains no power commands, the simulator assumes power on during feed and dwell and off during rapid. **No power switching is inserted** in that mode. Verify the actual power sequence separately. Comments and line numbers are discarded. Output uses G21 G90 G17 G94 and linearized XYZ endpoints with F on every G1. G0 remains rapid. Initial position is a precondition, recorded as a comment. Unsupported commands, including machine homing, work offsets, compensation, macros and rotary axes, are rejected.

## Numerical model

- In full mode a fixed Cartesian grid covers the stock and the swept tool bounds plus three cells of padding per side. VTK scan conversion samples solid occupancy at cell centers. Fixed and moving insulators exclude electrolyte and electrode faces. The cathode and sleeve translate by whole cells for field assembly. The controller checks continuously translated voxel boxes.
- Bath fills free cells. Jet radius is measured from the tool axis. Film spread adds a separate radial distance beyond the jet, defaulting to one extra jet radius. Film alone wets cells within a specified distance of stock. Only six-connected liquid regions touching both electrodes conduct. A powered step with no such path stops the job.
- A cell-centered finite-volume discretization solves ∇·(κ∇φ) = 0 for uniform conductivity κ. Insulators, dry faces and grid walls have zero normal flux. At each electrode the half-cell electrolyte resistance is in series with an area-specific polarization resistance. The anode includes an additional passive-film resistance. With pitch h in meters, face current density is the electrode-to-liquid potential drop divided by h/(2κ) + R. The anode is at applied voltage and the cathode at zero. Jacobi-preconditioned conjugate gradients must meet residual and current-balance checks. Unchanged discrete configurations reuse the field.
- Current below the anode threshold carries charge without dissolving metal. Above threshold the normal recession speed in SI units is η M j/(ρ z F), where F is the Faraday constant. The solver sums face contributions into fractional cell volume. Updates remove at most 0.3 cell volumes at the fastest cell before redistribution. A depleted cell's excess transfers to unmasked face neighbors in proportion to remaining material. If capacity is inadequate, the step ends at the first depletion. Partly filled cells still block current and motion until empty.
- The planner checks motion internally at a pitch or less, refining to half a pitch for depth changes, changing clearance and close passes. It estimates approach over the next pitch and uses nearby recession and proportional gap feedback to cap the programmed feed. It retries slower feeds for an approaching obstruction within the same move. This is a local heuristic. The target is a setpoint and can be missed. The solver does not change the requested path to avoid obstacles.
- The clearance check uses the maximum-coordinate distance between voxel boxes, including insulation. For each half segment of length L with endpoint gaps a and b, (a + b − L)/2 bounds clearance from below because translation by L can change distance by at most L. If that estimate falls below the minimum, the planner checks the possible minima of the translated voxel-box distances. Powered feeds can take shorter verified steps and retry at a lower feed before a blocked step, including across consecutive powered blocks. Each accepted step clears the pre-erosion stock. If no verified step is possible the run stops and withholds output.
- Marching Cubes extracts the 0.5 fill isosurface. Fine edges may round off and STL volume can differ from the fractional volume ledger. The model assumes equipotential metal, including disconnected fragments, and omits thermal effects, flow, bubbles, debris, deflection, acceleration and transient chemistry. Calibrate against measured current, removal and geometry before interpreting predictions.

### Scope and runtime limits

The Docker image uses OpenMP to parallelize each electrical field solve. Open **Settings** in the top bar to change grid sizes, segment and field budgets, timeout, thread count and an optional worker RAM cutoff. Changes persist on the host and take effect for new jobs without restarting Docker. **Assembly → Field solver threads** sets a lower per-job ceiling if needed. **Status** beside **3D preview** shows progress, CPU, RAM, solver statistics and a [downloadable activity log](docs/performance.md#reading-the-activity-log) with a detailed entry for each segment. [Tune the host and benchmark your VM](docs/performance.md).

One job runs at a time. These are the default budgets.

| Resource | Limit |
| --- | --- |
| Full assembly or moving window, including padding | 2,000,000 cells per solve grid |
| Whole stock at export in window mode | 64,000,000 cells including padding |
| Triangles | 1 million per input model, 2 million for the final mesh |
| Input | 32 MiB per request, 500,000 source characters, 10,000 blocks after arc interpolation |
| Simulation | 5,000 segments and 3,000 field solves per pass including retries |
| Job duration | 1,800 seconds by default |

For a two-hour time budget, enter `7200` in **Settings → Job time limit [s]** and click **Save limits**. Docker controls the overall container memory separately. A large STL can exceed the upload limit. Re-importing an STL loses fractional occupancy. ElectroCAM postprocesses an existing path and exports a mesh. It does not generate a path from a target solid or export STEP.

### Development and tests

Use Python 3.12 with the native libraries in the Dockerfile.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
# Optional on Linux. Without this library the app uses SciPy.
gcc -O3 -fPIC -shared -fopenmp electrocam/pcg.c -lm -o electrocam/_pcg.so
python -m unittest discover -s tests -v
node --test tests/*.test.mjs  # Klipper and calibration tests with Node 20+
python -m uvicorn electrocam.server:app --host 127.0.0.1 --port 8080
```

The tests cover the parallel-plate analytical solution, Faraday charge balance, passivation, wetting, masks, CAD imports, arc direction, modal conversion, infeasible paths, feed-controlled plunging and output round trips. The window tests check a returning tool, a mask entering the window, a 25-million-voxel part and agreement with a full solve for a contained jet. GitHub Actions builds the Compose image, runs the numerical tests inside it, submits a job over HTTP and checks the controls and STL download in Chrome.

For background see [COMSOL's current distribution equations](https://doc.comsol.com/6.4/doc/com.comsol.help.edecm/edecm_ug_modeling.05.06.html) and [electrochemical machining of a microbore](https://doc.comsol.com/6.4/doc/com.comsol.help.models.edecm.ecm_microbore/ecm_microbore.html). The controller, wetting approximations and defaults here are specific to ElectroCAM.

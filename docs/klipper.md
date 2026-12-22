# Milling CAM → ElectroCAM → Klipper

[Install ElectroCAM](setup.md) · [Process settings](process.md) · [Calibration profiles](host.md#record-a-calibration)

ElectroCAM sits between the milling postprocessor and the motion controller. The CAM program defines a three-axis tool-center path or nominal XY wall in work coordinates. ElectroCAM simulates the resulting center path, adjusts feed and emits Klipper commands from the accepted simulation segments. The browser downloads a file. It never sends commands to the machine.

**Check the geometry first.** ElectroCAM does not convert a milling cutter envelope into a cathode shape or automatically move the path away from the workpiece by the target gap. Choose the appropriate path reference below and verify every Z depth. An ordinary milling path can place the electrode inside solid stock before dissolution has cleared it. Use measured parameters and inspect the simulated gap. Machine acceleration, electrical switching latency, fluid flow and override settings can all change actual exposure.

## 1. Post from Fusion

Start with Autodesk's [generic Grbl milling post](https://cam.autodesk.com/posts/post.php?name=grbl). No custom Fusion installation is required.

| Fusion choice | Suggested setting | Reason |
| --- | --- | --- |
| Setup | Three axes, one work offset, one tool per file | The simulator has one translating cathode and one fixed work frame. |
| Origin | Same datum as the exported stock and mask | An XYZ command locates the cathode's local origin relative to this datum. |
| Units | Millimeters | G20 input also works. The importer converts inch coordinates and feed to mm. |
| Safe Retracts | **Clearance Height** | Avoids machine-coordinate and home-return moves. Review the actual clearance heights in each operation. |
| Compensation for a nominal wall | 2D Contour → Passes → Compensation Type → **Off** | Posts the selected edge. Let ElectroCAM offset it once. |
| Compensation for a tool-center path | **In computer** | Keep **Tool center** in ElectroCAM. Disable controller cutter and tool-length compensation in both workflows. |
| Rapids | Preserve G0 for non-cutting links | G0 is always unpowered. A high-feed G1 link can be interpreted as cutting. |
| Tool changes and cycles | Split by tool. Expand cycles into XYZ motion. | No tool table, canned drilling cycle or subprogram interpreter is available. |

For other CAM software use the same settings with a conventional three-axis, feed-per-minute post. File extensions do not select the dialect. Test a new post on a short program including an approach, cutting move, retract and reposition before processing a long job.

## 2. Import and review in ElectroCAM

1. Open **Assembly**. Load the workpiece, active cathode, and optional mask and sleeve. Enter the **Tool start** in work coordinates before the first line of the program. This is a physical precondition. If the initial block only moves XY, the first move stays at that starting Z.
2. In **G-code** select **Milling CAM · Fusion / Grbl** and open or paste the posted program. To try the workflow without Fusion, use **Milling sample** with the example assembly or download the [illustrative .nc file](../electrocam/static/milling-example.nc).
3. Select **Path reference** after opening the file. Opening a file resets this to **Tool center**. Pasting text retains the current selection. Open **Power, retracts and dwell**. Set a work-Z ceiling when the approach includes air cuts. Review the source dwell units. Leave replacement retract Z empty when the input already uses work-coordinate clearance moves.
4. Click **Update preview**. Review the source units, tool, work frame, powered and unpowered block counts, removed words and any replacement retract lines. The counts include linearized arcs and height splits. A rejected line is selected in the editor. Correct the post or source and preview again.
5. Check the material and electrolyte settings and run the job. In the viewer, colored lines show powered feeds, white dashes show rapids, and gray dots show unpowered feeds. Scrub to inspect the source line, ON/OFF state, feed and local clearance. The CSV includes an `ecm_powered` flag and reports coordinates in the original work frame.

### Offset a nominal wall

For [Fusion 2D Contour](https://help.autodesk.com/cloudhelp/ENU/Fusion-CAM/files/GUID89C78618-20FD-4A82-BFB4-BC66AFE417DD.htm), select the finished wall and set **Compensation Type → Off**. Disable horizontal and vertical leads, extensions, overlap, ramps, lateral finishing passes and stock to leave. Check the posted XY against a known edge dimension. Avoid G41/G42 and double compensation. Other CAM systems work if the file describes the same geometry.

| Path reference | Where the tool center goes |
| --- | --- |
| Tool center | Leaves XY unchanged. Use for pre-offset, pocket clearing and general 3D paths. |
| Inside | Into the enclosed area, for example to finish a pocket wall. |
| Outside | Away from the enclosed area, for example to retain a boss. |
| Wall left · tool right | The finished wall is on the left as the tool travels, viewed from +Z. On a +X move the center shifts toward −Y. |
| Wall right · tool left | The finished wall is on the right. On a +X move the center shifts toward +Y. |

**Check the sign before running.** For a posted +X line from X0 Y0 to X10 Y0, a 2 mm diameter and 0.10 mm radial overcut, a left wall stays at Y0 and the center travels from X0 Y−1.10 to X10 Y−1.10. Reversing travel reverses the offset. The report lists the first wall point and tool center at entry separately. In the preview the tool model starts at Assembly XYZ. The pink dashes mark the posted wall and the colored path shows where the center will travel. The approach, plunge, dwell and retract follow the compensated center. Variable overcut probes back toward the same wall.

**Older projects and profiles.** A Legacy entry preserves the prior tool-side choice and saved results. Old left meant tool left (wall right). To put the wall on the left, choose **Wall left · tool right** and run again. Check the XY preview before exporting.

**Calibrate the side overcut.** Use a centered, round active tip of diameter D. Measure a straight, single-pass slot of width W away from its ends, at the wall depth of interest. Match the tool, insulation, work material, electrolyte, flow, voltage, gap, depth and feed schedule. Assuming symmetric removal, the radial overcut is (W − D) / 2. Enter that value or the full slot width in mm. The center offset is D / 2 + overcut, equal to W / 2 for a slot. The target gap in Assembly is a separate feed-control setting.

Try **G-code → Edge sample → Update preview** on the default assembly. Select **XY** in the viewer. The pink dashed rectangle is the [posted 8 × 5 mm wall](../electrocam/static/edge-example.nc). With the Ø2 mm tip and an illustrative 2.20 mm slot the radial overcut is 0.10 mm. The center travels 1.10 mm inside the wall, tracing a 5.80 × 2.80 mm rectangle. These are path dimensions. A round tool leaves internal corner radii and this pass only traces the perimeter. Check the simulated surface, then measure a coupon to verify the result.

**Limits and checks**

- Use one side and one calibration per file. Each continuous run of powered XY motion must be a simple, constant-Z contour. Use separate vertical plunges and retracts and a distinct rapid between profiles. Step-down passes are supported. Inside and outside require closed loops and work in either direction. A dwell breaks an XY run. Avoid mid-contour stops and powered links.
- The importer linearizes arcs, intersects inside offset lines and rounds outside turns with short segments. It rejects self-crossings, collapsing edges, conflicting entry positions and unsupported powered ramps. An isolated powered plunge has no defined wall. The checks apply to each contour separately. Verify neighboring features, open ends and fixtures yourself.
- Entry and retract XY follow the shifted contour, keeping vertical moves vertical. If the start is already over the first nominal point, ElectroCAM can add a rapid at the starting Z. Start at a verified clearance height and inspect the approach. The preview, travel limits, gap checks, simulation and exports use the shifted path.
- The default offset is constant. Enable the options below to vary it or adjust floor depth. Recalibrate when conditions change. The entered diameter is independent of the imported CAD. Match the tip and local origin to the loaded electrode.
- API callers use `dialect: "mill"`, `edge_side` (`off`, `inside`, `outside`, `wall_left`, `wall_right`), `tip_diameter` and exactly one of `side_overcut` or `slot_width` for a fixed offset. Preview returns nominal `edges`, the shifted `path` and `program.compensation`. Legacy API keys `left` and `right` continue to name the **tool** side.

### Variable overcut and automatic Z

These are independent options under **G-code → Milling CAM**. Use the local origin at the center of a flat active tip with its lowest face at local Z zero. Positive Z must point away from the work. Use a level XY pass, a separate vertical approach at the start of each pass, and a vertical retract before travel. Verify work zero and the trial tip height against the stock model.

| Control | Meaning |
| --- | --- |
| Variable overcut from simulation | Choose an edge side and enter the active diameter. Use the measured overcut or slot width for the initial estimate. A blank radial overcut starts at the tool radius alone. |
| Wall measurement depth | Vertical removal below the original surface where the wall is evaluated, in mm. Leave blank for half the local cut depth, or for the edge of the full opening in Through cut mode. Enter a fixed depth to compare all samples at the same removal depth. |
| Automatic Z | Enable for either a nominal wall or a tool-center path. Leave off if your file already specifies electrode heights. |
| Cut goal → Blind cut | Target the posted floor. A breakthrough underneath an originally supported center stops the run. Older projects use this mode. |
| Cut goal → Through cut | Accept breakthrough. Use posted Z as the reference for the starting lift. The first pass measures remaining metal and the second checks the revised cut. |
| Initial Z lift [mm] | First-pass tip height above the posted Z. Blank uses the target gap. An explicit lift must be at least the minimum gap. The target gap still controls feed. |
| Max change from initial offset | Maximum additional XY displacement and maximum change in Z lift, each in mm. Default 0.25. This excludes the initial tool radius, calibrated overcut and initial Z lift. |

**Deep cuts and edge entries.** A posted Z−1.00 floor and a 0.25 mm target gap put the initial tip at Z−0.75. Too much exposure can dissolve the entire stock below the centerline. With **Initial Z lift** set to 1.00 mm, the same floor starts the trial at Z0.00. For a 0.25 mm correction limit the revised tip can then range from Z−0.25 to Z+0.25 if those moves pass the clearance and approach checks. This changes the trial height, not the requested floor. A successful trial still needs a check of the revised floor error, shallow wall samples and clipped corrections.

**Side cutting with the center outside the stock**

For a +X pass with a wall at Y−4, **Wall left · tool right**, a 2 mm diameter tip and zero calibrated overcut, the center runs at Y−5. This is a valid location for feedback. Actual clearance still depends on Z and the evolving shape of the workpiece.

- At an original stock boundary, interpolation uses only the material side. Beyond it, ElectroCAM looks toward the programmed wall for the first original stock. With tool-center input it searches in 16 radial directions around the tool. These probes read the simulated erosion, including the effects of masks, insulation and wetting.
- For a blind cut, a side measurement needs both measurable recession and surviving metal. An unsupported measurement keeps the initial lift. A missing wall measurement keeps the calibrated XY offset. Check the counts in the report before relying on the result. An entirely unmeasured pass has no floor error estimate.
- Off-stock motion still needs a connected electrolyte for powered steps. A rapid, a powered cut or a revised offset can still fail the minimum clearance check.

**Intentional breakthrough**

1. Enable **Automatic Z → Cut goal → Through cut**. Use a level pass with a vertical approach. For example, Z−1 and a 0.25 mm lift put the trial tip at Z−0.75. You can set the reference within the sheet because removal can extend below the tip. The goal applies to every powered XY pass in the program.
2. If using **Variable overcut from simulation**, leave **Wall measurement depth** blank to target the transition from a fully open column to surviving metal. Enter a depth to measure the wall at that depth instead. Calibrate and inspect taper at the face that matters.
3. Run both passes. At each station, the solver sums surviving voxel fractions times pitch. It also checks every original column intersected by the centerline between stations, including both sides of grid boundaries. A bridge counts against both adjacent stations. Off-stock side measurements are sampled at stations only. Shorten the target segment length where the side wall changes rapidly.
4. The solver smooths the remaining thickness along the path and reduces the starting lift at incomplete stations. The correction limit and minimum lift both apply. Already open stations keep their lift. The revised simulation recomputes feeds and checks the gap independently.
5. Review **Revised** in the report. The count shows open stations among those checked. The maximum remaining metal is reported in mm. A warning means the cut still contains metal or some stations could not be checked. Inspect the final mesh and adjust the trial Z or lift before rerunning. A fully open centerline alone cannot verify wall dimensions, separation of a slug, or its electrical contact and motion after release.

**Worked example.** Restore the default assembly and process. Click **Try variable XY + Z sample**, then **Update preview**. The [sample file](../electrocam/static/field-example.nc) follows a straight wall with two feed rates. Its Z−0.15 means a floor 0.15 mm below the stock top. With a target gap of 0.80 mm, the first simulated tip height is Z+0.65 mm. The 2.00 mm tip and 2.20 mm slot give a starting XY offset of 1.10 mm.

Click **Run simulation**. The default bath test at 0.25 mm pitch and 1 mm target length gave a maximum sampled floor error of about 0.203 mm initially and 0.112 mm on the revised cut. The requested side overcut varied from about 0.105 to 0.350 mm, with some corrections reaching the limit. This coarse example demonstrates the workflow. It does not establish dimensional accuracy. Repeat at finer pitch and compare against a measured coupon.

**What the solver does**

1. Split each powered level pass into stations using the effective target segment length (one voxel pitch when blank). Simulate the initial offset path using the same voltage, masks, feed planner, field solve, passivation and fractional Faraday removal as a normal job. The trial includes the preceding passes and vertical approaches.
2. At the end of each pass, estimate the top of the remaining stock from the highest occupied voxel in each column. Treat the fraction left in that cell as a vertical height and interpolate between adjacent columns. The difference from the original stock height is the cumulative removal depth. In moving-window mode this reads the saved edits in the work frame, including points the tool has left behind.
3. For XY, sample the depth from the active radius outward toward the nominal wall, at intervals up to half a pitch. Interpolate the first crossing below the chosen depth. The predicted side overcut is the crossing distance from the center minus the tip radius, bounded below by zero. A wider cut moves the center farther from the wall. At a corner the probe follows the angle bisector.
4. For blind Z, start with the specified initial lift or the target gap when blank. Add the requested floor Z minus the predicted floor Z. A floor that is too deep raises the tip. A shallow cut lowers it. Smooth neighboring corrections along the pass, wrap closed contours and limit the change per station. The lift stays at or above the minimum gap. The actual swept gap still needs an independent check.
5. Discard trial erosion and restart with untouched stock. Recompute bounds, clearance, feeds, field and removal on the revised path. Only this second simulation supplies playback, Klipper, generic NC, CSV and STL. The initial pass adds compute time but no machine time. Both solves share the job timeout.

**How to read the result**

- In XY and XZ views compare the amber dashed starting path, pink dashed nominal edge and colored revised motion. The import report gives the side overcut and Z lift ranges. The maximum absolute floor error compares supported floor samples at the end of each pass, before any later passes. A later cut can affect the same material again.
- A limit warning means some adjustments were bounded. A shallow sample means the initial center cut did not reach the specified wall measurement depth. Missing wall samples retain their initial offset. Check the depth and stock coverage before increasing the limit. Where consecutive passes share a vertical link, its XY stays at the calibrated location.
- The segment CSV adds `delta_x_mm` and `delta_y_mm` relative to the initial offset centerline, and `z_lift_mm` relative to the posted path. The XYZ columns are the actual revised work coordinates. Klipper translation is applied only at export.
- There is one update. Local removal changes with the revised feed, neighboring passes, gap and tool position. A larger residual is possible. Floor estimates assume a top-accessible surface. Avoid undercuts and automatic taper compensation. Inspect the mesh and compare at finer resolution. No real-time machine feedback is used.
- Reversed vertical moves, collapsed edges, a raised powered path above the work-Z ceiling, unsupported plunges, unintended breakthrough under a blind center, no measurable removal on an in-stock pass or a failed clearance check can stop the job. Check the source heights and use smaller depth steps if the initial path cannot be simulated. Verify the initial rapid and all revised limits.
- For HTTP jobs use `variable_overcut` and `auto_z` (booleans), `wall_depth` (mm or null) and `correction_limit` (mm). Optional `initial_z_lift` (mm) requires `auto_z`. Omit it to use the target gap. A run emits `planning` progress first, then the revised `preview` with `program.feedback` and `pilot_path`, followed by `step` records with `adjustment`. Set `through_cut: true` with `auto_z: true` for intentional breakthrough. The final `done.floor_error` is in mm for a measurable blind cut and null otherwise. The pilot and revised statistics are in `program.feedback` and `done.feedback`. Check `outside`, `unmeasured` and, for through cuts, `open`, `checked` and `residual_mm`. Counts accumulate across passes. The maximum residual is omitted if nothing could be checked.

### How spindle intent becomes simulated power

| Posted command | Milling import behavior |
| --- | --- |
| M3 or M4 | Arms eligible feed moves. Direction is discarded. Neither word is sent to Klipper. |
| M5 or S0 | M5 disarms. S0 inhibits until a positive S is specified. RPM never sets voltage or PWM. |
| G0 | Always unpowered even if the spindle is armed. The next eligible feed can resume power. |
| G1, G2, G3 | Powered when armed and within the optional work-Z ceiling. Both upward and downward feeds can qualify. |
| G4 P | Defaults to seconds for Grbl. Select milliseconds for posts using that convention. Power is off during dwells unless explicitly enabled, and the same spindle and height rules apply. |

When any M3, M4 or M5 is present, the initial state is disarmed. With no such words, feeds implicitly qualify for power. A file with only a trailing M5 has no armed moves. Check the import summary. Coolant commands never control ECM power or the pump.

**Example.** A feed descends from Z5 to Z0.6 with a ceiling of Z1.0. The importer inserts a point at Z1.0, interpolating X and Y on a ramp. Only the last 0.4 mm of descent qualifies for power. A G1 retract through the same region also qualifies until Z1.0. Use G0 or explicit M5 for a completely unpowered retract. A Z ceiling cannot identify an in-plane linking move. Review those links in CAM.

### Retracts and coordinate frames

A milling controller's G28 can return to a stored machine position. Klipper's G28 homes axes. ElectroCAM never passes G28 through. Reposting with **Clearance Height** is preferred. If that is impractical, **Replacement retract Z** explicitly substitutes a simulated, unpowered, Z-only rapid in work millimeters for either of these patterns.

- `G28 G91 Z0` with no other axes or motion codes, in incremental mode.
- `G53 G0 Z...` with explicit G0 in absolute mode and no other axes.

The substitute preserves XY and moves to the higher of current Z and the entered clearance, assuming positive Z points away from stock. It discards the original machine destination. With G91 in the input, incremental mode continues until G90. Each substitution appears by line number. Mixed-axis returns, absolute G28, nonzero G28 intermediate moves and other G53 blocks stop the import. Choosing a replacement height is a change to the source trajectory and requires verification.

### Accepted milling vocabulary

- G20/G21, G90/G91, G94, modal F and XYZ, G0/G1, G2/G3 in G17 (XY), G18 (ZX) and G19 (YZ). Arc centers are incremental I/J/K in the selected plane, or signed R. Full circles need center words. Helices are linearized. G91.1 is accepted.
- One G54–G59 selection. ElectroCAM records its number and assumes the incoming coordinates already share the stock frame. It has no access to the mill's offset table.
- One T number and initial M6, optional O program number, N sequence numbers, comments, percent delimiters, S, M3/M4/M5, M7/M8/M9, G40/G49/G80 cancellations, and M2/M30. Program metadata and machine-specific words are consumed during import.
- Unsupported or ambiguous blocks stop the job. Examples include active G41/G42/G43 offsets, G92 shifts, multiple setups, a second tool, M0/M1 stops, rotary axes, canned cycles, variables and tool changes during cutting.

**Strict ECM program** retains the original parser for hand-authored ECM files. Its explicit M3/M4/M5 commands must be separate from motion, powered rapid travel is an error, and G4 P uses seconds. The HTTP API defaults to this mode for compatibility. To use the milling parser via the API set `dialect` to `mill` in settings. Optional keys are `power_z`, `retract_z` (mm or null), `dwell_ms` and `power_dwell` (booleans). The Klipper postprocessor runs in the browser after a successful simulation.

## 3. Map to Klipper and export

Open **G-code → Klipper setup and preview** after previewing the path or **Export → Klipper · .gcode** after simulation. You can change export settings without running the solver again.

The mapping is translation only. Each output XYZ is the simulated work XYZ plus the entered Klipper G-code coordinates of work zero. For example, if work zero is (100, 80, 30) and the starting position in the work frame is (−3.5, −1.5, 1.2), the required Klipper start is (96.5, 78.5, 31.2) mm. If the active Klipper coordinate frame already uses the CAM origin, leave the translation at zero. Do not apply the same offset twice.

Check **XYZ travel limits** to compare the translated start and all linearized endpoints with your configured G-code coordinate range. A violation blocks Klipper download. This check cannot see fixtures, bed mesh transformations, tool geometry outside the tip, machine soft limits or macros. The file never changes work offsets, sets G92, homes, probes or automatically positions the tool at the required start.

| Output mode | Commands | Filename |
| --- | --- | --- |
| Motion only (default) | G90, explicit G1 XYZ F, G4 P in milliseconds, M400 and semicolon comments | `ElectroCAM-motion-only.gcode` |
| Klipper macros | Adds your configured on/off macro names, initially ECM_ON and ECM_OFF | `ElectroCAM-powered.gcode` |
| Digital output | Adds `SET_PIN PIN=<name> VALUE=1` for on and `VALUE=0` for off | `ElectroCAM-powered.gcode` |
| Two fan headers · ECM + pump | Uses separate digital outputs for power and pump, with prime and flush delays | `ElectroCAM-powered.gcode` |

Klipper treats G0 and G1 as equivalent. ElectroCAM emits G1 with an explicit feed on **every** segment, including the **Process → Rapid** rate for rapid travel. This avoids carrying the machining feed into travel or vice versa. Klipper's arc extension is unnecessary. The post emits no extrusion, heater or spindle commands. Source P durations are converted to Klipper milliseconds.

All powered modes issue an initial off command, wait for queued movement with M400 before switching, keep power steady between adjacent powered segments, and switch off after the final move. They reassert G90 after each transition. Use macros that only switch power and return promptly without moving the tool or changing the coordinate frame. For digital control, enter the name of an existing Klipper `[output_pin ...]` section, not a microcontroller pin number. Verify logical polarity, reset and shutdown behavior independently. The application never edits `printer.cfg`.

**Motion-only files cannot turn off an already energized supply.** Physically isolate power for initial motion checks. Before any powered run, verify the initial position, active offsets, travel envelope, speed override at 100%, switching sequence and cancellation behavior. A cancel, crash or disconnect can prevent the last off command from executing. Use independent hardware interlocks and a fail-off design. Klipper acceleration and queue timing can make actual removal differ from the simulated constant-speed segments.

### Two switched fan headers

Use two independent, controllable headers. Configure their MCU pins as digital Klipper outputs. Replace both placeholders using the board documentation. Remove any conflicting fan assignments. The names in the export dialog must match the section names. This template assumes logical 0 is physically off. Confirm polarity with the loads isolated, including during startup, reset and shutdown.

```ini
[output_pin ecm_enable]
pin: <ECM_HEADER_MCU_PIN>
pwm: False
value: 0
shutdown_value: 0

[output_pin ecm_pump]
pin: <PUMP_HEADER_MCU_PIN>
pwm: False
value: 0
shutdown_value: 0
```

Select **Two fan headers · ECM + pump** and inspect the generated file. It uses Klipper [SET_PIN](https://www.klipper3d.org/G-Codes.html#output_pin) with binary values. No fan speed, PWM duty, M8/M9 or RPM mapping is involved.

1. Wait for queued motion with M400. Request ECM off, start the pump and dwell for the prime time before the first move.
2. Leave the pump on across all passes and travel. Request ECM on only for simulated powered blocks. Wait for motion to finish and request ECM off before unpowered blocks, including rapids.
3. Wait for final motion, request ECM off, dwell for the flush time and switch off the pump. Prime and flush are entered in seconds and posted as G4 P milliseconds. Both default to 2 seconds as examples. They add time outside the simulation.

**Hardware checks before use.** A fan header may switch the supply return and may present supply voltage. Verify the header topology, polarity and voltage against the external MOSFET module's control input. Check current limits, protection for the pump's inductive load and the switch's DC fault rating. A hotend module's nominal current rating alone cannot establish suitability for ECM. No board or switch module has been tested with this example.

A timed delay cannot prove electrolyte flow. Interlock ECM power independently on flow loss, overcurrent and emergency stop. Provide a fail-off path independent of Klipper. Configure and test pause, cancel and error handling to drop ECM power immediately and put the pump in its intended safe state. Resume only after verifying position and flow. A pause can otherwise leave power on over stationary stock. Test the switching sequence with the supply isolated and instrument the actual timing before relying on short moves. M400 waits for motion and provides no feedback on electrical state.

**Generic NC** remains a separate download. It is in work coordinates and may contain milling-style M codes. Use the Klipper download for Klipper.

## References

- [Autodesk Grbl post and available properties](https://cam.autodesk.com/posts/post.php?name=grbl)
- [Klipper supported G-code and dwell units](https://www.klipper3d.org/G-Codes.html#standard-g-code-commands)
- [Klipper macro names and parsing state](https://www.klipper3d.org/Command_Templates.html)
- [Klipper output pin configuration](https://www.klipper3d.org/Config_Reference.html#output_pin)

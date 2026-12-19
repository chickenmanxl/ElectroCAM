# Milling CAM → ElectroCAM → Klipper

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
| Left / Right | On the selected side looking along travel with +Z up. On a +X move left means +Y. Useful for open edges. |

**Calibrate the side overcut.** Use a centered, round active tip of diameter D. Measure a straight, single-pass slot of width W away from its ends, at the wall depth of interest. Match the tool, insulation, work material, electrolyte, flow, voltage, gap, depth and feed schedule. Assuming symmetric removal, the radial overcut is (W − D) / 2. Enter that value or the full slot width in mm. The center offset is D / 2 + overcut, equal to W / 2 for a slot. The target gap in Assembly is a separate feed-control setting.

Try **G-code → Edge sample → Update preview** on the default assembly. Select **XY** in the viewer. The pink dashed rectangle is the [posted 8 × 5 mm wall](../electrocam/static/edge-example.nc). With a 1.90 mm tip and an illustrative 2.20 mm slot the radial overcut is 0.15 mm. The center travels 1.10 mm inside the wall, tracing a 5.80 × 2.80 mm rectangle. These are path dimensions. A round tool leaves internal corner radii and this pass only traces the perimeter. Check the simulated surface, then measure a coupon to verify the result.

**Limits and checks**

- Use one side and one calibration per file. Each continuous run of powered XY motion must be a simple, constant-Z contour. Use separate vertical plunges and retracts and a distinct rapid between profiles. Step-down passes are supported. Inside and outside require closed loops and work in either direction. A dwell breaks an XY run. Avoid mid-contour stops and powered links.
- The importer linearizes arcs, intersects inside offset lines and rounds outside turns with short segments. It rejects self-crossings, collapsing edges, conflicting entry positions and unsupported powered ramps. An isolated powered plunge has no defined wall. The checks apply to each contour separately. Verify neighboring features, open ends and fixtures yourself.
- Entry and retract XY follow the shifted contour, keeping vertical moves vertical. If the start is already over the first nominal point, ElectroCAM can add a rapid at the starting Z. Start at a verified clearance height and inspect the approach. The preview, travel limits, gap checks, simulation and exports use the shifted path.
- The correction is constant along the cut. It cannot predict local overcut from the field solution, guarantee the final dimension, compensate taper or adjust floor depth. Recalibrate when conditions change. The entered diameter is independent of the imported CAD. Match the tip and local origin to the loaded electrode.
- API callers use `dialect: "mill"`, `edge_side` (`off`, `inside`, `outside`, `left`, `right`), `tip_diameter` and exactly one of `side_overcut` or `slot_width` for an offset. Preview returns nominal `edges`, the shifted `path` and `program.compensation`.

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

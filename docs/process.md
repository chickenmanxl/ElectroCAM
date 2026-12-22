# Choosing the simulation settings

[Install ElectroCAM](setup.md) · [Project guide](../README.md) · [Milling CAM and Klipper](klipper.md)

ElectroCAM predicts how much metal an existing three-axis path could remove. Its main decisions are which cells contain liquid, how much current crosses each exposed metal face, and how fast the tool can travel given the predicted clearance. The settings below determine those decisions.

## A first high-resolution run

1. Load the example. Its workpiece top is at Z = 0 mm, and the tool's local origin is the center of the tip. Keep the example start at (−3.5, −1.5, 1.2) mm.
2. Select **Moving tool window** in **Assembly**. Set pitch to 0.1 mm and margin to 1.5 mm. Keep the target at 0.8 mm and minimum at 0.35 mm. These are example inputs for a numerical test.
3. Under **Process** choose **Local jet + film**. Try a jet radius of 1 mm and a film depth of 0.5 mm. Choose a material and conductivity preset. Review the interface and efficiency fields separately.
4. To check the setup quickly, replace the program with the short simulation below. It translates the tool by 0.2 mm at the original height. It uses implicit power in the simulation and contains no machine power commands.

```gcode
G21 G90 G94
G1 X-3.3 F10
```

5. Click **Update preview**. Check the cell counts in Assembly. The cube button switches between the local voxel surface and the original CAD assembly with a dashed window box. Verify the tool tip, stock top and masks. An empty region is possible during rapid positioning.
6. Run and inspect **Export → Segment data**. Compare current, cumulative removal and gap for the same path at a larger margin. The example stock also fits full mode at this pitch, so you can compare directly. Use the same settings across runs except for the parameter under study.

## Full assembly or moving window?

| Choice | Geometry available to the field solve | Best use |
| --- | --- | --- |
| Full assembly | Entire stock, mask and swept tool envelope on a common grid | Small parts, broad tools, submerged work and reference runs |
| Moving tool window | Local stock and mask around the complete cathode and sleeve, with a specified margin on each side | Long paths over large stock, especially localized wetting |

Use **Status** to check the actual grid and host budgets after a preview. See [performance tuning](performance.md) for how these relate to RAM, threads and runtime.

**Pitch** is the edge length of a cubic voxel. At 0.1 mm there are ten cells per millimeter. Halving pitch multiplies the cell count of a fixed physical volume by about eight. It usually increases the internal motion samples too. A thin mask can vanish between samples. Inspect the voxel preview and repeat with finer pitch to check.

**Window margin** is a physical distance in mm. It must be at least the target gap. The software rounds each side of the tool and sleeve bounding box outward to grid planes and adds the specified margin rounded up to whole cells, plus two guard cells per side. The workpiece and path length do not set the size of this local solve. A wide sleeve or long tool still consumes cells.

For example, at 0.1 mm the sample cathode spans 20 × 20 × 40 aligned cells. A 1.5 mm margin adds 17 cells per side including guards. The window is 54 × 54 × 74 = 215,784 cells. A 50 × 50 × 10 mm block at the same pitch has 25 million stock cells. Adding three cells per side for final surface extraction makes the export grid 506 × 506 × 106. The export is a one-time reconstruction of the stock alone.

**Revisiting a cut.** At a window shift the program saves changed fill fractions in 24 × 24 × 24 cell blocks indexed by work coordinates. It keeps the overlapping stock and mask, rasterizes newly exposed slices and restores any saved edits in those slices. A failed trial feed is discarded before the next window shift. At the end, all stored edits are applied to the whole stock and Marching Cubes extracts the final STL. The browser may simplify the display of surfaces with 240,000 or more triangles. The downloaded mesh uses the full grid.

**Window accuracy.** The cut faces of the electrical domain are insulating. Remote anode current, stray removal and liquid paths outside this region are omitted. For a jet, include the wet footprint, which can extend to the jet radius plus film spread, and enough depth to connect the electrodes. For a bath, current can spread well beyond the tool. A local solution may be a poor approximation even when its linear solver residual is tiny.

To assess truncation error, hold pitch fixed and increase the margin until the current, removed volume and predicted minimum gap change by less than the tolerance you need. Check representative straight cuts, corners and edges. Then reduce pitch while keeping the physical margin fixed. Compare to a full solve on a smaller representative part. If the results keep changing, the domain or grid is still influencing the answer.

## Target segment length

Choose **Assembly → Target segment length [mm]**. New web jobs start at 1 mm. A 6 mm straight pass at constant feed can produce six G-code moves even at 0.1 mm voxel pitch. The solver still checks at least 60 internal motion samples along that pass. Leaving the box empty restores one output segment per internal sample.

- Each straight block is divided into equal spans close to the target. Source endpoints, dwell and power boundaries, arc chords and compensation stations remain distinct. Any feed change ends the current segment. Current is time-weighted, while peak density, worst residual and minimum swept gap retain their extremes.
- **Settings → Segments per pass** is the upper bound. When the requested spacing would exceed the budget, ElectroCAM increases the nominal spacing just enough to fit the straight blocks where possible. Check the effective target in the preview and log. If the source blocks or required feed changes alone exceed the budget, the run stops and withholds export.
- Target length also controls station spacing for variable XY and automatic Z. Use shorter spacing to resolve changes in wall or floor correction. Compare successive resolutions before relying on an offset. The number of electrical solves has its own budget.
- API clients can send `segment_length` in mm. Omitting it or sending null retains pitch-based output. Older web projects retain their original stepped sample tool and pitch-based output. **Load example** starts with the new Ø2 × 4 mm cylinder.

## Jet and film dimensions

The jet is a vertical cylinder around the **tool datum**, independent of the cathode and sleeve shape. The jet and outer film footprint follow the grid-snapped tool XY throughout the cut. The film distance search includes nearby stock outside the footprint, so side walls still count toward film depth. For the Ø2 mm cylinder, a jet radius of 1.5 mm reaches 0.5 mm past the tool surface. With 0.75 mm film spread, the outer wetted radius is 2.25 mm from the axis. Film depth controls how far from the metal surface this additional liquid extends. Solid cells, masks and sleeves still exclude liquid.

The optional `film_spread` setting is in mm. Zero confines liquid to the jet footprint. Blank or null adds one jet radius, preserving the previous automatic spread. This is a geometric wetting estimate. The model does not solve fluid flow. In window mode the grid can clip the specified footprint, so compare runs at larger margins.

## What the process controls change

| Control | Meaning in this model |
| --- | --- |
| Bath | All unobstructed space is potentially conductive. Only liquid regions connected to both electrodes carry current. |
| Jet radius from axis [mm] | Distance from the local tool origin to the edge of the vertical liquid cylinder. |
| Film spread beyond jet [mm] | Additional radial distance outside the cylinder. Blank adds one jet radius. |
| Film depth [mm] | Maximum cell-center distance from stock for the wetted surface layer. Film-only mode has no central jet. |
| Conductivity [S/m] | Constant bulk conductivity κ throughout the liquid. Use the measured value at operating temperature when possible. |
| Voltage [V] | Potential difference across both modeled interfaces and the liquid. G-code S words do not change this value. |
| Anode and cathode [µΩ·m²] | Linear area-specific polarization resistances. Increasing either reduces current under otherwise identical conditions. |
| Passive film [µΩ·m²] | Extra series resistance at the workpiece. Independent of liquid film depth. |
| Threshold [A/cm²] | Below this local current density the face conducts but contributes no metal removal. One A/cm² equals 10,000 A/m². |
| Efficiency | Fraction of the above-threshold current assigned to metal dissolution, greater than zero and at most one. |
| Molar mass [g/mol], density [g/cm³], valence | Metal volume removed per unit charge. Valence is an assumed electron count per dissolved atom. |
| Target and minimum gap [mm] | Target drives feed feedback. A swept lower bound below the minimum blocks export. Pitch must be no larger than the minimum, and the minimum must be below the target. |
| Feed cap [mm/min] | Upper limit for G1 output. The controller also respects the programmed feed. |
| Rapid [mm/min] | Time estimate for G0. Generic NC retains G0. Klipper output uses this rate as an explicit G1 feed. |

## Material and electrolyte references

One homogeneous workpiece and one uniform liquid are supported per job. Selecting a preset copies the listed values into the editable fields. Changing a copied value switches the dropdown to **Custom**. The other fields retain their values. Review efficiency, reaction threshold and interface resistances whenever you change material or liquid.

| Workpiece | Molar mass [g/mol] | Density [g/cm³] | Assumed valence |
| --- | ---: | ---: | ---: |
| [Iron](https://periodic-table.rsc.org/element/26/iron) | 55.845 | 7.87 | 2 or 3 |
| [Aluminum](https://periodic-table.rsc.org/element/13/aluminium) | 26.982 | 2.70 | 3 |
| [Copper](https://periodic-table.rsc.org/element/29/copper) | 63.546 | 8.96 | 2 |
| [Nickel](https://periodic-table.rsc.org/element/28/nickel) | 58.693 | 8.90 | 2 |
| [Titanium](https://periodic-table.rsc.org/element/22/titanium) | 47.867 | 4.506 | 4 |

The linked Royal Society of Chemistry pages provide elemental mass and density. The valences are illustrative reaction assumptions. For alloys, use measured effective properties and validate the specific removal volume. Selecting iron for a steel part does not model its alloying elements or passive layer.

| Aqueous solution at 20 °C | 5 wt% [S/m] | 10 wt% [S/m] | 15 wt% [S/m] |
| --- | ---: | ---: | ---: |
| Sodium chloride, NaCl | 7.01 | 12.6 | 17.1 |
| Sodium nitrate, NaNO₃ | 4.62 | 8.26 | 11.1 |

Values come from the [Electrical Conductivity of Aqueous Solutions table](https://www.accessdata.fda.gov/CDRH510K/K222067.pdf#page=2422), converted from mS/cm by multiplying by 0.1. Concentrations are mass fractions of the solution. These reference points only populate conductivity. ElectroCAM does not model reaction products, composition changes, temperature evolution or a salt-specific polarization curve. Two solutions with identical numerical settings give identical predictions.

## From current to motion and removal

The finite-volume solver balances current at every connected liquid cell. It solves for electric potential, then calculates current through each exposed workpiece face. Each face contributes its area times current density to the cell current. The solver recomputes the field when the solid or tool configuration changes.

Using the units shown in the interface, the predicted removal per coulomb above threshold is

```math
K = \frac{1000 \eta M}{\rho z F} \quad [\mathrm{mm^3/C}]
```

Here η is current efficiency, M is molar mass, ρ is density, z is valence and F is approximately 96,485 C/mol. Multiplying K by the qualifying charge gives volume loss. If the threshold is zero, summing mean segment current times the change in elapsed seconds over the CSV should reproduce the reported loss after multiplication by K. A nonzero threshold excludes some current from removal.

The controller samples motion at up to one pitch per internal step, or half a pitch near depth and gap changes. It uses local recession and the approach direction to limit feed. A quick clearance estimate can be pessimistic on a level pass. When it falls below the minimum, ElectroCAM checks where the maximum-coordinate distance between voxel boxes could actually reach a minimum, including between the start, midpoint and endpoint.

On a powered approach with too little room for the next normal step, the controller halves the proposed step up to 12 times to find a clear interval. It also looks up to half a pitch ahead, including into the next consecutive powered feed block. If that sweep is blocked, it can retry the current step at half feed up to six times, restoring the starting stock and motion time before each retry. Only the accepted feed and its simulated duration contribute to the exported path and removal. The activity log shows the number of feed retries. No new dwell or power command is inserted for clearance.

The gap check uses the stock **before** each motion sample. Recession accumulates even before a complete voxel disappears. Partly occupied cells remain obstacles until empty. In window mode the outside of the box also limits the reported clearance, so an open-air rapid can show a finite lower bound.

**Read the outputs together.** The time column is cumulative. Current is a segment mean, while peak density is a local maximum. The gap column bounds one segment, and the minimum column tracks the lowest bound so far. The surface is the 50% fill contour. Rounding at the contour can produce a difference between STL volume and the fractional removal ledger.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| No connected electrolyte | Check whether the working surface fits in the window, liquid reaches the tool, and masks leave both electrodes exposed. Keep non-cutting travel unpowered. |
| Current flows but volume stays constant | Compare peak current density with the passivation threshold. |
| Swept gap during powered travel | Check the reported line and XYZ. A tool starting exactly at minimum clearance cannot advance directly into solid material until there is space. Start higher with a powered approach. Verify the wall side, masking, electrolyte coverage and dissolution threshold. A fixed mask cannot dissolve. |
| Swept gap with power off | Inspect the rapid or unpowered link and power ceiling. Change the path if needed. Slowing it down cannot create clearance. |
| Automatic Z detected breakthrough | The trial or revised cut removed all metal in a column needed to measure the floor. For intentional breakthrough select **Automatic Z → Cut goal → Through cut**. For a blind cut inspect the indicated XY, increase **Initial Z lift** or try shallower passes. Changing minimum gap alone cannot restore a lost floor. |
| Off-stock centers | Side cutting is allowed. Measurements use nearby stock where available. Check the wall side, wetting and active geometry if stations lack Z measurements. |
| Through cut incomplete | The revised path left metal. Inspect the maximum remaining thickness and the final mesh. Check the posted Z, initial lift and correction limit. See [through-cut setup](klipper.md#variable-overcut-and-automatic-z). |
| Gap unexpectedly small | Inspect the sleeve and fixed mask. Look for grid stair steps, verify the tool origin and repeat at finer pitch. |
| Solve grid over budget (default 2 million cells) | Switch to a moving window, inspect the local tool bounds and check units. Reducing margin can change the field. |
| Export grid over budget (default 64 million cells) | Increase pitch or model a smaller workpiece. Shrinking the solve window cannot shrink this grid. |
| Long job reaches timeout | Review solve counts on a short pass first. Increase the Compose timeout if appropriate. The segment and field-solve budgets still apply. |

Treat the result as a simulation. Compare with measured current and actual cut geometry before relying on any predicted feed. A grid-based bound cannot account for machine deflection, backlash, debris or a real electrical short.

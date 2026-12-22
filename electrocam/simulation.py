"""Segment planning, swept clearance and coupled time integration."""
import math
from itertools import product
from time import perf_counter

import numpy as np
from scipy.ndimage import binary_erosion
from scipy.spatial import cKDTree

from . import geometry as geo
from .compute import LIMITS, MAX_THREADS
from .gcode import parse
from .window import StockWindow, display_mesh, playback_mesh
from .physics import electrolyte, erode, solve

DEMO = """(ElectroCAM / serpentine pass)
G21 G90 G17 G94
M3
G1 Z0.65 F2
X2.5 F10
G3 X2.5 Y1.5 I0 J1.5
G1 X-3.5 F14
M5
G0 Z1.5
M30"""

PLAYBACK_BYTES = 24_000_000
PLAYBACK_INTERVALS = 48
SWEEP_AXES = np.array([(1,0,0), (0,1,0), (0,0,1), (1,1,0), (1,-1,0),
                       (1,0,1), (1,0,-1), (0,1,1), (0,1,-1)], float)


def shell(a):
    return np.argwhere(a & ~binary_erosion(a))


def fit_length(moves, start, target, budget):
    """Smallest spacing at least target that fits the nominal straight blocks."""
    if target is None:
        return None
    path = np.array([start, *(m.end for m in moves if m.mode != "cmd")])
    lengths = np.linalg.norm(np.diff(path, axis=0), axis=1)
    def count(spacing):
        return np.maximum(1, np.ceil(lengths/spacing-1e-10)).sum()
    if count(target) <= budget or len(lengths) > budget:
        return target
    lo, hi = target, float(lengths.max())
    for _ in range(48):
        mid = (lo+hi)/2
        if count(mid) > budget:
            lo = mid
        else:
            hi = mid
    return hi


class Assembly:
    def __init__(self, cfg, code, uploads):
        self.cfg = cfg
        self.report = {}
        self.moves = parse(code, cfg.start, cfg.pitch,
                           milling=cfg if cfg.dialect == "mill" else None, report=self.report)
        self.edges = []
        if cfg.edge_side != "off":
            from .contours import compensate
            self.moves, self.edges, self.report["compensation"] = compensate(self.moves, cfg)
        self.meshes = {}
        for role in ("stock", "tool", "mask", "sleeve"):
            try:
                if role in uploads:
                    self.meshes[role] = geo.read(*uploads[role], cfg.pitch)
                elif role in ("stock", "tool"):
                    self.meshes[role] = geo.demo(role, cfg.example_tool)
            except Exception as err:
                raise ValueError(f"Cannot import {role}. {err}") from err
        self.spacing = fit_length(self.moves, cfg.start, cfg.segment_length, LIMITS["segments"])
        self.plan = None
        if cfg.variable_overcut or cfg.auto_z:
            from .feedback import Plan
            self.plan = Plan(cfg, self.moves, self.edges, self.report, self.spacing)
            self.moves = self.plan.pilot
        self.initialize()
        self.source = {key: uploads[key][0] if key in uploads else
                       ("12 × 8 × 2 mm" if key == "stock" else
                        "Ø2 × 4 mm cylinder" if cfg.example_tool == "cylinder" else "legacy stepped")
                       for key in self.meshes}

    def initialize(self):
        cfg = self.cfg
        self.report.update(powered=sum(m.powered for m in self.moves),
                           travel=sum(not m.powered and m.mode != "cmd" for m in self.moves))
        path = np.array([cfg.start] + [m.end for m in self.moves])
        self.report["bounds"] = [path.min(axis=0).tolist(), path.max(axis=0).tolist()]
        self.anchor = np.rint(path[0]/cfg.pitch).astype(int)
        self.window = None
        if cfg.scope == "window":
            self.window = StockWindow(self.meshes, cfg, self.anchor)
            g = self.grid = self.window.grid
            self.fill, self.mask = self.window.load(self.anchor)
        else:
            g = self.grid = geo.Grid(self.meshes, path, cfg.pitch)
            self.fill = g.voxelize(self.meshes["stock"]).astype(float)
            self.mask = (g.voxelize(self.meshes["mask"]) if "mask" in self.meshes
                         else np.zeros(g.shape, bool))
        moving = {}
        for role in ("tool", "sleeve"):
            if role in self.meshes:
                moving[role] = g.voxelize(self.meshes[role], self.anchor*cfg.pitch)
        self.moving = {key: np.argwhere(a) for key, a in moving.items()}
        combined = moving["tool"] | moving.get("sleeve", False)
        self.skin = shell(combined)
        self.workers = min(cfg.threads or MAX_THREADS, MAX_THREADS)
        self.activity = "Initializing geometry"
        self.hits = self.reused = self.queries = self.retries = self.substeps = 0
        self.timing = dict(clearance=0., field=0., erosion=0., window=0., mesh=0.)
        self.spacing = fit_length(self.moves, cfg.start, self.spacing, LIMITS["segments"])
        # Boundary-only distances require disjoint solids at initialization.
        # Test every integer alignment that can overlap at the fractional start.
        delta = path[0]/cfg.pitch-self.anchor
        obstacle = (self.fill > 0) | self.mask
        for shift in product(*[{math.floor(d), math.ceil(d)} for d in delta]):
            if np.any(np.roll(combined, shift, axis=(0, 1, 2)) & obstacle):
                raise ValueError("Tool or sleeve overlaps stock or mask at the initial XYZ")
        self.tree = None
        self.cache = None
        self.previous = None
        self.solves = 0
        self.last_field = {}
        self.line = None
        self.initial = self.fill.sum()
        self.position = path[0]
        self.total = np.linalg.norm(np.diff(path, axis=0), axis=1).sum()
        self.distance = self.elapsed = 0.
        self.worst = self.gap(path[0])
        self.frame_spacing = max(cfg.pitch, self.total/PLAYBACK_INTERVALS)
        # Reserve one share for each possible frame, including both endpoints.
        self.frame_budget = PLAYBACK_BYTES // (1 + min(PLAYBACK_INTERVALS, math.ceil(self.total/cfg.pitch)))

    def recenter(self):
        # Only shift between committed segments. Failed feed trials must never
        # publish their intermediate stock state to the sparse backing store.
        if not self.window:
            return
        anchor = np.rint(self.position/self.cfg.pitch).astype(int)
        if np.array_equal(anchor, self.anchor):
            return
        started = perf_counter()
        self.activity = "Shifting voxel window"
        self.window.save(self.fill)
        self.anchor = anchor
        fill, mask = self.window.load(anchor)
        # The calculation is tool-relative. Partial metal stays solid until
        # exhausted, so an identical occupancy and mask preserve both fields.
        if not (np.array_equal(fill > 0, self.fill > 0) and np.array_equal(mask, self.mask)):
            self.tree = self.cache = None
        else:
            self.reused += 1
        self.fill, self.mask = fill, mask
        self.initial = self.fill.sum()
        self.timing["window"] += perf_counter()-started

    def removed_volume(self):
        prior = self.window.removed if self.window else 0.
        return (prior + (self.initial-self.fill.sum()))*self.cfg.pitch**3

    def gap(self, pos, nearest=False):
        started = perf_counter()
        self.activity = "Checking clearance"
        value = self.clearance(pos, nearest)
        self.timing["clearance"] += perf_counter()-started
        return value

    def clearance(self, pos, nearest=False):
        # L-infinity distance between translated closed voxel boxes. Conservative
        # with respect to Euclidean separation, including the two insulators.
        if self.tree is None:
            self.tree = cKDTree(shell((self.fill > 0) | self.mask))
            self.gaps = {}
        # A reused window tree lives in the moving frame.
        offset = pos/self.cfg.pitch-self.anchor
        key = tuple(offset)
        if not nearest and key in self.gaps:
            return self.gaps[key]
        moving = self.skin + offset
        # Distance to the stock bounding box is a lower bound on the exact
        # Chebyshev distance. A real neighbor supplies an upper bound. Points
        # beyond that bound cannot improve the minimum or the feed neighborhood.
        lower = np.maximum(self.tree.mins-moving, moving-self.tree.maxes).max(axis=1)
        seed = lower.argmin()
        low = self.tree.query(moving[seed], p=np.inf)[0]
        check = lower <= low+.5 if nearest else lower < low
        if check.any():
            points = moving[check]
            workers = min(self.workers, max(1, len(points)//256))
            distances, indices = self.tree.query(points, p=np.inf, workers=workers)
            low = min(low, distances.min())
        self.queries += 1
        g = float((low-1)*self.cfg.pitch)
        if self.window:
            # Treat all unknown space beyond the window as occupied. This
            # also provides a finite lower bound while traversing open air.
            outside = min(moving.min(), (np.asarray(self.grid.shape)-1-moving.max(axis=0)).min())
            g = min(g, float(outside*self.cfg.pitch))
        if len(self.gaps) >= 32:
            self.gaps.clear()
        self.gaps[key] = g
        if nearest:
            near = indices[distances <= low+.5]
            near = near[near < self.tree.n]
            return g, tuple(self.tree.data[np.unique(near)].astype(int).T)
        return g

    def field(self, pos):
        g, cfg = self.grid, self.cfg
        snapped = np.rint(pos/cfg.pitch).astype(int)
        shift = snapped-self.anchor
        center = snapped*cfg.pitch
        if self.cache is not None and np.array_equal(shift, self.cache[0]):
            self.hits += 1
            # An identical local field can follow a moving window in world XY.
            if cfg.domain == "jet":
                self.last_field = dict(self.last_field, jet=center[:2].tolist())
            return self.cache[1]
        started = perf_counter()
        self.solves += 1
        if self.solves > LIMITS["solves"]:
            raise ValueError(f"Exceeded {LIMITS['solves']:,} field solves. Shorten the program or increase pitch.")
        tool, blocked = np.zeros(g.shape, bool), self.mask.copy()
        for role, points in self.moving.items():
            arr = tool if role == "tool" else blocked
            arr[tuple((points+shift).T)] = True
        stock = self.fill > 0
        self.activity = "Building electrolyte domain"
        wet = electrolyte(g, stock, tool, blocked, center, cfg)
        self.activity = f"Solving field {self.solves:,}"
        result = solve(stock & ~blocked, tool & ~blocked, wet, cfg, self.previous)
        duration = perf_counter()-started
        self.timing["field"] += duration
        self.last_field = dict(iterations=result.iterations, threads=result.threads,
                               duration=duration, dissolving=len(result.dissolving),
                               cells=result.cells, residual=result.residual)
        if cfg.domain == "jet":
            self.last_field["jet"] = center[:2].tolist()
        self.previous = result.potential
        self.cache = shift, result
        return result

    def model_info(self):
        cfg = self.cfg
        return dict(shape=self.grid.shape, pitch=cfg.pitch, length=self.total,
                    spacing=self.spacing, requested=cfg.segment_length, scope=cfg.scope,
                    source=self.source, rapid=cfg.rapid, margin=cfg.margin,
                    domain=cfg.domain, radius=cfg.radius, film_radius=cfg.film_radius,
                    thickness=cfg.thickness, voltage=cfg.voltage, conductivity=cfg.conductivity,
                    minimum_gap=cfg.minimum, target_gap=cfg.target, max_feed=cfg.max_feed,
                    initial_z_lift=self.plan.stats["lift"] if cfg.auto_z else None,
                    requested_threads=cfg.threads, blocks=sum(m.mode != "cmd" for m in self.moves),
                    export_shape=self.window.export_grid.shape if self.window else self.grid.shape,
                    triangles={k: m.GetNumberOfPolys() for k, m in self.meshes.items()},
                    bounds={k: geo.bounds(m).tolist() for k, m in self.meshes.items()})

    def preview(self):
        voxels = {"stock": geo.packed(self.grid.surface(self.fill, allow_empty=bool(self.window)))}
        if "mask" in self.meshes:
            voxels["mask"] = geo.packed(self.grid.surface(self.mask, allow_empty=bool(self.window)))
        for role, points in self.moving.items():
            material = np.zeros(self.grid.shape, bool)
            material[tuple(points.T)] = True
            voxels[role] = geo.packed(self.grid.surface(material), self.anchor*self.cfg.pitch)
        pilot_path = []
        if self.plan and self.plan.stats["stage"] == "corrected":
            pilot_path = [list(self.cfg.start), *(m.end.tolist() for m in self.plan.pilot)]
        return dict(kind="preview", edges=self.edges, pilot_path=pilot_path, program=self.report, voxels=voxels, **self.model_info(), start=self.position.tolist(),
                    gap=self.worst, volume=None if self.window else self.initial*self.cfg.pitch**3,
                    window=self.window_info(),
                    meshes={k: geo.packed(m) for k, m in self.meshes.items()},
                    path=[[m.end.tolist(), m.feed, m.mode, m.powered] for m in self.moves if m.mode != "cmd"])

    def window_info(self):
        if not self.window:
            return None
        lo = self.grid.lower*self.cfg.pitch
        hi = lo + np.array(self.grid.shape)*self.cfg.pitch
        return [lo.tolist(), hi.tolist()]

    def swept_gap(self, start, end):
        """Bound translation against the current (pre-erosion) voxel boxes."""
        first, last = self.gap(start), self.gap(end)
        delta = end-start
        middle = self.gap(start+delta/2)
        bound = .5*(middle+min(first, last)-np.linalg.norm(delta)/2)
        if bound >= self.cfg.minimum-1e-9:
            return bound

        # Resolve ambiguous Lipschitz bounds exactly. For any pair of voxels
        # the box gap in pitches is max_i |offset_i(t) + integer_i| - 1.
        # Its minimum is at an endpoint, a zero or a tie of two components.
        # All such times occur at integer crossings of x, y, z or x +/- y,
        # x +/- z, y +/- z. Window face distances are affine as well.
        lo = min(first, middle, last)
        if lo < self.cfg.minimum-1e-9:
            return lo  # already witnessed a violation
        a = start/self.cfg.pitch-self.anchor
        v = delta/self.cfg.pitch
        times = set()
        for axis in SWEEP_AXES:
            origin, slope = axis @ a, axis @ v
            if slope:
                low, high = sorted((origin, origin+slope))
                for k in range(math.floor(low)+1, math.ceil(high)):
                    times.add((k-origin)/slope)
        for t in sorted(times):
            lo = min(lo, self.gap(start+t*delta))
        return lo

    def segment(self, move, room=math.inf):
        cfg, p = self.cfg, self.cfg.pitch
        pos = self.position
        length = np.linalg.norm(move.end-pos)
        gap = self.gap(pos)
        if gap < cfg.minimum-1e-9:
            raise ValueError(f"Gap {gap:.4f} mm is below the minimum at the start of a step")
        direction = (move.end-pos)/length if length else np.zeros(3)
        ds = min(length, p, room)
        predicted = self.gap(pos+direction*ds)
        # Refine approaching edges, changing depths and close passages.
        if abs(predicted-gap) > .1*p or direction[2] or gap < cfg.target:
            ds = min(ds, .5*p)
        # A powered step can start eroding before its nominal endpoint is
        # clear. Find a safe prefix, then let feed control earn more room.
        for _ in range(13):
            end = move.end if length-ds < 1e-10 else pos+direction*ds
            bound = self.swept_gap(pos, end)
            if bound >= cfg.minimum-1e-9:
                break
            if not move.powered or ds < 2e-6:
                break
            ds *= .5
        if bound < cfg.minimum-1e-9:
            reason = ("No clear powered advance. Check entry clearance, masks and dissolution."
                      if move.powered else "Power is off. Check the approach, retract and power height.")
            raise ValueError(f"Swept gap below {cfg.minimum:g} mm near XYZ {np.round(pos, 5)} "
                             f"(start gap {gap:.6f} mm). {reason}")
        last = self.gap(end)
        self.worst = min(self.worst, bound)
        field = self.field(pos) if move.powered else None
        if move.mode == "G4":
            return end, 0., move.seconds, bound
        if move.mode == "G0":
            return end, 0., 60*ds/cfg.rapid, bound
        speed = min(move.feed, cfg.max_feed)
        if field is not None:
            # Local recession and proportional gap feedback with a commanded ceiling.
            closing = max(0., (gap-last)/ds)
            horizon = min(length, p)
            lookahead = self.gap(pos + direction*horizon)
            closing = max(closing, (gap-lookahead)/horizon)
            ratio = (min(gap, last)-cfg.minimum)/(cfg.target-cfg.minimum)
            limit = speed*min(1., max(.05, ratio))
            if closing > .01:
                _, near = self.gap(pos, True)
                local = field.rate[near]*p*60
                recession = float(np.percentile(local, 20)) if local.size else 0.
                limit = min(limit, (recession + 6*max(0., gap-cfg.target))/closing)
            speed = min(speed, max(.0001, min(.02*speed, .05), limit))
        speed = math.floor(speed*1e6+1e-8)/1e6
        return end, speed, 60*ds/speed, bound

    def integrate(self, end, seconds, powered, cancelled):
        time = charge = peak = residual = cells = 0.
        while powered and time < seconds-1e-10:
            if cancelled():
                raise InterruptedError
            f = self.field(self.position+(end-self.position)*(time/seconds))
            started = perf_counter()
            self.activity = "Integrating dissolution"
            step = erode(self.fill, f.rate, seconds-time, self.mask, f.dissolving)
            self.timing["erosion"] += perf_counter()-started
            time += step
            charge += step*f.amps
            peak, residual, cells = max(peak, f.peak), max(residual, f.residual), f.cells
            if np.any(self.fill.flat[f.dissolving] == 0):
                self.tree = self.cache = None
        self.elapsed += seconds
        self.distance += np.linalg.norm(end-self.position)
        self.position = end
        return charge/seconds, peak, residual, cells

    def advance(self, move, end, feed, seconds, cancelled, following=None):
        """Retry on the same starting stock when the next powered sweep is blocked."""
        target = move.end
        if np.array_equal(target, end) and following and following.mode == "G1" and following.powered:
            target = following.end
        remaining = target-end
        length = np.linalg.norm(remaining)
        if not (move.powered and length and feed):
            return feed, seconds, self.integrate(end, seconds, move.powered, cancelled)
        ahead = end + remaining * min(1., .5*self.cfg.pitch/length)
        threshold = self.cfg.minimum-1e-9
        if (self.gap(end) >= threshold + min(length, .5*self.cfg.pitch)
                or self.swept_gap(end, ahead) >= threshold):
            return feed, seconds, self.integrate(end, seconds, True, cancelled)
        start, volume = self.position, self.fill.copy()
        elapsed, distance = self.elapsed, self.distance
        for retry in range(7):
            data = self.integrate(end, seconds, True, cancelled)
            if self.swept_gap(end, ahead) >= threshold:
                break
            slower = math.floor(feed*5e5)/1e6
            if retry == 6 or slower < .0001 or np.array_equal(volume, self.fill):
                break
            self.retries += 1
            seconds = 60*np.linalg.norm(end-start)/slower
            feed = slower
            self.position, self.fill = start, volume.copy()
            self.elapsed, self.distance = elapsed, distance
            self.tree = self.cache = self.previous = None
        return feed, seconds, data

    def run(self, cancelled=lambda: False):
        if self.plan:
            try:
                yield from self.forward(cancelled, pilot=True)
            except ValueError as error:
                raise ValueError(f"Initial compensation pass failed. {error}") from error
            self.moves = self.plan.corrected()
            self.initialize()
        yield from self.forward(cancelled, pilot=False)

    def frame(self, row):
        if self.distance < self.next_frame:
            return
        self.activity = "Extracting playback mesh"
        before = perf_counter()
        surface = self.grid.surface(self.fill, allow_empty=bool(self.window))
        data, simplified = playback_mesh(surface, self.frame_budget)
        if data is not None:
            row.update(mesh=data, simplified=simplified, window=self.window_info())
        else:
            row["frame_skipped"] = True
        self.timing["mesh"] += perf_counter()-before
        self.next_frame = self.distance+self.frame_spacing

    def checked_motion(self, move, cancelled, pilot, count, following):
        try:
            yield from self.motion(move, cancelled, pilot, count, following)
        except ValueError as error:
            raise ValueError(f"Line {move.line}: {error}") from error

    def motion(self, move, cancelled, pilot, count, following=None):
        # Group only collinear, equal-feed samples within the same source block.
        # Every sample still passes the swept bound and advances stock in order.
        length = np.linalg.norm(move.end-self.position)
        span = (length/max(1, math.ceil(length/self.spacing-1e-10))
                if self.spacing and length else math.inf)
        pending = None
        while True:
            if cancelled():
                raise InterruptedError
            if count >= LIMITS["segments"]:
                raise ValueError(f"Exceeded {LIMITS['segments']:,} segments. Check target length, feed changes and source blocks.")
            self.line = move.line
            started = perf_counter()
            self.recenter()
            room = span-(pending["length"] if pending else 0.)
            end, feed, seconds, bound = self.segment(move, room)
            if pending and feed != pending["feed"] and not pilot:
                self.frame(pending)
            distance = float(np.linalg.norm(end-self.position))
            feed, seconds, data = self.advance(move, end, feed, seconds, cancelled, following)
            amps, peak, residual, cells = data
            self.substeps += 1
            if pending and feed != pending["feed"]:
                yield pending
                count += 1
                pending = None
                if count >= LIMITS["segments"]:
                    raise ValueError(f"Exceeded {LIMITS['segments']:,} segments after a feed change.")
            if pending is None:
                pending = dict(kind="planning" if pilot else "step", segment=count+1,
                               line=move.line, mode=move.mode, feed=feed, powered=move.powered,
                               programmed=move.feed,
                               seconds=0., amps=0., gap=bound, peak=0., residual=0.,
                               length=0., samples=0, duration=0.)
            r = pending
            duration = r["seconds"]+seconds
            r.update(end=end.tolist(), seconds=duration, elapsed=self.elapsed,
                     amps=(r["amps"]*r["seconds"]+amps*seconds)/duration if duration else 0.,
                     gap=min(bound,r["gap"]), minimum=self.worst, peak=max(peak,r["peak"]),
                     residual=max(residual,r["residual"]), active=cells, solves=self.solves,
                     field=self.last_field, removed=self.removed_volume(),
                     progress=self.distance/self.total if self.total else 1.,
                     length=r["length"]+distance, samples=r["samples"]+1, retries=self.retries,
                     hits=self.hits, reused=self.reused, queries=self.queries)
            done = np.array_equal(end, move.end)
            flush = done or not self.spacing or span-r["length"] < 1e-10
            if flush and not pilot:
                self.frame(r)
            r["duration"] += perf_counter()-started
            r["timing"] = self.timing.copy()
            if flush:
                yield pending
                count += 1
                pending = None
            if done:
                break

    def forward(self, cancelled, pilot):
        out = ["(ElectroCAM - simulation only - independently verify before use)",
               "(Start XYZ mm " + " ".join(f"{x:.8f}" for x in self.cfg.start) + ")",
               "G21 G90 G17 G94"]
        # The normalized NC file must reproduce milling power transitions
        # even when an input spindle stayed on across a rapid.
        milling = self.cfg.dialect == "mill"
        enabled = False
        if milling:
            out.append("M5")
        if not pilot:
            yield self.preview()
        count, self.next_frame = 0, 0.
        for index, m in enumerate(self.moves, 1):
            if m.mode == "cmd":
                out.append(m.command)
                continue
            if self.plan and m.mode != "G4" and not m.powered and np.array_equal(self.position, m.end):
                continue
            following = self.moves[index] if index < len(self.moves) else None
            for row in self.checked_motion(m, cancelled, pilot, count, following):
                count = row["segment"]
                if pilot:
                    yield row
                    continue
                end, feed, seconds = np.asarray(row["end"]), row["feed"], row["seconds"]
                if milling and m.powered != enabled:
                    enabled = m.powered
                    out.append("M3" if enabled else "M5")
                xyz = " ".join(f"{k}{v:.9f}" for k, v in zip("XYZ", end))
                block = f"{m.mode} {xyz}"
                if m.mode == "G1":
                    block += f" F{feed:.6f}"
                if m.mode == "G4":
                    block = f"G4 P{seconds:.9f}"
                out.append(block)
                if self.plan:
                    a,b = self.plan.points[index-1:index+1]
                    span = np.linalg.norm(b-a)
                    t = 1-np.linalg.norm(b-end)/span if span else 1.
                    da = a-self.plan.nominal[index-1]
                    db = b-self.plan.nominal[index]
                    row["adjustment"] = (da*(1-t)+db*t).tolist()
                yield row
            if self.plan and index in self.plan.sections:
                self.plan.measure(self, index, pilot)
        if pilot:
            return
        if self.window:
            self.activity = "Rebuilding full stock"
            yield dict(kind="rebuild")
            surface = self.window.final_surface(self.fill)
            self.initial = self.fill.sum()
        else:
            surface = self.grid.surface(self.fill)
        if milling:
            if enabled:
                out.append("M5")
            out.append("M30")
        self.activity = "Validating and encoding STL"
        mesh = geo.closed(surface, limit=2_000_000)
        preview = display_mesh(mesh)
        floor_error = self.plan.max_error if self.cfg.auto_z else None
        yield dict(kind="done", triangles=mesh.GetNumberOfPolys(), floor_error=floor_error,
                   feedback=self.plan.final if self.plan else None, code="\n".join(out)+"\n", mesh=geo.packed(preview),
                   simplified=preview is not mesh, stl=geo.stl(mesh))

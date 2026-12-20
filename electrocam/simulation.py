"""Segment planning, swept clearance and coupled time integration."""
import math
from itertools import product

import numpy as np
from scipy.ndimage import binary_erosion
from scipy.spatial import cKDTree

from . import geometry as geo
from .compute import LIMITS
from .gcode import parse
from .window import StockWindow, display_mesh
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


def shell(a):
    return np.argwhere(a & ~binary_erosion(a))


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
                    self.meshes[role] = geo.demo(role)
            except Exception as err:
                raise ValueError(f"Cannot import {role}. {err}") from err
        self.plan = None
        if cfg.variable_overcut or cfg.auto_z:
            from .feedback import Plan
            self.plan = Plan(cfg, self.moves, self.edges, self.report)
            self.moves = self.plan.pilot
        self.initialize()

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
        self.frame_bytes = 0

    def recenter(self):
        # Only shift between committed segments. Failed feed trials must never
        # publish their intermediate stock state to the sparse backing store.
        if not self.window:
            return
        anchor = np.rint(self.position/self.cfg.pitch).astype(int)
        if np.array_equal(anchor, self.anchor):
            return
        self.window.save(self.fill)
        self.anchor = anchor
        self.fill, self.mask = self.window.load(anchor)
        self.initial = self.fill.sum()
        self.tree = self.previous = self.cache = None

    def removed_volume(self):
        prior = self.window.removed if self.window else 0.
        return (prior + self.initial-self.fill.sum())*self.cfg.pitch**3

    def gap(self, pos, nearest=False):
        # L-infinity distance between translated closed voxel boxes. Conservative
        # with respect to Euclidean separation, including the two insulators.
        if self.tree is None:
            self.tree = cKDTree(shell((self.fill > 0) | self.mask))
        moving = self.skin + (pos/self.cfg.pitch-self.anchor)
        distances, indices = self.tree.query(moving, p=np.inf)
        low = distances.min()
        g = float((low-1)*self.cfg.pitch)
        if self.window:
            # Treat all unknown space beyond the window as occupied. This
            # also provides a finite lower bound while traversing open air.
            outside = min(moving.min(), (np.asarray(self.grid.shape)-1-moving.max(axis=0)).min())
            g = min(g, float(outside*self.cfg.pitch))
        if nearest:
            near = indices[distances <= low+.5]
            near = near[near < self.tree.n]
            return g, tuple(self.tree.data[np.unique(near)].astype(int).T)
        return g

    def field(self, pos):
        g, cfg = self.grid, self.cfg
        shift = np.rint(pos/cfg.pitch).astype(int)-self.anchor
        if self.cache is not None and np.array_equal(shift, self.cache[0]):
            return self.cache[1]
        self.solves += 1
        if self.solves > LIMITS["solves"]:
            raise ValueError(f"Exceeded {LIMITS['solves']:,} field solves. Shorten the program or increase pitch.")
        tool, blocked = np.zeros(g.shape, bool), self.mask.copy()
        for role, points in self.moving.items():
            arr = tool if role == "tool" else blocked
            arr[tuple((points+shift).T)] = True
        stock = self.fill > 0
        wet = electrolyte(g, stock, tool, blocked, (shift+self.anchor)*cfg.pitch, cfg)
        result = solve(stock & ~blocked, tool & ~blocked, wet, cfg, self.previous)
        self.last_field = dict(iterations=result.iterations, threads=result.threads,
                               cells=result.cells, residual=result.residual)
        self.previous = result.potential
        self.cache = shift, result
        return result

    def model_info(self):
        return dict(shape=self.grid.shape, pitch=self.cfg.pitch, length=self.total,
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
        return dict(kind="preview", edges=self.edges, pilot_path=pilot_path, program=self.report, rapid=self.cfg.rapid, voxels=voxels, **self.model_info(), start=self.position.tolist(),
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

    def segment(self, move):
        cfg, p = self.cfg, self.cfg.pitch
        pos = self.position
        length = np.linalg.norm(move.end-pos)
        gap, near = self.gap(pos, True)
        if gap < cfg.minimum-1e-9:
            raise ValueError(f"Gap {gap:.4f} mm is below the minimum at the start of a step")
        direction = (move.end-pos)/length if length else np.zeros(3)
        ds = min(length, p)
        predicted = self.gap(pos+direction*ds)
        # Refine approaching edges, changing depths and close passages.
        if abs(predicted-gap) > .1*p or direction[2] or gap < cfg.target:
            ds = min(ds, .5*p)
        end = move.end if length-ds < 1e-10 else pos+direction*ds
        # The distance field is 1-Lipschitz. Each half interval is bounded by
        # its endpoint gaps and length, even when it straddles a thin obstacle.
        middle, last = self.gap((pos+end)/2), self.gap(end)
        bound = .5*(middle+min(gap, last)-ds/2)
        if bound < cfg.minimum-1e-9:
            raise ValueError(f"Swept gap bound {bound:.4f} mm below {cfg.minimum:g} mm "
                             f"near XYZ {np.round(pos, 4)}. Change the path, feed or resolution.")
        self.worst = min(self.worst, bound)
        field = self.field(pos) if move.powered else None
        if move.mode == "G4":
            return end, 0., move.seconds, bound
        if move.mode == "G0":
            return end, 0., 60*ds/cfg.rapid, bound
        speed = min(move.feed, cfg.max_feed)
        if field is not None:
            # Local recession and proportional gap feedback with a commanded ceiling.
            local = field.rate[near]*p*60
            recession = float(np.percentile(local, 20)) if local.size else 0.
            closing = max(0., (gap-last)/ds)
            horizon = min(length, p)
            lookahead = self.gap(pos + direction*horizon)
            closing = max(closing, (gap-lookahead)/horizon)
            ratio = (min(gap, last)-cfg.minimum)/(cfg.target-cfg.minimum)
            limit = speed*min(1., max(.05, ratio))
            if closing > .01:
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
            step = erode(self.fill, f.rate, seconds-time, self.mask)
            time += step
            charge += step*f.amps
            peak, residual, cells = max(peak, f.peak), max(residual, f.residual), f.cells
            if time < seconds-1e-10:
                self.tree = self.cache = None
            elif np.any((self.fill == 0) & (f.rate > 0)):
                self.tree = self.cache = None
        self.elapsed += seconds
        self.distance += np.linalg.norm(end-self.position)
        self.position = end
        return charge/seconds, peak, residual, cells

    def advance(self, move, end, feed, seconds, cancelled):
        """Try slower feeds if the next half-cell of this move would be blocked."""
        remaining = move.end-end
        length = np.linalg.norm(remaining)
        if not (move.powered and length and feed):
            return feed, self.integrate(end, seconds, move.powered, cancelled)
        ahead = end + remaining * min(1., .5*self.cfg.pitch/length)
        if (self.gap(ahead) >= self.cfg.minimum + self.cfg.pitch/4
                or self.gap(ahead) >= self.gap(end)-1e-9):
            return feed, self.integrate(end, seconds, True, cancelled)
        start, volume = self.position, self.fill.copy()
        elapsed, distance = self.elapsed, self.distance
        for retry in range(7):
            data = self.integrate(end, seconds, True, cancelled)
            if self.gap(ahead) >= self.cfg.minimum + self.cfg.pitch/8:
                break
            slower = math.floor(feed*5e5)/1e6
            if retry == 6 or slower < .0001 or np.array_equal(volume, self.fill):
                break
            seconds *= feed/slower
            feed = slower
            self.position, self.fill = start, volume.copy()
            self.elapsed, self.distance = elapsed, distance
            self.tree = self.cache = self.previous = None
        return feed, data

    def run(self, cancelled=lambda: False):
        if self.plan:
            try:
                yield from self.forward(cancelled, pilot=True)
            except ValueError as error:
                raise ValueError(f"Initial compensation pass failed. {error}") from error
            self.moves = self.plan.corrected()
            self.initialize()
        yield from self.forward(cancelled, pilot=False)

    def forward(self, cancelled, pilot):
        p = self.cfg.pitch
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
        count, next_frame = 0, 0.
        for index, m in enumerate(self.moves, 1):
            if m.mode == "cmd":
                out.append(m.command)
                continue
            if self.plan and m.mode != "G4" and not m.powered and np.array_equal(self.position, m.end):
                continue
            while True:
                if cancelled():
                    raise InterruptedError
                count += 1
                self.line = m.line
                if count > LIMITS["segments"]:
                    raise ValueError(f"Exceeded {LIMITS['segments']:,} segments. Increase pitch or shorten the path.")
                try:
                    self.recenter()
                    end, feed, seconds, bound = self.segment(m)
                    feed, data = self.advance(m, end, feed, seconds, cancelled)
                    amps, peak, residual, cells = data
                except ValueError as error:
                    raise ValueError(f"Line {m.line}: {error}") from error
                stats = dict(segment=count, line=m.line, solves=self.solves,
                             field=self.last_field, elapsed=self.elapsed,
                             progress=self.distance/self.total if self.total else 1.)
                if pilot:
                    yield dict(kind="planning", **stats)
                    if np.array_equal(self.position, m.end):
                        break
                    continue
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
                row = dict(kind="step", **stats, mode=m.mode, end=end.tolist(), feed=feed,
                           seconds=seconds, powered=m.powered, gap=bound, minimum=self.worst, amps=amps,
                           peak=peak, residual=residual, active=cells,
                           removed=self.removed_volume())
                if self.plan:
                    a,b = self.plan.points[index-1:index+1]
                    span = np.linalg.norm(b-a)
                    t = 1-np.linalg.norm(b-end)/span if span else 1.
                    da = a-self.plan.nominal[index-1]
                    db = b-self.plan.nominal[index]
                    row["adjustment"] = (da*(1-t)+db*t).tolist()
                if self.distance >= next_frame and self.frame_bytes < 24_000_000:
                    row["mesh"] = geo.packed(self.grid.surface(self.fill, allow_empty=bool(self.window)))
                    row["window"] = self.window_info()
                    self.frame_bytes += sum(map(len, row["mesh"]))
                    next_frame = self.distance+max(p, self.total/48)
                yield row
                if np.array_equal(self.position, m.end):
                    break
            if self.plan and index in self.plan.sections:
                self.plan.measure(self, index, pilot)
        if pilot:
            return
        if self.window:
            yield dict(kind="rebuild")
            surface = self.window.final_surface(self.fill)
            self.initial = self.fill.sum()
        else:
            surface = self.grid.surface(self.fill)
        if milling:
            if enabled:
                out.append("M5")
            out.append("M30")
        mesh = geo.closed(surface, limit=2_000_000)
        preview = display_mesh(mesh)
        floor_error = self.plan.max_error if self.cfg.auto_z else None
        yield dict(kind="done", floor_error=floor_error, code="\n".join(out)+"\n", mesh=geo.packed(preview),
                   simplified=preview is not mesh, stl=geo.stl(mesh))

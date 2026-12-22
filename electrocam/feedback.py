"""One inverse correction from a sacrificial forward solve on fresh stock."""
from copy import copy
from dataclasses import replace
import math

import numpy as np
from scipy.ndimage import gaussian_filter1d
from shapely.geometry import LineString

from .compute import LIMITS
from .contours import EPS, cut_side


def surface_z(fill, grid):
    """Height of surviving top metal, treating top-cell fill as a vertical fraction."""
    last = fill.shape[2] - 1 - np.argmax(fill[:, :, ::-1] > 0, axis=2)
    fraction = np.take_along_axis(fill, last[:, :, None], axis=2)[:, :, 0]
    return np.where(fraction > 0, (grid.lower[2]+last+fraction)*grid.pitch, np.nan)


class Heights:
    """Sample the top and recession in work coordinates after a complete pass."""

    def __init__(self, job):
        self.job = job
        self.pitch = job.cfg.pitch
        self.cache = {}
        if job.window:
            job.window.save(job.fill)
            job.initial = job.fill.sum()
            # A tall workpiece still needs only a small patch of columns at once.
            self.base = job.window.export_grid
            self.size = max(1, min(64, int(math.sqrt(2_000_000/self.base.shape[2]))))
        else:
            self.base = job.grid
            self.size = max(job.grid.shape[:2])

    def patch(self, key):
        if key not in self.cache:
            job = self.job
            g = copy(self.base)
            if job.window:
                start = np.array(key)*self.size
                g.lower = self.base.lower.copy()
                g.lower[:2] += start
                g.shape = (*np.minimum(self.size, np.array(g.shape[:2])-start), g.shape[2])
            original = g.voxelize(job.meshes["stock"], allow_empty=True)
            current = job.fill
            if job.window:
                current = original.astype(float)
                for box, tile in job.window.overlap(g):
                    np.copyto(current[box], tile, where=np.isfinite(tile))
            # Keep the original height separately: an empty column may be
            # exterior air or it may be a breakthrough during this pass.
            top = surface_z(current, g)
            original_top = surface_z(original, g)
            bottom = (g.lower[2] + np.argmax(original, axis=2))*g.pitch
            # The bottom is useful for wall recession only. Never substitute
            # it for a missing blind floor. Sum fill to catch thin bridges.
            self.cache[key] = np.stack((top, original_top, np.where(
                np.isfinite(top), top, bottom), current.sum(axis=2)*g.pitch), axis=-1)
        return self.cache[key]

    def sample(self, xy, *, wall=False):
        # A station on a stock edge lies half a pitch from the last column
        # center. Interpolate from the material side only, without extending
        # the footprint beyond the original voxel faces.
        q = (xy-self.base.origin[:2])/self.pitch
        indices = np.floor(q).astype(int)
        uv = q-indices
        values = np.zeros((*xy.shape[:-1], 4))
        weight = np.zeros(xy.shape[:-1])
        supported = np.zeros(xy.shape[:-1], bool)
        for dx, dy in [(0,0), (0,1), (1,0), (1,1)]:
            ij = indices + (dx,dy)
            weights = np.prod(np.where([dx,dy], uv, 1-uv), axis=-1)
            valid = np.all((ij >= 0) & (ij < self.base.shape[:2]), axis=-1)
            use = valid & (weights > EPS)
            if not np.any(use):
                continue
            points = ij[use]
            keys, group = np.unique(points//self.size, axis=0, return_inverse=True)
            samples = np.empty((len(points), 4))
            for i, key in enumerate(keys):
                take = group == i
                samples[take] = self.patch(tuple(key))[tuple((points[take] % self.size).T)]
            metal = np.isfinite(samples[:, 1])
            supported[use] |= metal & (np.abs(q[use]-points).max(axis=1) <= .5+EPS)
            # Skip only original air. A depleted stock column must propagate
            # its missing floor, even if an adjacent column survived.
            samples[~metal] = 0.
            values[use] += samples * weights[use, None]
            weight[use] += metal * weights[use]
        self.supported = supported
        values /= np.where(supported, weight, np.nan)[..., None]
        self.remaining = values[..., 3]
        if wall:
            values[..., 0] = values[..., 2]
        values[..., 1] -= values[..., 0]
        return values[..., :2]

    def side(self, xy, unit, extent):
        """First original stock along wall-facing rays, or around a center path."""
        if unit is None:
            angle = np.arange(16)*math.pi/8
            rays = np.column_stack((np.cos(angle), np.sin(angle)))[None, :, :]
        else:
            rays = -unit[:, None, :]
        n = max(1, math.ceil(2*extent/self.pitch))
        batch = 100_000 // (n*rays.shape[1])
        if batch < 1:
            raise ValueError("Too many side probes. Check tool size and pitch.")
        radii = np.linspace(extent/n, extent, n)[None,:,None,None]
        profile = np.empty_like(xy)
        remaining = np.empty(len(xy))
        for start in range(0, len(xy), batch):
            part = slice(start, start+batch)
            vectors = rays if unit is None else rays[part]
            probes = xy[part,None,None,:] + radii*vectors[:,None,:,:]
            samples = self.sample(probes.reshape(len(probes), -1, 2), wall=True)
            # All-air rays return NaN at every point, including index zero.
            index = np.arange(len(probes)), self.supported.argmax(axis=1)
            profile[part], remaining[part] = samples[index], self.remaining[index]
        return profile, remaining

    def bridges(self, xy):
        """Maximum remaining metal in any original column touched per XY segment."""
        # Split at each grid plane. A point exactly on a voxel face or corner
        # belongs to both sides. Bound memory independently of job length.
        result = np.full(len(xy)-1, np.nan)
        coords = xy/self.pitch
        for i, (a, b) in enumerate(zip(coords, coords[1:])):
            delta = b-a
            crossings = [np.array([0.,1.])]
            for start, stop in zip(a,b):
                if abs(stop-start) > EPS:
                    lo, hi = sorted((start, stop))
                    planes = np.arange(math.floor(lo)+1, math.ceil(hi))
                    crossings.append((planes-start)/(stop-start))
            t = np.concatenate(crossings)
            points = a+t[:,None]*delta
            boxes = np.unique(np.floor(points[:,None,:]+EPS*np.array(
                [[-1,-1],[-1,1],[1,-1],[1,1]])).reshape(-1,2), axis=0)
            self.sample((boxes+.5)*self.pitch)
            if self.supported.any():
                result[i] = self.remaining[self.supported].max()
        return result


def reach(loss, radii, depth):
    """First downward crossing of a depth threshold along each wall-facing ray."""
    below = loss < depth[:, None]
    found = below.any(axis=1)
    hi = np.where(found, below.argmax(axis=1), len(radii)-1)
    lo = np.maximum(0, hi-1)
    rows = np.arange(len(loss))
    near, far = loss[rows, lo], loss[rows, hi]
    fraction = np.clip((near-depth)/np.maximum(near-far, 1e-15), 0, 1)
    width = np.where(found, radii[lo]+fraction*(radii[hi]-radii[lo]), radii[-1])
    missing = np.any(~np.isfinite(loss) & (np.arange(len(radii)) <= hi[:, None]), axis=1)
    return np.where(missing, np.nan, width)


def normals(points, side, closed):
    """Vertex displacement per unit offset, including the miter at a turn."""
    delta = np.diff(points[:, :2], axis=0)
    u = delta/np.linalg.norm(delta, axis=1)[:, None]
    n = side*np.column_stack((-u[:, 1], u[:, 0]))
    a = np.vstack((n[-1] if closed else n[0], n))
    b = np.vstack((n, n[0] if closed else n[-1]))
    return (a+b)/(1+(a*b).sum(axis=1, keepdims=True))


def smooth(values, closed):
    if closed:
        filtered = gaussian_filter1d(values[:-1], 1, mode="wrap")
        return np.r_[filtered, filtered[0]]
    return gaussian_filter1d(values, 1, mode="nearest")


class Plan:
    """Keep source blocks, nominal cut heights, and links to each pilot station."""

    def __init__(self, cfg, moves, edges, report, spacing=None):
        self.cfg, self.edges = cfg, edges
        self.seed = report.get("compensation", {}).get("overcut", 0.)
        self.stats = report["feedback"] = dict(stage="pilot", xy=cfg.variable_overcut,
            z=cfg.auto_z, through=cfg.through_cut, limit=cfg.correction_limit, lift=(cfg.initial_z_lift or cfg.target) if cfg.auto_z else 0.,
            wall_depth=cfg.wall_depth, clipped=0, missing=0)
        self.blocks, self.passes = [], {}
        pos = np.array(cfg.start)
        first = None
        stations = 0
        for move in moves:
            length = np.linalg.norm(move.end[:2]-pos[:2])
            if move.powered and length > EPS:
                if abs(move.end[2]-pos[2]) > EPS:
                    raise ValueError(f"Line {move.line}: Use level XY passes with separate plunges.")
                if first is None:
                    first = len(self.blocks)
                count = max(1, math.ceil(length/(spacing or cfg.pitch)-1e-10))
                stations += count
                if stations > LIMITS["segments"]:
                    raise ValueError("Too many correction stations. Split the program.")
                for i in range(1, count):
                    self.blocks.append(replace(move, end=pos+(move.end-pos)*(i/count)))
            elif first is not None:
                self.passes[len(self.blocks)] = first
                first = None
            self.blocks.append(move)
            pos = move.end
        if first is not None:
            self.passes[len(self.blocks)] = first
        if edges and len(self.passes) != len(edges):
            raise ValueError("Corrections need a distinct approach between edge passes.")
        if not self.passes:
            raise ValueError("Field compensation requires at least one powered XY pass.")
        self.nominal = np.array([cfg.start, *(m.end for m in self.blocks)])
        self.xy = np.zeros(len(self.nominal))
        self.z = np.zeros_like(self.xy)
        self.direction = np.zeros_like(self.nominal[:, :2])
        lateral = np.linalg.norm(np.diff(self.nominal[:, :2], axis=0), axis=1) > EPS
        self.stacks = np.r_[0, np.cumsum(lateral | [m.xy_link for m in self.blocks])]
        self.dwell = np.r_[0, np.cumsum([m.mode != "G4" for m in self.blocks])]
        self.sections = {}
        for k, (end, start) in enumerate(self.passes.items()):
            section = slice(start, end+1)
            points = self.nominal[section]
            closed = np.linalg.norm(points[-1,:2]-points[0,:2]) < EPS
            self.sections[end] = section, closed, k
            if edges:
                self.direction[section] = normals(points, cut_side(edges[k], cfg.edge_side), closed)
            if cfg.auto_z:
                entry = np.searchsorted(self.dwell, self.dwell[start])
                exit_at = np.searchsorted(self.dwell, self.dwell[end], side="right")
                if entry == 0 or self.stacks[entry] != self.stacks[entry-1]:
                    raise ValueError("Automatic Z requires a separate vertical approach to the floor.")
                if exit_at < len(self.nominal) and self.stacks[exit_at] != self.stacks[end]:
                    raise ValueError("Automatic Z requires a vertical retract before linking moves.")
                self.z[section] = self.stats["lift"]
        if cfg.auto_z:
            linked = np.isin(self.stacks, self.stacks[self.z > 0])
            for i, move in enumerate(self.blocks, 1):
                if move.powered and not linked[i]:
                    raise ValueError(f"Line {move.line}: Isolated powered motion has no floor reference.")
        self.pilot = self.build()
        self.max_error = None
        self.final = {}

    def build(self):
        points = self.nominal.copy()
        shift = self.direction*self.xy[:, None]
        # Vertical entries and retractions inherit XY. Hold shared step-down
        # seams at the calibrated offset when more than one pass uses them.
        anchors = [i for end, start in self.passes.items() for i in (start, end)]
        shared = np.bincount(self.stacks[anchors])
        for end, (s, closed, _) in self.sections.items():
            if closed and (shared[self.stacks[s.start]] > 1 or shared[self.stacks[end]] > 1):
                self.xy[[s.start,end]] = 0
                shift[[s.start,end]] = 0
            for i in (s.start, end):
                if shared[self.stacks[i]] > 1:
                    self.xy[i] = 0
                    shift[i] = 0
                shift[self.stacks == self.stacks[i]] = shift[i]
                self.z[self.dwell == self.dwell[i]] = self.z[i]
        points[:, :2] += shift
        points[:, 2] += self.z
        if not np.array_equal(points[0], self.nominal[0]):
            raise ValueError("Compensation would change the initial position. Add a rapid approach.")
        for end, (s, closed, k) in self.sections.items():
            if not self.cfg.variable_overcut:
                continue
            xy = points[s, :2]
            path = LineString(xy)
            along = (np.diff(xy, axis=0)*np.diff(self.nominal[s,:2], axis=0)).sum(axis=1)
            if (not path.is_simple or np.any(along <= EPS**2) or
                    path.distance(LineString(self.edges[k])) < self.cfg.tip_diameter/2-EPS):
                raise ValueError("Variable offset crosses or collapses a wall. Reduce correction limit.")
        for i, move in enumerate(self.blocks):
            dz = self.nominal[i+1,2]-self.nominal[i,2]
            if (move.powered and self.cfg.power_z is not None and
                    max(points[i,2], points[i+1,2]) > self.cfg.power_z+EPS):
                raise ValueError(f"Line {move.line}: Corrected Z exceeds the power ceiling.")
            if dz and (points[i+1,2]-points[i,2])*dz <= 0:
                raise ValueError(f"Line {move.line}: Z correction reverses travel. Increase approach clearance.")
        self.points = points
        return [replace(move, end=p) for move,p in zip(self.blocks, points[1:])]

    def measure(self, job, end, pilot):
        section, closed, _ = self.sections[end]
        cfg = self.cfg
        surface = Heights(job)
        xy = self.points[section,:2]
        stats = self.stats if pilot else self.final
        direction = self.direction[section]
        unit = direction/np.linalg.norm(direction, axis=1)[:, None] if self.edges else None
        blind = cfg.auto_z and not cfg.through_cut
        floor, depth = surface.sample(xy, wall=not blind).T
        outside = np.zeros(len(xy), dtype=bool)
        if not np.isfinite(floor).all():
            outside = ~surface.supported
            lost = ~np.isfinite(floor) & ~outside
            if blind and lost.any():
                x, y = xy[lost][0]
                raise ValueError(f"Automatic Z detected breakthrough near X{x:.4f} Y{y:.4f}. "
                                 f"No floor at {lost.sum()} of {len(xy)} stations. "
                                 "Select Through cut for intentional breakthrough or increase the initial Z lift.")
        # Retain the interpolated station reading as well as the exact
        # intervening column checks. Side probes change the sampled arrays.
        remaining = surface.remaining.copy() if cfg.through_cut else None
        if outside.any():
            # A cathode can machine with its flank. Probe actual dissolution,
            # never the original air between the center and the workpiece.
            if unit is None:
                extent = max(map(abs, job.meshes["tool"].GetBounds()[:4])) + cfg.target
            else:
                extent = cfg.tip_diameter/2 + self.seed + cfg.correction_limit
            side, metal = surface.side(xy[outside], None if unit is None else unit[outside], extent)
            depth[outside] = side[:,1]
            floor[outside] = np.where((metal > 0) & (side[:,1] > 1e-10), side[:,0], np.nan)
            if cfg.through_cut:
                remaining[outside] = metal
            stats["outside"] = stats.get("outside", 0) + int(outside.sum())
        if not outside.any() and not np.any(depth > 1e-10):
            raise ValueError("No measurable dissolution under the pass. Check power, stock and process.")
        if cfg.auto_z:
            self.measure_z(surface, section, closed, floor, remaining, pilot)
        if cfg.variable_overcut and pilot:
            self.measure_wall(surface, section, closed, unit, outside, depth)

    def measure_z(self, surface, section, closed, floor, remaining, pilot):
        cfg = self.cfg
        stats = self.stats if pilot else self.final
        xy = self.points[section,:2]
        if cfg.through_cut:
            # Check every centerline column, even between widely spaced
            # stations. At off-stock stations also check the near flank.
            spans = surface.bridges(xy)
            remaining[:-1] = np.fmax(remaining[:-1], spans)
            remaining[1:] = np.fmax(remaining[1:], spans)
            if closed:
                remaining[[0,-1]] = np.fmax(remaining[0], remaining[-1])
            valid = np.isfinite(remaining)
            stats["checked"] = stats.get("checked", 0) + int(valid.sum())
            stats["open"] = stats.get("open", 0) + int((remaining == 0).sum())
            if valid.any():
                stats["residual_mm"] = max(stats.get("residual_mm", 0.), float(remaining[valid].max()))
            error = -remaining
        else:
            valid = np.isfinite(floor)
            error = self.nominal[section,2]-floor
            if valid.any():
                peak = float(np.max(np.abs(error[valid])))
                if pilot:
                    self.stats["initial_error"] = max(self.stats.get("initial_error", 0), peak)
                else:
                    self.max_error = max(self.max_error or 0., peak)
        stats["unmeasured"] = stats.get("unmeasured", 0) + int((~valid).sum())
        if not pilot:
            return
        # Keep the initial lift at unsupported stations. Through cuts
        # only lower the tip where metal remains, within both limits.
        change = smooth(np.where(valid, error, 0.), closed)
        change[~valid] = 0.
        if cfg.through_cut:
            change[remaining == 0] = 0.
        lower = max(-cfg.correction_limit, cfg.minimum-self.stats["lift"])
        limited = np.clip(change, lower, cfg.correction_limit)
        self.stats["clipped"] += int(np.count_nonzero(change != limited))
        self.z[section] += limited

    def measure_wall(self, surface, section, closed, unit, outside, depth):
        cfg = self.cfg
        xy = self.points[section,:2]
        direction = self.direction[section]
        radius = cfg.tip_diameter/2
        span = self.seed+cfg.correction_limit
        count = max(2, math.ceil(2*span/cfg.pitch)+1)
        if count*len(xy) > 2_000_000:
            raise ValueError("Too many wall probes. Reduce correction limit or split the path.")
        radii = np.linspace(radius, radius+span, count)
        probes = xy[:,None,:]-unit[:,None,:]*radii[None,:,None]
        loss = surface.sample(probes, wall=True)[:,:,1]
        threshold = depth/2 if cfg.wall_depth is None else np.full_like(depth, cfg.wall_depth)
        if cfg.through_cut and cfg.wall_depth is None:
            # Trace the boundary between empty and surviving columns.
            loss = np.where(surface.supported, (surface.remaining == 0).astype(float), np.nan)
            threshold = np.full_like(depth, .5)
        # An exterior ray may start in air. Ignore that prefix only;
        # internal voids still invalidate a crossing.
        if outside.any():
            first = np.isfinite(loss).argmax(axis=1)
            leading = outside[:,None] & (np.arange(count) < first[:,None])
            loss = np.where(leading, threshold[:,None], loss)
        width = reach(loss, radii, threshold)
        missing = ~np.isfinite(width) | ~(depth > 1e-10)
        self.stats["missing"] += int(missing.sum())
        if missing.all() and not outside.any() and not cfg.through_cut:
            raise ValueError("No supported wall samples. Check stock and edge side.")
        raw = np.where(missing, self.seed, width-radius)
        delta = smooth(raw-self.seed, closed)
        limit = cfg.correction_limit/np.linalg.norm(direction, axis=1)
        self.stats["clipped"] += int(np.count_nonzero((abs(delta) >= limit-1e-10) |
                                                      (raw >= span-1e-10)))
        self.xy[section] = np.where(missing, 0., np.clip(delta, -limit, limit))
        if not cfg.through_cut or cfg.wall_depth is not None:
            self.stats["shallow"] = self.stats.get("shallow", 0) + int(np.count_nonzero(depth < threshold))

    def corrected(self):
        moves = self.build()
        indices = np.concatenate([np.arange(start, end+1) for end,start in self.passes.items()])
        self.stats.update(stage="corrected", stations=len(indices))
        for key, values in [("z_lift", self.z), ("side_overcut", self.seed+self.xy)]:
            self.stats[key] = [float(values[indices].min()), float(values[indices].max())]
        return moves

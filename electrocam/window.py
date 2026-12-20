"""World-aligned tool window with persistent sparse edits to stock."""
import math
from copy import copy

import numpy as np

from . import geometry as geo

TILE = 24


class StockWindow:
    """Rasterize just the requested region. Remember fractional cells in world tiles."""

    def __init__(self, meshes, cfg, anchor):
        self.meshes = meshes
        # Validate the cost of final reconstruction before starting a long run.
        self.export_grid = geo.Grid({"stock": meshes["stock"]}, None, cfg.pitch,
                                    limit=geo.EXPORT_LIMIT)
        moving = {k: m for k, m in meshes.items() if k in ("tool", "sleeve")}
        # Extra cells cover integer rounding and one step of swept lookahead.
        padding = math.ceil(cfg.margin/cfg.pitch) + 2
        self.grid = geo.Grid(moving, np.zeros((1, 3)), cfg.pitch, pad=padding)
        self.offset = self.grid.lower.copy()
        self.grid.lower = self.offset + anchor
        self.tiles = {}
        self.removed = 0.

    def overlap(self, grid):
        """Yield paired slices on the current grid and previously edited tiles."""
        lower = grid.lower
        upper = lower + grid.shape
        for key, tile in self.tiles.items():
            start = np.array(key)*TILE
            lo = np.maximum(start, lower)
            hi = np.minimum(start+TILE, upper)
            if np.all(hi > lo):
                box = tuple(map(slice, lo-lower, hi-lower))
                part = tuple(map(slice, lo-start, hi-start))
                yield box, tile[part]

    def read(self, grid, final=False):
        solid = grid.voxelize(self.meshes["stock"], allow_empty=not final)
        fill = solid.astype(np.float32 if final else float, order="F" if final else "C")
        for box, edited in self.overlap(grid):
            np.copyto(fill[box], edited, where=np.isfinite(edited), casting="unsafe")
        return fill

    def load(self, anchor):
        new = self.offset + anchor
        delta = new-self.grid.lower
        shape = np.array(self.grid.shape)
        self.grid.lower = new
        if not hasattr(self, "baseline") or np.any(np.abs(delta) >= shape):
            self.baseline = self.read(self.grid)
            self.mask = (self.grid.voxelize(self.meshes["mask"], allow_empty=True)
                         if "mask" in self.meshes else np.zeros(self.grid.shape, bool))
        else:
            # Preserve the committed overlap, rasterize only newly exposed slabs.
            lo, hi = np.maximum(-delta, 0), shape-np.maximum(delta, 0)
            dst = tuple(map(slice, lo, hi))
            src = tuple(map(slice, lo+delta, hi+delta))
            base, mask = np.empty_like(self.baseline), np.empty_like(self.mask)
            base[dst], mask[dst] = self.baseline[src], self.mask[src]
            for axis in np.flatnonzero(delta):
                start, stop = np.zeros(3, int), shape.copy()
                start[:axis], stop[:axis] = lo[:axis], hi[:axis]
                if delta[axis] > 0:
                    start[axis] = hi[axis]
                else:
                    stop[axis] = lo[axis]
                region = tuple(map(slice, start, stop))
                slab = copy(self.grid)
                slab.lower, slab.shape = new+start, tuple(map(int, stop-start))
                base[region] = self.read(slab)
                mask[region] = (slab.voxelize(self.meshes["mask"], allow_empty=True)
                                if "mask" in self.meshes else False)
            self.baseline, self.mask = base, mask
        return self.baseline.copy(), self.mask

    def save(self, fill):
        changed = np.argwhere(fill != self.baseline)
        if not len(changed):
            return
        self.removed += float(self.baseline.sum()-fill.sum())
        world = changed + self.grid.lower
        keys = world//TILE
        # Group edits in a single pass, including negative world coordinates.
        order = np.lexsort(keys.T)
        borders = np.flatnonzero(np.any(np.diff(keys[order], axis=0), axis=1))+1
        for indices in np.split(order, borders):
            key = tuple(keys[indices[0]])
            if key not in self.tiles:
                self.tiles[key] = np.full((TILE,)*3, np.nan)
            tile = self.tiles[key]
            tile[tuple((world[indices] % TILE).T)] = fill[tuple(changed[indices].T)]
        self.baseline = fill.copy()

    def final_surface(self, fill):
        self.save(fill)
        grid = self.export_grid
        return grid.surface(self.read(grid, final=True))


def cluster(mesh, divisions):
    import vtk
    simple = vtk.vtkQuadricClustering()
    simple.SetInputData(mesh)
    size = np.ptp(geo.bounds(mesh), axis=0)
    simple.SetNumberOfDivisions(*np.maximum(2, np.ceil(divisions*size/size.max()).astype(int)))
    simple.AutoAdjustNumberOfDivisionsOff()
    simple.Update()
    return simple.GetOutput()


def display_mesh(mesh):
    """Bound the browser preview cost. The downloadable STL stays at full pitch."""
    if mesh.GetNumberOfPolys() < 240_000:
        return mesh
    simple = cluster(mesh, 140)
    return simple if simple.GetNumberOfPolys() else mesh


def playback_mesh(mesh, budget):
    """Fit one snapshot, preserving the budget for later motion."""
    # Each triangle needs at least 16 encoded bytes of indices. Check the
    # actual size too, as sharp edges split vertices during normal generation.
    if mesh.GetNumberOfPolys()*16 <= budget:
        data = geo.packed(mesh)
        if sum(map(len, data)) <= budget:
            return data, False
    # Estimate four triangles per bin of the largest projected face,
    # at 16 bytes for indices and about 8 for shared positions per triangle.
    divisions = min(140, int(np.sqrt(budget/(4*24))))
    while divisions >= 2:
        simple = cluster(mesh, divisions)
        if not simple.GetNumberOfPolys():
            break
        data = geo.packed(simple)
        size = sum(map(len, data))
        if size <= budget:
            return data, True
        divisions = int(divisions*.95*np.sqrt(budget/size))
    # Never turn an unrepresentable surface into a completely empty stock.
    return None, False

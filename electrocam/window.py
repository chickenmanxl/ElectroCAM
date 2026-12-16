"""World-aligned tool window with persistent sparse edits to stock."""
import math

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
        self.grid.lower = self.offset + anchor
        self.baseline = self.read(self.grid)
        mask = (self.grid.voxelize(self.meshes["mask"], allow_empty=True)
                if "mask" in self.meshes else np.zeros(self.grid.shape, bool))
        return self.baseline.copy(), mask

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


def display_mesh(mesh):
    """Bound the browser preview cost. The downloadable STL stays at full pitch."""
    if mesh.GetNumberOfPolys() < 240_000:
        return mesh
    import vtk
    simple = vtk.vtkQuadricClustering()
    simple.SetInputData(mesh)
    size = np.ptp(geo.bounds(mesh), axis=0)
    simple.SetNumberOfDivisions(*np.maximum(2, np.ceil(140*size/size.max()).astype(int)))
    simple.AutoAdjustNumberOfDivisionsOff()
    simple.Update()
    return simple.GetOutput() if simple.GetOutput().GetNumberOfPolys() else mesh

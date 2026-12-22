"""Finite-volume resistor network for a constant-conductivity electrolyte."""
from dataclasses import dataclass
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator
from scipy import ndimage, sparse
from scipy.sparse.linalg import cg
from threadpoolctl import threadpool_limits

from . import compute

FARADAY = 96485.33212


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    start: tuple[float, float, float] = (-3.5, -1.5, 1.2)
    dialect: Literal["native", "mill"] = "native"
    edge_side: Literal["off", "inside", "outside", "wall_left", "wall_right", "left", "right"] = "off"
    tip_diameter: float | None = Field(None, gt=0, le=10000)
    side_overcut: float | None = Field(None, ge=0, le=10000)
    slot_width: float | None = Field(None, gt=0, le=30000)
    variable_overcut: bool = False
    auto_z: bool = False
    through_cut: bool = False
    initial_z_lift: float | None = Field(None, gt=0, le=10000)
    correction_limit: float = Field(.25, gt=0, le=100)
    wall_depth: float | None = Field(None, gt=0, le=10000)
    power_z: float | None = None
    retract_z: float | None = None
    dwell_ms: bool = False
    power_dwell: bool = False
    example_tool: Literal["cylinder", "stepped"] = "cylinder"
    segment_length: float | None = Field(None, ge=.001, le=100000)
    film_spread: float | None = Field(None, ge=0, le=100000)
    threads: int = Field(0, ge=0, le=64)
    pitch: float = Field(.25, ge=.001, le=50)
    scope: Literal["full", "window"] = "full"
    margin: float = Field(1.5, gt=0, le=1000)
    target: float = Field(.8, gt=0)
    minimum: float = Field(.35, gt=0)
    max_feed: float = Field(24, ge=.0001, le=100000)
    rapid: float = Field(300, gt=0)
    voltage: float = Field(12, gt=0, le=1000)
    conductivity: float = Field(15, gt=0, le=10000)
    anode_r: float = Field(8, ge=0, le=1e5)
    cathode_r: float = Field(5, ge=0, le=1e5)
    film_r: float = Field(3, ge=0, le=1e5)
    threshold: float = Field(1, ge=0)
    efficiency: float = Field(.85, gt=0, le=1)
    mass: float = Field(55.845, gt=0)
    charge: int = Field(2, ge=1, le=20)
    density: float = Field(7.87, gt=0)
    domain: Literal["bath", "jet", "film"] = "bath"
    radius: float = Field(2.2, gt=0)
    thickness: float = Field(.75, gt=0)

    @model_validator(mode="after")
    def check_gap(self):
        if self.variable_overcut and self.edge_side == "off":
            raise ValueError("Variable overcut requires a nominal edge and a cut side")
        if self.through_cut and not self.auto_z:
            raise ValueError("Through cut requires automatic Z")
        if self.auto_z and self.dialect != "mill":
            raise ValueError("Automatic Z requires milling input")
        if self.initial_z_lift is not None and (not self.auto_z or self.initial_z_lift < self.minimum):
            raise ValueError("Initial Z lift requires automatic Z and must be at least the minimum gap")
        if self.edge_side != "off":
            if self.dialect != "mill" or self.tip_diameter is None:
                raise ValueError("Edge offsets require milling input and a round active tip diameter")
            if self.variable_overcut and self.slot_width is None and self.side_overcut is None:
                self.side_overcut = 0.
            if (self.side_overcut is None) == (self.slot_width is None):
                raise ValueError("Enter either radial overcut or a measured test-slot width")
            if self.slot_width is not None and self.slot_width < self.tip_diameter:
                raise ValueError("Test slot must be at least as wide as the active tip")
        if self.minimum < self.pitch or self.target <= self.minimum:
            raise ValueError("Use pitch ≤ minimum gap < target gap")
        if self.scope == "window" and self.margin < self.target:
            raise ValueError("Window margin must be at least the target gap")
        return self

    @property
    def film_radius(self):
        return self.radius + (self.radius if self.film_spread is None else self.film_spread)

    @property
    def mm3_per_coulomb(self):
        return 1000*self.efficiency*self.mass/(self.density*self.charge*FARADAY)


@dataclass
class FieldSolution:
    potential: np.ndarray
    rate: np.ndarray  # fraction of a voxel lost per second, summed over faces
    amps: float
    peak: float  # A/cm²
    cells: int
    residual: float
    iterations: int = 0
    threads: int = 1
    dissolving: np.ndarray | None = None


def electrolyte(grid, stock, tool, blocked, pos, cfg):
    free = ~(stock | tool | blocked)
    if cfg.domain == "bath":
        return free
    z = np.flatnonzero(stock.any(axis=(0, 1)))
    if not z.size:
        return np.zeros_like(stock)
    p = grid.pitch
    # Film can reach only so far above/below the stock. For a jet, retain
    # a halo of one film thickness around its footprint so the nearest stock
    # may still lie outside the wetted area (e.g. beside a vertical wall).
    reach = int(min(max(stock.shape), np.ceil(cfg.thickness/p)))
    slab = slice(max(0, z[0]-reach), z[-1]+reach+1)
    if cfg.domain == "film":
        wet = np.zeros_like(stock)
        wet[:, :, slab] = ndimage.distance_transform_edt(~stock[:, :, slab])*p <= cfg.thickness
        return free & wet
    x, y = [grid.origin[i]+np.arange(grid.shape[i])*p-pos[i] for i in (0, 1)]
    r2 = x[:, None]**2 + y[None, :]**2
    wet = free & (r2 <= cfg.radius**2)[:, :, None]
    if cfg.film_spread == 0:
        return wet
    rim = (r2 <= cfg.film_radius**2) & (r2 > cfg.radius**2)
    if not rim.any():
        return wet

    def expand(indices):
        return slice(max(0, indices[0]-reach), indices[-1]+reach+1)

    xy = tuple(expand(np.flatnonzero(rim.any(axis=i))) for i in (1, 0))
    region = (*xy, slab)
    if stock[region].any():
        film = ndimage.distance_transform_edt(~stock[region])*p <= cfg.thickness
        wet[region] |= free[region] & film & rim[xy][:, :, None]
    return wet


def solve(stock, tool, wet, cfg, previous=None):
    # Drop isolated pockets and regions touching only one electrode.
    labels, count = ndimage.label(wet)
    def contacts(electrode):
        return np.bincount(labels[ndimage.binary_dilation(electrode)], minlength=count+1) > 0
    keep = contacts(stock) & contacts(tool)
    keep[0] = False
    active = keep[labels]
    n = int(active.sum())
    if not n:
        raise ValueError("No connected electrolyte between electrodes. Check gap, masks and wetting.")
    ids = np.full(stock.shape, -1, np.int32)
    ids[active] = np.arange(n)
    flat = np.flatnonzero(active)
    # Stock is C-contiguous in the simulator. Use flat strides even for sliced test inputs.
    strides = (stock.shape[1]*stock.shape[2], stock.shape[2], 1)
    adj = np.full((n, 6), n, np.int32) if compute.kernel else None
    edges, anode, cathode, faces = [], [], [], []
    for axis, stride in enumerate(strides):
        coord = flat//stride % stock.shape[axis]
        for sign in (-1, 1):
            i = np.flatnonzero(coord != (0 if sign == -1 else stock.shape[axis]-1))
            nbr = flat[i] + sign*stride
            other = ids.ravel()[nbr]
            if adj is not None:
                adj[i, 2*axis + (sign == 1)] = np.where(other >= 0, other, n)
            elif sign == 1:
                inside = other >= 0
                edges.append((i[inside], other[inside]))
            a = stock.ravel()[nbr]
            anode.append(i[a])
            faces.append(nbr[a])
            cathode.append(i[tool.ravel()[nbr]])
    a, c, face = map(np.concatenate, (anode, cathode, faces))
    # Divide by bulk conductance k*h. Interface is a half-cell plus area-specific R.
    h = cfg.pitch*1e-3
    ga = 1/(.5 + cfg.conductivity*(cfg.anode_r + cfg.film_r)*1e-6/h)
    gc = 1/(.5 + cfg.conductivity*cfg.cathode_r*1e-6/h)
    source = np.bincount(a, minlength=n)*ga
    boundary = source + np.bincount(c, minlength=n)*gc
    rhs = source*cfg.voltage
    guess = previous[active] if previous is not None else np.full(n, cfg.voltage/2)
    tol, maxiter = 1e-9, 1500
    if adj is not None:
        diag = boundary + (adj < n).sum(axis=1)
        phi, iterations, residual, threads = compute.accelerated(
            adj, diag, rhs, guess, cfg.threads, maxiter, tol)
        status = iterations < 0
    else:
        rows, cols = (np.concatenate(seq) for seq in zip(*edges))
        A = sparse.csr_matrix((-np.ones(len(rows)), (rows, cols)), shape=(n, n))
        A += A.T
        diag = boundary - np.asarray(A.sum(axis=1)).ravel()
        A.setdiag(diag)
        threads, iterations = 1, 0

        def count_iteration(_):
            nonlocal iterations
            iterations += 1

        with threadpool_limits(limits=1, user_api="blas"):
            phi, status = cg(A, rhs, x0=guess, M=sparse.diags(1/diag, format="csr"),
                             rtol=tol, maxiter=maxiter, callback=count_iteration)
            residual = np.linalg.norm(A@phi-rhs)/np.linalg.norm(rhs)
    ja = np.maximum(0., cfg.voltage-phi[a])*ga*cfg.conductivity/h
    amps = ja.sum()*h*h
    sink = phi[c].sum()*gc*cfg.conductivity*h
    if status or not np.isfinite(residual) or residual > 2e-9 or abs(sink-amps) > 1e-4*amps:
        raise ValueError("Potential solve failed convergence or current balance check")
    potential = np.zeros(stock.shape)
    potential[active] = phi
    # Below the passivation threshold, current flows but does not dissolve metal.
    current = np.where(ja >= cfg.threshold*1e4, ja*h*h, 0)
    rate = np.bincount(face, weights=current, minlength=stock.size).reshape(stock.shape)
    rate *= cfg.mm3_per_coulomb / cfg.pitch**3
    return FieldSolution(potential, rate, float(amps), float(ja.max()/1e4), n, float(residual),
                         iterations, threads, np.flatnonzero(rate))


def erode(fill, rate, duration, mask=None, active=None):
    """Touch only dissolving cells and immediate neighbors receiving spill."""
    if active is None:
        active = np.flatnonzero(rate)
    if not len(active):
        return duration
    rates = rate.flat[active]
    dt = min(duration, .3/float(rates.max()))
    original = fill.flat[active]
    trial = original-rates*dt
    depleted = active[trial < 0]
    trial[trial < 1e-12] = 0.
    fill.flat[active] = trial
    if not len(depleted):
        return dt
    # Keep a small undo log for a failed redistribution. Reverse order
    # handles cells shared by more than one depleted face.
    undo = []
    for index in depleted:
        xyz = np.unravel_index(index, fill.shape)
        adj = xyz + NEIGHBORS
        adj = adj[np.all((adj >= 0) & (adj < fill.shape), axis=1)]
        if mask is not None:
            adj = adj[~mask[tuple(adj.T)]]
        neighbors = tuple(adj.T)
        capacity = fill[neighbors]
        total = capacity.sum()
        spill = rate[xyz]*dt-original[np.searchsorted(active, index)]
        if total < spill:
            for coords, before in reversed(undo):
                fill[coords] = before
            dt = float(np.min(original/rates))
            trial = original-rates*dt
            trial[trial < 1e-12] = 0.
            fill.flat[active] = trial
            break
        undo.append((neighbors, capacity))
        after = capacity-capacity*(spill/total)
        after[after < 1e-12] = 0.
        fill[neighbors] = after
    return dt


NEIGHBORS = np.vstack((np.eye(3, dtype=int), -np.eye(3, dtype=int)))

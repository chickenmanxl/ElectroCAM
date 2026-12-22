"""Planar nominal-wall compensation on the already linearized milling path."""
from dataclasses import replace
import math

import numpy as np
from shapely.geometry import LineString, Polygon

from .gcode import Move

EPS = 1e-8
MAX_MOVES = 10_000


def _join(point, before, after, side, radius, tolerance):
    """Intersect inside tangents. Approximate an outside arc from the safe side."""
    cosine = float(np.clip(before @ after, -1., 1.))
    sine = before[0]*after[1] - before[1]*after[0]
    if cosine < -1 + 1e-10:
        raise ValueError("Edge reverses direction. Remove overlapping passes.")
    n1 = side * np.array([-before[1], before[0]])
    n2 = side * np.array([-after[1], after[0]])
    # Internal corner or sufficiently small turn between arc chords.
    if side*sine >= 0 or radius*(math.sqrt(2/(1+cosine))-1) <= tolerance:
        return [point + radius*(n1+n2)/(1+cosine)]
    angle = math.atan2(sine, cosine)
    max_step = min(math.pi/8, 2*math.acos(radius/(radius+tolerance)))
    count = math.ceil(abs(angle)/max_step)
    if count > MAX_MOVES:
        raise ValueError("Corner requires too many segments. Check diameter and units.")
    step = angle/count
    r = radius/math.cos(step/2)
    start = math.atan2(n1[1], n1[0])
    result = [point + radius*n1]
    for k in range(count):
        a = start+(k+.5)*step
        result.append(point+r*np.array([math.cos(a), math.sin(a)]))
    return [*result, point + radius*n2]


def cut_side(xy, selection):
    if selection in ("inside", "outside"):
        return 1 if Polygon(xy).exterior.is_ccw == (selection == "inside") else -1
    # Positive displaces the tool to the left. The wall is on its opposite
    # side. Preserve the historical tool-side keys for saved jobs and clients.
    return {"wall_left": -1, "wall_right": 1, "left": 1, "right": -1}[selection]


def offset(xy, selection, radius, pitch):
    """Return the first XY and (source segment index, end XY) pairs in travel order."""
    xy = np.asarray(xy, float).copy()
    closed = np.linalg.norm(xy[0]-xy[-1]) < EPS
    if closed:
        xy[-1] = xy[0]
    elif selection in ("inside", "outside"):
        raise ValueError("Inside/outside requires a closed contour. Disable lead-ins, "
                         "overlap and ramps, or choose left/right for an open edge.")
    edge = LineString(xy)
    if not edge.is_simple or (closed and (len(xy) < 4 or not Polygon(xy).is_valid)):
        raise ValueError("Edge crosses or overlaps itself. Post one simple contour per pass.")
    side = cut_side(xy, selection)
    delta = np.diff(xy, axis=0)
    lengths = np.linalg.norm(delta, axis=1)
    if np.any(lengths < EPS):
        raise ValueError("Degenerate contour segment")
    directions = delta/lengths[:, None]
    normals = side*np.column_stack((-directions[:, 1], directions[:, 0]))
    tolerance = min(.01, pitch/20)
    joins = []
    total = 0
    for i, point in enumerate(xy[:-1]):
        if i == 0 and not closed:
            join = [point+radius*normals[0]]
        else:
            join = _join(point, directions[i-1], directions[i], side, radius, tolerance)
        total += len(join)
        if total > MAX_MOVES:
            raise ValueError("Too many compensated contour segments")
        joins.append(join)
    joins.append(joins[0] if closed else [xy[-1] + radius*normals[-1]])
    first = joins[0][-1]
    segments = []
    for i, direction in enumerate(directions):
        # A local inversion means the tool is too large for a corner or neck.
        if (joins[i+1][0]-joins[i][-1]) @ direction <= EPS:
            raise ValueError("Offset collapses an edge. Reduce the effective diameter "
                             "or simplify small facets and tight corners.")
        segments.extend((i, p) for p in joins[i+1])
    curve = LineString([first, *(p for _, p in segments)])
    if not curve.is_simple or curve.distance(edge) < radius-EPS:
        raise ValueError("Offset crosses itself or violates clearance to another part of the edge.")
    if closed:
        original, shifted = Polygon(xy), Polygon(curve)
        inner = (side == 1) == original.exterior.is_ccw
        if not shifted.is_valid or not (original.contains(shifted) if inner else shifted.contains(original)):
            raise ValueError("Offset produces an invalid outline or changes the cut side.")
    return first, segments


def compensate(moves, cfg):
    """Keep Z moves vertical and transfer the entry, retract and dwell XY together."""
    radius = cfg.tip_diameter/2
    overcut = (cfg.slot_width/2-radius if cfg.slot_width is not None else cfg.side_overcut)
    distance = radius + overcut
    points = np.array([cfg.start, *(m.end for m in moves)])
    xy_motion = np.linalg.norm(np.diff(points[:, :2], axis=0), axis=1) > EPS
    # Every contiguous vertical stack represents one XY position. Two depth
    # passes sharing a stack must agree on its compensated XY.
    stack = np.r_[0, np.cumsum(xy_motion)]
    active = xy_motion & np.array([m.powered for m in moves])
    assigned, cuts, edges = {}, {}, []
    count = 0

    def assign(index, point):
        key = stack[index]
        if key in assigned and np.linalg.norm(assigned[key]-point) > EPS:
            raise ValueError("Adjacent passes need different offsets. Add a separate "
                             "rapid positioning move between contours.")
        assigned[key] = point

    i = 0
    while i < len(moves):
        if not active[i]:
            i += 1
            continue
        j = i
        while j < len(moves) and active[j]:
            if abs(points[j+1, 2]-points[j, 2]) > EPS:
                raise ValueError(f"Line {moves[j].line}: Edge compensation requires constant-Z "
                                 "XY passes. Separate plunges and disable ramps or helices.")
            j += 1
        try:
            first, segments = offset(points[i:j+1, :2], cfg.edge_side, distance, cfg.pitch)
            assign(i, first)
            assign(j, segments[-1][1])
        except ValueError as error:
            raise ValueError(f"Line {moves[i].line}: {error}") from error
        count += len(segments)
        if count > MAX_MOVES:
            raise ValueError("Too many compensated segments. Split the file.")
        edges.append(points[i:j+1].tolist())
        cuts[i] = (j, segments)
        i = j
    if not edges:
        raise ValueError("No powered XY contour. Check spindle commands and the power height.")

    result = []
    if 0 in assigned:
        # Preserve the real machine start, even if the CAM file began with a
        # zero-length G0 at the nominal edge and the parser discarded it.
        if cfg.start[2] <= edges[0][0][2]+EPS:
            raise ValueError("Start above the first edge or provide an explicit XY rapid approach.")
        result.append(Move(moves[0].line, np.r_[assigned[0], cfg.start[2]], "G0", 0, False))
    i = 0
    while i < len(moves):
        if i in cuts:
            j, segments = cuts[i]
            for k, xy in segments:
                src = moves[i+k]
                result.append(replace(src, end=np.r_[xy, src.end[2]]))
            i = j
            continue
        move = moves[i]
        target = move.end.copy()
        if stack[i+1] in assigned:
            target[:2] = assigned[stack[i+1]]
        elif move.powered:
            raise ValueError(f"Line {move.line}: Isolated powered plunge or dwell has no edge.")
        previous = result[-1].end if result else points[0]
        # The pilot offset can place an XY approach exactly at the start.
        # Retain its source block so the revised offset can move it again.
        keep_link = cfg.variable_overcut and xy_motion[i] and not move.powered
        if move.mode == "G4" or keep_link or not np.array_equal(previous, target):
            result.append(replace(move, end=target, xy_link=bool(keep_link)))
        i += 1
    if len(result) > MAX_MOVES:
        raise ValueError("More than 10,000 blocks after edge compensation")
    return result, edges, dict(side=cfg.edge_side, radius=radius, overcut=overcut,
                               distance=distance, contours=len(edges), added_approach=0 in assigned)

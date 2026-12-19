"""Strict motion reader. All internal lengths are mm and times are seconds."""
from dataclasses import dataclass
import math
import re

import numpy as np


@dataclass
class Move:
    line: int
    end: np.ndarray
    mode: str
    feed: float
    powered: bool
    seconds: float = 0.0
    command: str = ""
    xy_link: bool = False  # unpowered XY link before contour offset


WORD = re.compile(r"([A-Z])\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))")


def arc(a, b, w, scale, clockwise, pitch):
    if "R" in w and ("I" in w or "J" in w):
        raise ValueError("Use either R or incremental I/J for arcs")
    chord = b[:2] - a[:2]
    d = np.linalg.norm(chord)
    if "R" in w:
        r = w["R"] * scale
        if not d or abs(r) < d / 2:
            raise ValueError("Impossible arc radius")
        normal = np.array([-chord[1], chord[0]]) / d
        sign = -1 if clockwise != (r < 0) else 1
        center = a[:2] + chord / 2 + sign * normal * math.sqrt(r*r - d*d/4)
    else:
        center = a[:2] + scale * np.array([w.get("I", 0), w.get("J", 0)])
    u, v = a[:2] - center, b[:2] - center
    r = np.linalg.norm(u)
    if not r or abs(np.linalg.norm(v) - r) > min(0.01, pitch/10):
        raise ValueError("Inconsistent arc center")
    start = math.atan2(u[1], u[0])
    sign = -1 if clockwise else 1
    angle = sign * ((sign * (math.atan2(v[1], v[0]) - start)) % math.tau or math.tau)
    n = math.ceil(abs(angle) / min(math.pi/12, math.sqrt(0.4*pitch/r)))
    if n > 10000:
        raise ValueError("Arc too large")
    for i in range(1, n):
        t = start + angle*i/n
        yield np.r_[center + r*np.array([math.cos(t), math.sin(t)]), a[2]+(b[2]-a[2])*i/n]
    yield b


PLANES = {17: (0, 1, 2), 18: (2, 0, 1), 19: (1, 2, 0)}


def circular(a, b, words, scale, mode, pitch, plane):
    # Orient the plane so the positive third axis faces the observer.
    axes = list(PLANES[plane])
    u, v, normal = ("IJK"[i] for i in axes)
    if normal in words:
        raise ValueError(f"{normal} is outside arc plane G{plane}")
    params = {key: words[src] for key, src in (("I", u), ("J", v), ("R", "R"))
              if src in words}
    inverse = np.argsort(axes)
    for p in arc(a[axes], b[axes], params, scale, mode == 2, pitch):
        yield p[inverse]


def split_at_height(pos, end, height):
    """Give both the simulator and the post the exact power boundary."""
    if height is not None and min(pos[2], end[2]) < height < max(pos[2], end[2]):
        cut = pos + (end-pos)*((height-pos[2])/(end[2]-pos[2]))
        cut[2] = height
        yield cut
    yield end


def parse(code, start, pitch, *, milling=None, report=None):
    """Read the strict ECM dialect or a single-setup, single-tool milling file."""
    pos = np.array(start, float)
    scale, absolute, mode, feed = 1., True, None, None
    moves, ended = [], False
    mill = milling is not None
    lines = [re.sub(r"\([^()]*\)", " ", s.upper()).split(";")[0].strip()
             for s in code.lstrip("\ufeff").splitlines()]
    explicit = any(k == "M" and float(v) in (3, 4, 5)
                   for s in lines for k, v in WORD.findall(s))
    on = not explicit
    rpm, tool, wcs, program, plane = None, None, None, None, 17
    used, dropped, replacements = set(), set(), []
    power_z = milling.power_z if mill else None
    for line, s in enumerate(lines, 1):
        if not s or s == "%":
            continue
        try:
            if ended or WORD.sub("", s).strip():
                raise ValueError("Unexpected text or content after program end")
            w, groups, misc = {}, set(), []
            dwell, retract = False, None
            for k, raw in WORD.findall(s):
                x = float(raw)
                if abs(x) > 1e7:
                    raise ValueError("Word out of range")
                if k == "G":
                    if x in (0, 1, 2, 3, 4):
                        group = "motion"
                        if x == 4:
                            dwell = True
                        else:
                            mode = int(x)
                    elif x in (20, 21):
                        group, scale = "units", (25.4 if x == 20 else 1.)
                        used.add("inch" if x == 20 else "mm")
                    elif x in (90, 91):
                        group, absolute = "distance", x == 90
                    elif x == 17 or (mill and x in (18, 19)):
                        group, plane = "plane", int(x)
                    elif x in (94, 91.1):
                        group = str(x)
                    elif mill and x in (40, 49, 80):
                        group = f"G{int(x)}"
                        dropped.add(group)
                        if x == 80:
                            if "motion" in groups:
                                raise ValueError("Conflicting G80 and motion")
                            mode = None
                            group = "motion"
                    elif mill and x in (54, 55, 56, 57, 58, 59):
                        group = "work offset"
                        if (wcs is not None and x != wcs) or (moves and wcs is None and x != 54):
                            raise ValueError("Multiple work offsets. Post one setup per file.")
                        wcs = int(x)
                    elif mill and x in (28, 53):
                        group, retract = "machine retract", int(x)
                    elif mill and x in (41, 42, 43, 43.1, 44):
                        raise ValueError(f"G{raw} compensation requires a machine tool table. "
                                         "Post a compensated tool-center path with no length offsets.")
                    else:
                        raise ValueError(f"Unsupported G{raw}")
                    if group in groups:
                        raise ValueError("Conflicting G words")
                    groups.add(group)
                elif k == "M":
                    allowed = (2, 3, 4, 5, 30, 6, 7, 8, 9) if mill else (2, 3, 4, 5, 30)
                    if x not in allowed or x in misc or (misc and not mill):
                        raise ValueError(f"Unsupported or duplicate M{raw}")
                    misc.append(int(x))
                elif k in ("NXYZFIJKRPSTO" if mill else "NXYZFIJRPS") and k not in w:
                    w[k] = x
                else:
                    raise ValueError(f"Unsupported or duplicate {k}")
            if "O" in w:
                if program is not None or moves or not w["O"].is_integer() or set(w)-{"N","O"} or groups or misc:
                    raise ValueError("Expected one standalone program number before motion")
                program = int(w["O"])
                continue
            if "F" in w:
                feed = scale*w["F"]
                if feed < 0.0001:
                    raise ValueError("Expected positive F >= 0.0001 mm/min")
            motion = bool(set(w) & set("XYZIJKR"))
            spindle = [m for m in misc if m in (3, 4, 5)]
            stop = [m for m in misc if m in (2, 30)]
            if len(spindle) > 1 or len(stop) > 1:
                raise ValueError("Conflicting M commands")
            if "T" in w:
                if not w["T"].is_integer() or w["T"] < 0:
                    raise ValueError("Invalid tool number")
                if tool != w["T"] and (tool is not None or any(m.mode != "G0" for m in moves)):
                    raise ValueError("Multiple tools. Split the program by tool.")
                tool = int(w["T"])
            if 6 in misc and (tool is None or any(m.mode != "G0" for m in moves) or motion or dwell):
                raise ValueError("Only an initial tool call with a single T number is supported")
            if "S" in w:
                if w["S"] < 0 or (not mill and spindle not in ([3], [4])):
                    raise ValueError("Expected nonnegative spindle speed with M3/M4")
                rpm = w["S"]
                dropped.add("S")
            if (stop or (spindle and not (mill and mode == 0))) and (motion or dwell):
                raise ValueError("Place spindle and program-end commands on their own lines")
            if spindle:
                on = spindle[0] in (3, 4)
            ended = bool(stop)
            if mill:
                dropped.update(f"M{m}" for m in misc)
            elif misc:
                cmd = f"M{misc[0]}" + (f" S{w['S']:.8f}" if "S" in w else "")
                moves.append(Move(line, pos.copy(), "cmd", 0, False, command=cmd))
            if retract is not None:
                # G28/G53 have machine-specific destinations. Only substitute a
                # pure Z retract when the operator explicitly supplied work Z.
                valid = (set(w)-{"N"} == {"Z"} and not misc and
                         ((retract == 28 and not absolute and w["Z"] == 0 and
                           groups <= {"machine retract", "distance"}) or
                          (retract == 53 and absolute and mode == 0 and
                           groups <= {"machine retract", "distance", "motion"} and
                           "motion" in groups)))
                if not valid or milling.retract_z is None:
                    raise ValueError(f"G{retract} uses machine coordinates. Repost with Safe Retracts "
                                     "set to Clearance Height, or explicitly replace supported Z-only retracts.")
                end = pos.copy()
                end[2] = max(pos[2], milling.retract_z)
                replacements.append(line)
                if end[2] != pos[2]:
                    moves.append(Move(line, end, "G0", 0, False))
                pos = end
            elif dwell:
                seconds = w.get("P", 0) / (1000 if mill and milling.dwell_ms else 1)
                if motion or not 0 < seconds <= 3600:
                    raise ValueError("Use G4 P with a duration up to 3600 seconds")
                active = on and (not mill or (milling.power_dwell and rpm != 0))
                moves.append(Move(line, pos.copy(), "G4", 0, active and
                                  (power_z is None or pos[2] <= power_z), seconds))
            elif "P" in w:
                raise ValueError("P requires G4")
            elif motion:
                if mode is None or (mode and feed is None):
                    raise ValueError("Specify motion mode and feed before cutting")
                if mode == 0 and explicit and on and not mill:
                    raise ValueError("Switch power off with M5 before rapid travel")
                if mode < 2 and set(w) & set("IJKR"):
                    raise ValueError("Unexpected arc parameters")
                end = pos.copy()
                for j, key in enumerate("XYZ"):
                    if key in w:
                        end[j] = w[key]*scale + (0 if absolute else pos[j])
                points = circular(pos, end, w, scale, mode, pitch, plane) if mode >= 2 else [end]
                for point in points:
                    for p in split_at_height(pos, point, power_z if mode else None):
                        if not np.array_equal(pos, p):
                            active = on and mode != 0 and (not mill or rpm != 0)
                            if power_z is not None:
                                active = active and max(pos[2], p[2]) <= power_z
                            moves.append(Move(line, p, "G1" if mode else "G0",
                                              feed if mode else 0, active))
                        pos = p
            if len(moves) > 10000:
                raise ValueError("Limit of 10,000 input blocks after interpolation")
        except ValueError as error:
            raise ValueError(f"Line {line}: {error}") from error
    if not any(m.mode != "cmd" for m in moves):
        raise ValueError("No motion or dwell in program")
    if report is not None:
        report.update(tool=tool, wcs=wcs, explicit=explicit, units=sorted(used) or ["mm (default)"],
                      ignored=sorted(dropped) if mill else [], retracts=replacements,
                      powered=sum(m.powered for m in moves),
                      travel=sum(not m.powered and m.mode != "cmd" for m in moves))
    return moves

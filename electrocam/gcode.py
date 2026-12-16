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


def parse(code, start, pitch):
    pos = np.array(start, float)
    scale, absolute, mode, feed = 1., True, None, None
    moves, ended = [], False
    lines = [re.sub(r"\([^()]*\)", "", s.upper()).split(";")[0].strip()
             for s in code.splitlines()]
    explicit = any(re.search(r"M\s*0*[345](?![\d.])", s) for s in lines)
    on = not explicit
    for line, s in enumerate(lines, 1):
        if not s or s == "%":
            continue
        try:
            if ended or WORD.sub("", s).strip():
                raise ValueError("Unexpected text or content after program end")
            w, groups = {}, set()
            dwell, control = False, None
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
                    elif x in (90, 91):
                        group, absolute = "distance", x == 90
                    elif x in (17, 94, 91.1):
                        group = str(x)
                    else:
                        raise ValueError(f"Unsupported G{raw}")
                    if group in groups:
                        raise ValueError("Conflicting G words")
                    groups.add(group)
                elif k == "M":
                    if control or x not in (2, 3, 4, 5, 30):
                        raise ValueError("Unsupported or duplicate M word")
                    control = int(x)
                elif k in "NXYZFIJRPS" and k not in w:
                    w[k] = x
                else:
                    raise ValueError(f"Unsupported or duplicate {k}")
            if "F" in w:
                feed = scale*w["F"]
                if feed < 0.0001:
                    raise ValueError("Expected positive F >= 0.0001 mm/min")
            if "S" in w and (control not in (3, 4) or w["S"] < 0):
                raise ValueError("Only M3/M4 with nonnegative S supported")
            motion = bool(set(w) & set("XYZIJR"))
            if control is not None:
                if motion or dwell:
                    raise ValueError("Place M commands on their own lines")
                on = control in (3, 4)
                ended = control in (2, 30)
                cmd = f"M{control}" + (f" S{w['S']:.8f}" if "S" in w else "")
                moves.append(Move(line, pos.copy(), "cmd", 0, False, command=cmd))
            if dwell:
                if motion or not 0 < w.get("P", 0) <= 3600:
                    raise ValueError("Use G4 P<seconds> up to 3600")
                moves.append(Move(line, pos.copy(), "G4", 0, on, w["P"]))
            elif "P" in w:
                raise ValueError("P requires G4")
            elif motion:
                if mode is None or (mode and feed is None):
                    raise ValueError("Specify motion mode and feed before cutting")
                if mode == 0 and explicit and on:
                    raise ValueError("Switch power off with M5 before rapid travel")
                if mode < 2 and set(w) & set("IJR"):
                    raise ValueError("Unexpected arc parameters")
                end = pos.copy()
                for j, key in enumerate("XYZ"):
                    if key in w:
                        end[j] = w[key]*scale + (0 if absolute else pos[j])
                points = arc(pos, end, w, scale, mode == 2, pitch) if mode >= 2 else [end]
                for p in points:
                    if not np.array_equal(pos, p):
                        moves.append(Move(line, p, "G1" if mode else "G0",
                                          feed if mode else 0, on and mode != 0))
                    pos = p
            if len(moves) > 10000:
                raise ValueError("Limit of 10,000 input blocks after interpolation")
        except ValueError as error:
            raise ValueError(f"Line {line}: {error}") from error
    if not any(m.mode != "cmd" for m in moves):
        raise ValueError("No motion or dwell in program")
    return moves

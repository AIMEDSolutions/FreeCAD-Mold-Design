# SPDX-License-Identifier: LGPL-2.1-or-later
# Copyright (c) 2026 Zaki ur Rahman

"""Standard hardware tables (metric) and catalogue loading."""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# M: pitch, head dia, head height, hex, clearance hole, counterbore dia, tap drill   (socket head cap screw ISO 4762)
SCREW = {
    5: (0.8, 8.5, 5, 4, 5.5, 10, 4.2), 6: (1.0, 10, 6, 5, 6.6, 11, 5.0),
    8: (1.25, 13, 8, 6, 9, 15, 6.8), 10: (1.5, 16, 10, 8, 11, 18, 8.5),
    12: (1.75, 18, 12, 10, 13.5, 20, 10.2), 14: (2.0, 21, 14, 12, 15.5, 24, 12.0),
    16: (2.0, 24, 16, 14, 17.5, 26, 14.0), 20: (2.5, 30, 20, 17, 22, 33, 17.5),
    24: (3.0, 36, 24, 19, 26, 40, 21.0),
}
PITCH = {m: v[0] for m, v in SCREW.items()}
PITCH.update({30: 3.5, 36: 4.0, 42: 4.5, 48: 5.0})
TAP = {m: v[6] for m, v in SCREW.items()}
TAP.update({30: 26.5, 36: 32.0, 42: 37.5, 48: 43.0})
SCREW_L = [10, 12, 16, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 80, 90, 100, 110, 120, 130, 140, 150,
           160, 180, 200, 220, 240, 260, 280, 300, 320, 340, 360, 380, 400]
# ejector pin d: head dia, head height
EJECTOR_STD = {
    "JIS": {1: (4, 4), 1.5: (4, 4), 2: (5, 4), 2.5: (6, 4), 3: (6, 4), 3.5: (7, 4), 4: (8, 6), 4.5: (8, 6), 5: (9, 6),
            5.5: (10, 6), 6: (10, 6), 7: (11, 6), 8: (13, 8), 10: (15, 8), 12: (17, 8), 14: (19, 8), 15: (19, 8),
            16: (21, 8), 18: (23, 8), 20: (25, 8)},
    "DIN": {2: (4, 2), 2.5: (5, 2), 3: (6, 3), 3.5: (7, 3), 4: (8, 3), 5: (10, 3), 6: (12, 5), 8: (14, 5),
            10: (16, 5), 12: (18, 7), 14: (22, 7), 16: (22, 7), 20: (26, 8)},
}
EJECTOR_LABEL = {"JIS": "JIS (straight, 4/6/8 mm head)", "DIN": "DIN 1530 / ISO 6751", "OWN": "Own head size"}
EJECTOR_L = {"JIS": [100, 150, 200, 250, 300, 400, 500, 600], "DIN": [100, 125, 160, 200, 250, 315, 400, 500, 630, 800]}
DOWEL = [4, 5, 6, 8, 10, 12, 16, 20]
PILLAR = {25: 8, 30: 8, 35: 10, 40: 10, 50: 12, 60: 12, 80: 16}   # dia: screw M

HEAD_GAP = 1.0       # screw head sits this far below the plate face
DRILL_EXTRA = (0.5, 0.25)   # drill runs this many diameters past the screw tip; the second only in thin plates


def catalogs():
    out = {}
    d = os.path.join(ROOT, "catalogs")
    for f in sorted(os.listdir(d)):
        if f.endswith(".json"):
            with open(os.path.join(d, f), encoding="utf-8") as h:
                c = json.load(h)
            out[c["vendor"]] = c
    return out


def drill_depth(m, tip, end):
    """Drill depth that keeps 2 mm of steel below the drill point, or None if the hole must go through."""
    for e in DRILL_EXTRA:
        if tip + e * m + 0.3 * TAP[m] <= end - 2 + 1e-6:
            return tip + e * m
    return None


def screw_length(m, grip, t):
    """Shortest standard length with >=1.5d of thread (>=1d in thin plates) that keeps the hole blind in t.
    If no standard length fits, a 5 mm step (screw cut down) is used; the last resort is a through hole."""
    blind = lambda L: drill_depth(m, L - grip, t) is not None
    steps = range(10, 401, 5)
    for k, lens in ((1.5, SCREW_L), (1.0, SCREW_L), (1.0, steps), (0.8, steps)):
        for L in lens:
            if L - grip >= k * m and blind(L):
                return L
    good = [L for L in SCREW_L if 0.8 * m <= L - grip <= t]
    if good:
        return good[-1]
    return next((L for L in SCREW_L if L - grip >= m), SCREW_L[-1])


def thread_name(m):
    p = PITCH[int(m)]
    return "M%dx%g" % (m, p)


def ejector_note(standard, L):
    """Which stock pin to order for this length."""
    ls = EJECTOR_L.get(standard)
    if not ls:
        return ""
    n = next((x for x in ls if x >= L - 1e-6), None)
    if n is None:
        return "custom length"
    return "%s stock L%d%s" % (standard, n, "" if abs(n - L) < 1e-6 else ", cut to length")

# SPDX-License-Identifier: LGPL-2.1-or-later
# Copyright (c) 2026 Zaki ur Rahman

"""Parametric objects: MoldBase controller, plates that cut themselves, and components (screws, pins...)."""
import hashlib
import json
import math

import FreeCAD as App
import Part

from . import std

V = App.Vector
EPS = 1e-4

PLATES = [  # key, label, colour
    ("top_clamp", "Top Clamp Plate", (0.85, 0.47, 0.42)),
    ("a", "A Plate", (0.53, 0.76, 0.42)),
    ("stripper", "Stripper Plate", (0.90, 0.66, 0.82)),
    ("b", "B Plate", (0.29, 0.49, 0.80)),
    ("support", "Support Plate", (0.95, 0.90, 0.70)),
    ("spacer_l", "Spacer Block Left", (0.85, 0.76, 0.22)),
    ("spacer_r", "Spacer Block Right", (0.66, 0.46, 0.27)),
    ("retainer", "Ejector Retainer Plate", (0.13, 0.55, 0.52)),
    ("ejector", "Ejector Plate", (0.60, 0.85, 0.92)),
    ("bottom_clamp", "Bottom Clamp Plate", (0.52, 0.35, 0.66)),
]
CUSTOM_COLORS = [(0.96, 0.62, 0.30), (0.40, 0.68, 0.72), (0.76, 0.40, 0.58), (0.70, 0.80, 0.30), (0.45, 0.45, 0.72),
                 (0.80, 0.68, 0.55)]
LOCKS = 1                    # raise when more has to be locked in existing files
PALETTE = 3                  # raise when the colours above change
FIXED, MOVING = "fixed", "moving"
FIXED_PLATES = ("top_clamp", "a")
SIDE_LABEL = {FIXED: "Fixed Side (Cavity)", MOVING: "Moving Side (Core)"}
PLATE_LABEL = {k: l for k, l, _ in PLATES}
PLATE_COLOR = {k: c for k, _, c in PLATES}
KIND_LABEL = {"screw": "Socket Head Screw", "guide_pin": "Guide Pin", "shoulder_bush": "Shoulder Guide Bush",
              "straight_bush": "Straight Guide Bush", "return_pin": "Return Pin", "ejector_pin": "Ejector Pin",
              "dowel": "Dowel Pin", "pillar": "Support Pillar", "ring": "Locating Ring", "sprue": "Sprue Bush"}
KIND_COLOR = {"screw": (0.24, 0.24, 0.28), "guide_pin": (0.62, 0.68, 0.76), "shoulder_bush": (0.80, 0.60, 0.25),
              "straight_bush": (0.70, 0.52, 0.22), "return_pin": (0.42, 0.62, 0.50), "ejector_pin": (0.90, 0.36, 0.30),
              "dowel": (0.50, 0.36, 0.30), "pillar": (0.48, 0.52, 0.58), "ring": (0.97, 0.78, 0.35),
              "sprue": (0.95, 0.55, 0.20)}



# ------------------------------------------------------------------ layout from the catalogue
def config(vendor="LKM", system="Side Gate", size="2525", typ="C", form="I", A=None, B=None, C=None, eyebolts=True,
           chamfer=5.0, pins_in="b", opening=0.0):
    return dict(vendor=vendor, system=system, size=size, type=typ, form=form, A=A, B=B, C=C, eyebolts=bool(eyebolts),
                chamfer=float(chamfer), pins_in=pins_in, opening=float(opening))


def layout(cfg):
    """dict plate key -> [x0,x1,y0,y1,z0,z1]; z=0 is the underside of the bottom clamp plate."""
    sysd = std.catalogs()[cfg["vendor"]]["systems"][cfg["system"]]
    s, t = sysd["sizes"][cfg["size"]], sysd["types"][cfg["type"]]
    W, L = s["W"], s["L"]
    pw = s["PW"] if cfg["form"] == "I" else W
    out, z = {}, 0.0

    def add(k, w, h, z0, xc=0.0):
        out[k] = [xc - w / 2.0, xc + w / 2.0, -L / 2.0, L / 2.0, z0, z0 + h]

    add("bottom_clamp", pw, s["clamp"], 0)
    z = s["clamp"]
    add("ejector", s["ejector_w"], s["ejector"], z)
    add("retainer", s["ejector_w"], s["retainer"], z + s["ejector"])
    xs = (W - s["spacer_w"]) / 2.0
    add("spacer_l", s["spacer_w"], cfg["C"], z, -xs)
    add("spacer_r", s["spacer_w"], cfg["C"], z, xs)
    z += cfg["C"]
    if t["support"]:
        add("support", W, s["support"], z)
        z += s["support"]
    add("b", W, cfg["B"], z)
    z += cfg["B"]
    if t["stripper"]:
        add("stripper", W, s["stripper"], z)
        z += s["stripper"]
    add("a", W, cfg["A"], z)
    z += cfg["A"]
    if cfg["form"] != "H":
        add("top_clamp", pw, s["clamp"], z)
    return out


def base_components(cfg, lay):
    """List of (key, kind, params, x, y, z, flip) taken from the catalogue drawing."""
    cat = std.catalogs()[cfg["vendor"]]
    s, comp = cat["systems"][cfg["system"]]["sizes"][cfg["size"]], cat["components"]
    out = []
    H = lambda k: lay[k][5] - lay[k][4]

    def screws(tag, spec, head, into, down, label):
        m = spec["M"]
        k = std.SCREW[m][2]
        face = lay[head][5] if down else lay[head][4]
        seat = face - std.HEAD_GAP - k if down else face + std.HEAD_GAP + k
        entry = lay[into][5] if down else lay[into][4]
        L = std.screw_length(m, abs(seat - entry), H(into))
        z = face - std.HEAD_GAP if down else face + std.HEAD_GAP
        note = "" if L in std.SCREW_L else "cut from stock L%d" % next(l for l in std.SCREW_L if l > L)
        n = 0
        for y0 in spec["y"] if isinstance(spec["y"], list) else [spec["y"]]:
            for x in (-spec["x"], spec["x"]):
                for y in ((y0, -y0) if y0 else (0.0,)):
                    n += 1
                    out.append(("%s_%d" % (tag, n), "screw", dict(D=m, L=L, Use=label, Note=note), x, y, z, down))

    if "top_clamp" in lay:
        screws("scr_top", s["main"], "top_clamp", "a", True, "Top clamp - A plate")
    top_of_c = "b"
    screws("scr_bot", s["main"], "bottom_clamp", top_of_c, False, "Bottom clamp - B plate")
    screws("scr_spc", s["lower"], "bottom_clamp", "spacer_l", False, "Bottom clamp - spacer block")
    screws("scr_ej", s["ej_screw"], "ejector", "retainer", False, "Ejector plate - retainer")

    g = s["guide"]
    gp, gb = comp["guide_pin"][str(g["d"])], comp["guide_bush"][str(g["d"])]
    zb, za = lay["b"][4], lay["a"][5]
    tot = za - zb
    fits = [l for l in gp["L"] if l <= tot - 5] or [l for l in gp["L"] if l <= tot]
    gl = fits[-1] if fits else tot
    note = "" if fits else "custom length"
    for i, (sx, sy) in enumerate(((-1, 1), (1, 1), (-1, -1), (1, -1)), 1):
        # the hole at the datum corner (+x, -y) is offset so the mould cannot be closed the wrong way round
        y = -g["y_offset"] if (sx, sy) == (1, -1) else sy * g["y"]
        x = sx * g["x"]
        rev = cfg.get("pins_in", "b") == "a"             # catalogue: pins in the B plate, bushes in the A plate
        out.append(("gpin_%d" % i, "guide_pin", dict(D=g["d"], L=gl, HeadD=gp["D"], HeadH=gp["H"], Note=note),
                    x, y, za if rev else zb, rev))
        out.append(("gbush_%d" % i, "shoulder_bush",
                    dict(D=g["d"], L=H("b" if rev else "a"), D1=gb["d1"], HeadD=gb["D"], HeadH=gb["H"]),
                    x, y, zb if rev else za, not rev))
        if "stripper" in lay:
            out.append(("sbush_%d" % i, "straight_bush", dict(D=g["d"], L=H("stripper"), D1=gb["d1"]),
                        x, y, lay["stripper"][5], True))
    r = s["ret_pin"]
    rp = comp["return_pin"][str(r["d"])]
    z0, z1 = lay["retainer"][4], lay["b"][5]
    rl = z1 - z0
    stock = next((l for l in rp["L"] if l >= rl), None)
    note = "" if stock == rl else ("cut from stock L%d" % stock if stock else "custom length")
    for i, (sx, sy) in enumerate(((-1, 1), (1, 1), (-1, -1), (1, -1)), 1):
        out.append(("rpin_%d" % i, "return_pin", dict(D=r["d"], L=rl, HeadD=rp["D"], HeadH=rp["H"], Note=note),
                    sx * r["x"], sy * r["y"], z0, False))
    return out


def max_chamfer(cfg, lay):
    """Largest datum corner chamfer that leaves 1 mm of steel to the nearest hole."""
    lim = 30.0
    for key, kind, prm, x, y, z, down in base_components(cfg, lay):
        if x <= 0 or y >= 0:
            continue
        r = max(prm["D"], prm.get("D1", 0), prm.get("HeadD", 0))
        r = (std.SCREW[int(prm["D"])][5] if kind == "screw" else r + 1) / 2.0
        L = prm["L"] + (std.SCREW[int(prm["D"])][2] if kind == "screw" else 0)
        z0, z1 = (z - L, z) if down else (z, z + L)
        for k, b in lay.items():
            if k != "spacer_l" and b[0] < x < b[1] and z0 < b[5] - EPS and z1 > b[4] + EPS:
                lim = min(lim, (b[1] - x) + (y - b[2]) - math.sqrt(2) * (r + 1))
    return max(0.0, math.floor(lim))


# ------------------------------------------------------------------ component geometry (local +Z = direction of insertion)
def cyl(d, z0, z1):
    return Part.makeCylinder(d / 2.0, z1 - z0, V(0, 0, z0))


def component_shape(o):
    k, d, L = o.Kind, o.D.Value, o.L.Value
    hd, hh, d1 = o.HeadD.Value, o.HeadH.Value, o.D1.Value
    if k == "screw":
        p, dk, kk, hexa = std.SCREW[int(round(d))][:4]
        r = hexa / math.sqrt(3)
        pts = [V(r * math.cos(math.radians(60 * i)), r * math.sin(math.radians(60 * i)), 0) for i in range(7)]
        sock = Part.Face(Part.makePolygon(pts)).extrude(V(0, 0, kk * 0.5))
        c = min(p, L / 4.0)
        prof = Part.makePolygon([V(0, 0, 0), V(dk / 2.0, 0, 0), V(dk / 2.0, 0, kk), V(d / 2.0, 0, kk),
                                 V(d / 2.0, 0, kk + L - c), V(d / 2.0 - c, 0, kk + L), V(0, 0, kk + L), V(0, 0, 0)])
        return Part.Face(prof).revolve(V(), V(0, 0, 1), 360).cut(sock).removeSplitter()
    if k in ("guide_pin", "return_pin", "ejector_pin"):
        body = cyl(d, 0, L)
        tip = 1.0 if k == "return_pin" else (2.0 if k == "guide_pin" else 0)
        if tip:
            e = [x for x in body.Edges if isinstance(x.Curve, Part.Circle) and abs(x.Curve.Center.z - L) < EPS]
            body = body.makeChamfer(tip, e)
        return body.fuse(cyl(hd, 0, hh)).removeSplitter()
    if k == "shoulder_bush":
        return cyl(d1, 0, L).fuse(cyl(hd, 0, hh)).cut(cyl(d, -1, L + 1)).removeSplitter()
    if k == "straight_bush":
        return cyl(d1, 0, L).cut(cyl(d, -1, L + 1))
    if k == "dowel":
        body = cyl(d, 0, L)
        return body.makeChamfer(min(1.0, d / 10.0), [x for x in body.Edges if isinstance(x.Curve, Part.Circle)])
    if k == "pillar":
        m = int(d1)
        return cyl(d, 0, L).cut(cyl(std.TAP[m], -1, min(L - 3, 2.5 * m)))
    if k == "ring":
        return cyl(d, 0, L).cut(cyl(d1, -1, L + 1))
    if k == "sprue":
        body = cyl(d, 0, L).fuse(cyl(hd, 0, hh))
        a, b = d1 / 2.0, d1 / 2.0 + L * math.tan(math.radians(1.5))
        r = 10.5
        dep = r - math.sqrt(max(r * r - min(hd / 2.0 - 1, 8.0) ** 2, 0))
        return body.cut(Part.makeCone(a, b, L, V())).cut(Part.makeSphere(r, V(0, 0, dep - r))).removeSplitter()
    raise ValueError("Unknown component " + k)


def comp_name(o):
    k, d, L = o.Kind, o.D.Value, o.L.Value
    if k == "screw":
        return "SHCS M%dx%g" % (d, L)
    if k == "pillar":
        return "Support Pillar D%gx%g (M%d)" % (d, L, o.D1.Value)
    if k in ("shoulder_bush", "straight_bush"):
        return "%s D%g/%gx%g" % (KIND_LABEL[k], d, o.D1.Value, L)
    return "%s D%gx%g" % (KIND_LABEL[k], d, L)


# ------------------------------------------------------------------ which hole does a component make in a part?
def span_in_box(origin, axis, box):
    """Interval of s where origin + s*axis is inside the box, or None."""
    lo, hi = -1e9, 1e9
    for i in range(3):
        a, b = box[2 * i], box[2 * i + 1]
        o, v = origin[i], axis[i]
        if abs(v) < 1e-9:
            if o < a + EPS or o > b - EPS:
                return None
        else:
            t0, t1 = sorted(((a - o) / v, (b - o) / v))
            lo, hi = max(lo, t0), min(hi, t1)
    return (lo, hi) if hi - lo > EPS else None


def span_in_solid(origin, axis, shape):
    d = shape.BoundBox.DiagonalLength + (V(*origin) - shape.BoundBox.Center).Length + 10
    a, b = V(*origin) - axis * d, V(*origin) + axis * d
    if not shape.BoundBox.intersect(a, axis):
        return None
    sec = Part.makeLine(a, b).common(shape)
    s = [(v.Point - V(*origin)).dot(axis) for v in sec.Vertexes]
    return (min(s), max(s)) if s and max(s) - min(s) > EPS else None


def part_span(part, origin, axis):
    if part.Role == "custom":
        sh = custom_base(part)
        return span_in_solid(origin, axis, sh) if sh else None
    return span_in_box(origin, axis, list(json.loads(part.Box)))


def tapped(m, a, tip, b):
    """cuts + text for a tapped hole entered at s=a, screw tip at s=tip, part ends at s=b."""
    tap, deep = std.TAP[m], std.drill_depth(m, tip, b)
    cuts = [("cone", m, tap, a, a + (m - tap) / 2.0)]   # chamfer to the major diameter at the mouth
    if deep is None:
        cuts.append(("cyl", tap, a - 1, b + 1))
        return cuts, "%s-6H THRU, tap drill D%g THRU" % (std.thread_name(m), tap)
    cuts.append(("cyl", tap, a - 1, deep))
    cuts.append(("cone", tap, 0, deep, deep + 0.3 * tap))
    return cuts, "%s-6H depth %g, tap drill D%g depth %g" % (
        std.thread_name(m), round(min(tip - a + 0.25 * m, deep - a - 1), 1), tap, round(deep - a, 1))


def hole_for(comp, span, spans, loose=False):
    """span: (s0,s1) of this part on the component axis; spans: the same for every cuttable part.
    loose: an ejector pin only passes here, its fit is in the insert above.
    Returns (cuts, text) ; cuts are ('cyl',d,s0,s1) or ('cone',d0,d1,s0,s1)."""
    k, d, L = comp.Kind, comp.D.Value, comp.L.Value
    hd, hh, d1 = comp.HeadD.Value, comp.HeadH.Value, comp.D1.Value
    a, b = span
    if k == "screw":
        m = int(round(d))
        kk, clr, cb = std.SCREW[m][2], std.SCREW[m][4], std.SCREW[m][5]
        tip = kk + L
        if a >= tip - EPS or b <= EPS:
            return [], ""
        inside = [s for s in spans if s[0] < tip - EPS and s[1] >= tip - EPS and s[0] >= kk - EPS]
        if inside:
            is_tap = a >= kk - EPS and b >= tip - EPS
        else:                       # tip ends in the open: the last part the shank enters takes the thread
            last = max([s for s in spans if kk - EPS <= s[0] < tip - EPS] or [(None, None)], key=lambda s: s[0] or 0)
            is_tap = last[0] is not None and abs(last[0] - a) < EPS
        if is_tap:
            return tapped(m, a, tip, b)
        cuts, txt = [("cyl", clr, a - 1, b + 1)], "D%g THRU" % clr
        if a < kk - EPS:            # head side
            seat = min(kk, b)
            cuts = [("cyl", cb, a - 1, seat)] + ([("cyl", clr, seat - 0.01, b + 1)] if b > seat else [])
            txt = "D%g THRU, counterbore D%g depth %g" % (clr, cb, round(seat - a, 2))
        return cuts, txt + "  (for M%d)" % m
    if a >= L - EPS or b <= EPS:
        return [], ""
    end = min(b + 1, L) if b > L + EPS else b + 1      # blind when the pin stops inside the part
    thru = "THRU" if b <= L + EPS else "depth %g" % round(L - a, 2)
    if k in ("guide_pin", "shoulder_bush", "straight_bush"):
        dia = d if k == "guide_pin" else d1
        fit = " H7"
        cuts, txt = [("cyl", dia, a - 1, end)], "D%g%s %s" % (dia, fit, thru)
        if hh > 0 and a < hh - EPS:
            cuts.append(("cyl", hd + 1, a - 1, hh))
            txt += ", counterbore D%g depth %g" % (hd + 1, round(hh - a, 2))
        return cuts, txt + "  (%s)" % KIND_LABEL[k].lower()
    if k in ("return_pin", "ejector_pin"):
        if a < hh - EPS:
            return ([("cyl", hd + 1, a - 1, hh), ("cyl", d + 0.5, a - 1, end)],
                    "D%g THRU, counterbore D%g depth %g  (%s)" % (d + 0.5, hd + 1, round(hh - a, 2), KIND_LABEL[k].lower()))
        if b >= L - EPS and not loose:
            end = max(end, L + 1) if b <= L + EPS else end
            return [("cyl", d, a - 1, end)], "D%g H7 %s  (%s)" % (d, thru, KIND_LABEL[k].lower())
        return [("cyl", d + 1, a - 1, end)], "D%g THRU  (%s clearance)" % (d + 1, KIND_LABEL[k].lower())
    if k == "dowel":
        if a < -EPS:                                    # starts inside this part: blind hole from the far face
            thru = "depth %g" % round(min(b, L), 2)
            return [("cyl", d, 0, end)], "D%g H7 %s, from the opposite face  (dowel)" % (d, thru)
        return [("cyl", d, a - 1, end)], "D%g H7 %s  (dowel)" % (d, thru)
    if k == "pillar":
        return [("cyl", d + 2, a - 1, end)], "D%g THRU  (support pillar clearance)" % (d + 2)
    if k == "ring":
        return [("cyl", d, a - 1, end)], "D%g H7 %s  (locating ring)" % (d, thru)
    if k == "sprue":
        cuts, txt = [("cyl", d, a - 1, end)], "D%g H7 %s" % (d, thru)
        if a < hh - EPS:
            cuts.append(("cyl", hd + 1, a - 1, min(hh, b + 1)))
            txt += ", counterbore D%g depth %g" % (hd + 1, round(min(hh, b) - a, 2))
        return cuts, txt + "  (sprue bush)"
    return [], ""


def comp_axis(c):
    pl = c.Placement
    return pl.Base, pl.Rotation.multVec(V(0, 0, 1))


def tool(cut, base, rot):
    if cut[0] == "cyl":
        s = Part.makeCylinder(cut[1] / 2.0, cut[3] - cut[2], V(0, 0, cut[2]))
    else:
        s = Part.makeCone(cut[1] / 2.0, cut[2] / 2.0, cut[4] - cut[3], V(0, 0, cut[3]))
    s.Placement = App.Placement(base, rot).multiply(s.Placement)
    return s


# ------------------------------------------------------------------ document helpers
def members(mb):
    return [o for o in mb.Document.Objects if getattr(o, "MoldBase", None) == mb.Name]


def plates(mb):
    return [o for o in members(mb) if hasattr(o, "Role")]


def components(mb):
    return [o for o in members(mb) if hasattr(o, "Kind")]


def controller(o):
    if hasattr(o, "Config"):
        return o
    n = getattr(o, "MoldBase", "")
    return o.Document.getObject(n) if n else None


def assemblies(doc):
    return [o for o in doc.Objects if o.isDerivedFrom("Assembly::AssemblyObject")] if doc else []


def parent_assembly(o):
    """The assembly that directly contains o (through plain groups if needed)."""
    for p in o.InList:
        if o in getattr(p, "Group", []):
            return p if p.isDerivedFrom("Assembly::AssemblyObject") else parent_assembly(p)
    return None


def containers(o):
    """Everything o sits in, from the inside out (by membership; other links to o do not count)."""
    out = []
    while o is not None:
        o = next((p for p in o.InList if o in getattr(p, "Group", []) and p not in out), None)
        if o is not None:
            out.append(o)
    return out


def world(o):
    """Global placement; links have no getGlobalPlacement of their own."""
    if hasattr(o, "getGlobalPlacement"):
        return o.getGlobalPlacement()
    pl = o.Placement
    for c in containers(o):
        if hasattr(c, "Placement"):
            pl = c.Placement.multiply(pl)
    return pl


def root_assembly(o):
    a = o if o.isDerivedFrom("Assembly::AssemblyObject") else parent_assembly(o)
    while a is not None:
        p = parent_assembly(a)
        if p is None:
            return a
        a = p
    return None


def side_asm(mb, side):
    return next((o for o in members(mb) if getattr(o, "MoldBaseSide", "") == side), None)


def ensure_side(mb, side):
    a = side_asm(mb, side)
    if a is None:
        a = parent_assembly(mb).newObject("Assembly::AssemblyObject", "FixedSide" if side == FIXED else "MovingSide")
        a.addProperty("App::PropertyString", "MoldBase", "Mold Base", "")
        a.addProperty("App::PropertyString", "MoldBaseSide", "Mold Base", "Half of the mold")
        a.MoldBase, a.MoldBaseSide = mb.Name, side
        a.setEditorMode("MoldBase", 2)
        a.setEditorMode("MoldBaseSide", 1)
        a.Label = SIDE_LABEL[side]
    return a


def side_of(o, cfg):
    """fixed = cavity half (top clamp, A plate and what is mounted in them), moving = everything else."""
    if hasattr(o, "Role"):
        if o.Role == "custom":
            a = parent_assembly(o)
            return getattr(a, "MoldBaseSide", "") or MOVING
        return FIXED if o.Role in FIXED_PLATES else MOVING
    if o.Key:
        rev = cfg.get("pins_in", "b") == "a"
        k = o.Key.split("_")[0] + ("_top" if o.Key.startswith("scr_top") else "")
        return FIXED if k == "scr_top" or k == ("gpin" if rev else "gbush") else MOVING
    return FIXED if o.Anchor.split(":")[0] in FIXED_PLATES else MOVING


def to_side(mb, o, cfg):
    a = ensure_side(mb, side_of(o, cfg))
    if parent_assembly(o) != a:
        a.addObject(o)
    return a


def sort_side(a):
    order = {k: i for i, (k, _, _) in enumerate(PLATES)}

    def rank(o):
        if o.isDerivedFrom("App::Link"):
            return 0
        if hasattr(o, "Role"):
            return 1 + order.get(o.Role, 50)
        if hasattr(o, "Reference") or hasattr(o, "PocketShape"):
            return 90
        return 100 if hasattr(o, "Kind") else 200
    g = list(a.Group)
    if sorted(g, key=rank) != g:
        a.Group = sorted(g, key=rank)


def custom_base(o):
    """Shape of the source part in closed-mold coordinates."""
    return closed_part(controller(o), o.Source) if o.Source else None


def closed_part(mb, src):
    from . import join
    sh = join.raw_shape(src)
    if sh.isNull():
        return None
    sh = sh.copy()
    sh.Placement = closed_place(mb, src).multiply(sh.Placement)
    return sh


def closed_place(mb, src):
    """What moves Part.getShape(src) to its place in the closed mold."""
    # a source inside a mold half moves with it; one outside is placed as in the closed mold
    asm = next((a for a in containers(src) if getattr(a, "MoldBaseSide", "")), None) or root_assembly(mb)
    g = world(src)
    a = asm.getGlobalPlacement() if asm else App.Placement()
    return a.inverse().multiply(g).multiply(src.Placement.inverse())


def _props(o, items):
    for typ, name, grp, doc, val in items:
        if not hasattr(o, name):
            o.addProperty(typ, name, grp, doc)
            if val is not None:
                setattr(o, name, val)


# ------------------------------------------------------------------ proxies
class _Base:
    def __init__(self, o):
        o.Proxy = self

    def dumps(self):
        return None

    def loads(self, s):
        return None

    __getstate__ = dumps
    __setstate__ = loads


class MoldBase(_Base):
    def onDocumentRestored(self, o, new=False):
        from . import guard, sketches
        sketches.watch()
        guard.watch()
        if App.GuiUp and not new:
            from PySide import QtCore
            QtCore.QTimer.singleShot(600, lambda k=(o.Document.Name, o.Name): guard.opened(*k))

    def __init__(self, o):
        self.onDocumentRestored(o, True)
        super().__init__(o)
        _props(o, [("App::PropertyString", "Config", "Mold Base", "Chosen configuration (JSON)", "{}"),
                   ("App::PropertyString", "OrderCode", "Mold Base", "Catalogue order code", ""),
                   ("App::PropertyLength", "Height", "Mold Base", "Closed height", 0),
                   ("App::PropertyString", "Layout", "Mold Base", "Plate boxes (JSON)", "{}")])
        for p in ("Config", "Layout"):
            o.setEditorMode(p, 2)
        for p in ("OrderCode", "Height"):
            o.setEditorMode(p, 1)

    def execute(self, o):
        pass


LINKS = "App::PropertyLinkListGlobal"      # the pins of one mold half cut the plates of the other


class Plate(_Base):
    def __init__(self, o):
        super().__init__(o)
        _props(o, [("App::PropertyString", "MoldBase", "Mold Base", "", ""),
                   ("App::PropertyString", "Role", "Mold Base", "Plate position", ""),
                   ("App::PropertyString", "Box", "Mold Base", "", "[]"),
                   ("App::PropertyInteger", "Eyebolt", "Mold Base", "Eyebolt thread size, 0 = none", 0),
                   ("App::PropertyLink", "Source", "Mold Base", "Part that is being cut", None),
                   (LINKS, "Components", "Mold Base", "Parts that make holes here", None),
                   (LINKS, "Merged", "Mold Base", "Parts joined into this one", None),
                   (LINKS, "Runners", "Mold Base", "Runners that cut this part", None),
                   ("App::PropertyStringList", "Notes", "Mold Base", "Runner sizes", []),
                   ("App::PropertyPlacement", "Home", "Mold Base", "Position of a cut insert", None),
                   ("App::PropertyLength", "Chamfer", "Mold Base", "Chamfer on the datum corner, 0 = none", 0),
                   ("App::PropertyStringList", "Holes", "Mold Base", "Hole list: x | y | side | text", []),
                   ("App::PropertyString", "Signature", "Mold Base", "", "")])
        for p in ("MoldBase", "Box", "Components", "Runners", "Notes", "Signature", "Home", "Merged"):
            o.setEditorMode(p, 2)
        for p in ("Role", "Holes", "Source", "Chamfer"):
            o.setEditorMode(p, 1)

    @staticmethod
    def _zspan(c):
        z, L = c.Z.Value, c.L.Value
        return (z - L, z) if c.Down else (z, z + L)

    def execute(self, o):
        mb = controller(o)
        if not mb:
            return
        w = work(o, mb)
        if w is None:
            return
        custom = w["custom"]
        if not custom and w["sig"] == o.Signature and not o.Shape.isNull():
            return
        home = w["home"]                     # own coordinates: the copy of an insert always sits where the insert is
        r = solids(o, mb, w, home.inverse())
        sh = r["body"]
        if r["room"]:
            sh = sh.cut(r["room"])
        if r["join"]:
            sh = fuse(sh, r["join"])
            try:
                sh = sh.removeSplitter()
            except Exception:
                pass
        if len(sh.Solids) == 1:
            sh = sh.Solids[0]
        o.Shape = sh
        o.Placement = home
        if custom:
            o.Home = home
        o.Notes = r["notes"]
        o.Holes = r["holes"]
        o.Signature = w["sig"]


# ------------------------------------------------------------------ what is cut from and joined to a part
def work(o, mb):
    """Holes, runners and joined parts of one part (cheap; no solids are cut yet)."""
    custom = o.Role == "custom"
    base = None
    if custom:
        base = custom_base(o)
        if base is None:
            return None
        bb = base.BoundBox
        box = [bb.XMin, bb.XMax, bb.YMin, bb.YMax, bb.ZMin, bb.ZMax]
    else:
        box = json.loads(o.Box)
    others = [p for p in plates(mb) if p is not o and p.Role != "custom"]
    if custom:
        others += [p for p in plates(mb) if p is not o and p.Role == "custom"]
    jobs, holes = [], []
    coax = lambda test: [(c.X.Value, c.Y.Value) + Plate._zspan(c) for c in o.Components if c and test(getattr(c, "Kind", ""))]
    bushes, pillars = coax(lambda k: k.endswith("_bush")), coax(lambda k: k == "pillar")
    for c in o.Components:
        if not c or not hasattr(c, "Kind"):
            continue
        org, ax = comp_axis(c)
        sp = span_in_solid(org, ax, base) if custom else span_in_box(org, ax, box)
        if not sp:
            continue
        if c.Kind == "guide_pin" and any(abs(bx - org.x) < EPS and abs(by - org.y) < EPS and lo < box[5] - EPS
                                         and hi > box[4] + EPS for bx, by, lo, hi in bushes):
            continue                                # the bush makes the hole here
        if c.Kind == "screw" and any(abs(px - org.x) < EPS and abs(py - org.y) < EPS and lo < box[5] - EPS
                                     and hi > box[4] + EPS for px, py, lo, hi in pillars):
            continue                                # inside a support pillar: the pillar carries the thread
        spans = [sp] + [s for s in (part_span(p, org, ax) for p in others) if s]
        cuts, txt = hole_for(c, sp, spans, getattr(c, "Tip", "") not in ("", o.Name))
        if cuts:
            jobs.append((cuts, tuple(org), tuple(c.Placement.Rotation.Q)))
            side = "top" if ax.z < -0.5 else ("bottom" if ax.z > 0.5 else "side")
            holes.append("%g | %g | %s | %s" % (round(org.x, 3), round(org.y, 3), side, txt))
    if o.Eyebolt and not custom:
        m = o.Eyebolt
        e = eyebolt_dims(mb, m)
        zc, xc = (box[4] + box[5]) / 2.0, (box[0] + box[1]) / 2.0
        for y, sg in ((box[3], 1), (box[2], -1)):
            tap = std.TAP[m]
            k = e["drill"] - 0.3 * tap
            rot = App.Rotation(V(0, 0, 1), V(0, -sg, 0))
            jobs.append(([("cone", m, tap, 0, (m - tap) / 2.0), ("cyl", tap, -1, k), ("cone", tap, 0, k, e["drill"])],
                         (xc, y, zc), tuple(rot.Q)))
            holes.append("%g | %g | side | %s-6H depth %g, tap drill D%g depth %g  (eyebolt)" % (
                xc, y, std.thread_name(m), e["thread"], tap, e["drill"]))
    ch = 0.0 if custom else o.Chamfer.Value
    room = App.BoundBox(box[0], box[2], box[4], box[1], box[3], box[5])
    run = [r for r in o.Runners if not r.Shape.isNull() and (not getattr(r, "Targets", "") or r.Targets == o.Role)
           and r.Shape.BoundBox.intersect(room)]
    rs = [(r.Shape.Volume, tuple(r.Shape.BoundBox.Center), len(r.Shape.Faces), getattr(r, "SketchState", ""), r.Label) for r in run]
    kids = [(q, work(q, mb)) for q in getattr(o, "Merged", [])]
    kids = [(q, k) for q, k in kids if k is not None]
    own = (box, jobs, ch) + ((rs,) if rs else ())
    if custom:
        own += (base.Volume, base.Area, tuple(base.BoundBox.Center))
    if kids:
        own += ([(k["sig"], q.FillGap, tuple(q.OldPockets)) for q, k in kids],)
    return dict(custom=custom, base=base, box=box, ch=ch, jobs=jobs, holes=holes, run=run, kids=kids,
                home=base.Placement if custom else App.Placement(V(0, 0, box[4]), App.Rotation()),
                sig=hashlib.md5(repr(own).encode()).hexdigest())


def snapped(pl):
    """Joints leave tiny errors in a placement; faces that should coincide must do so exactly before they are fused."""
    m = pl.Rotation.toMatrix()
    a = [getattr(m, "A%d%d" % (i, j)) for i in (1, 2, 3) for j in (1, 2, 3)]
    rot = pl.Rotation
    if all(abs(x - round(x)) < 1e-5 for x in a):
        a = [round(x) for x in a]
        rot = App.Rotation(V(a[0], a[3], a[6]), V(a[1], a[4], a[7]), V(a[2], a[5], a[8]), "ZXY")
    return App.Placement(V(*[round(x, 4) for x in pl.Base]), rot)


def fuse(a, others):
    """Union; tries again with a small tolerance if faces nearly, but not exactly, coincide."""
    for tol in (0.0, 1e-4, 1e-3, 5e-3):
        try:
            sh = a.fuse(others, tol) if tol else a.fuse(others)
            if not sh.isNull() and sh.Solids and sh.isValid():
                return sh
        except Exception:
            pass
    raise ValueError("The parts cannot be united. Check that the joined part sits exactly in its place.")


def blank(o, w):
    """The part without any holes, in closed-mold coordinates."""
    if w["custom"]:
        sh = w["base"].copy()
        if merged_into(o) is not None:
            sh.Placement = snapped(sh.Placement)
        return sh
    box = w["box"]
    base = Part.makeBox(box[1] - box[0], box[3] - box[2], box[5] - box[4], V(box[0], box[2], box[4]))
    if w["ch"] > 0:                          # vertical edge at the datum corner (+X, -Y)
        e = [x for x in base.Edges if all(abs(v.X - box[1]) < EPS and abs(v.Y - box[2]) < EPS for v in x.Vertexes)]
        base = base.makeChamfer(w["ch"], e)
    return base


def solids(o, mb, w, loc):
    """Everything moved by loc: body (cut, nothing joined), tools, room and join (lists), holes, notes."""
    def put(s):
        s = s.copy()
        s.Placement = loc.multiply(s.Placement)
        return s
    base = put(blank(o, w))
    tools = [put(tool(c, V(*b), App.Rotation(*q))) for cuts, b, q in w["jobs"] for c in cuts]
    pockets, notes = [], []
    for r in w["run"]:                       # runner solids are in closed-mold coordinates, like the plates
        t = put(r.Shape)
        if t.common(base).Volume > 1e-3 or (w["kids"] and hasattr(r, "PocketShape")):
            if hasattr(r, "PocketShape"):
                pockets.append((r.Name, t))
            else:
                tools.append(t)
            notes.append(getattr(r, "NoteText", "") or r.Label)
    every = tools + [s for _, s in pockets]
    out = dict(body=base.cut(every) if every else base, tools=every, room=[], join=[], holes=list(w["holes"]), notes=notes)
    for q, k in w["kids"]:
        s = solids(q, mb, k, loc)
        full = s["body"]
        if s["join"]:
            full = full.cut(s["room"]) if s["room"] else full
            full = fuse(full, s["join"])
        late = [t for n, t in pockets if n not in q.OldPockets]
        if late:
            full = full.cut(late)
        room = put(blank(q, k))
        out["room"] += [x for x in [room] + recesses(room, out["body"])[0] + s["room"] if x.common(out["body"]).Volume > 1e-3]
        out["join"].append(full)
        if q.FillGap:
            for g in gap(room, [t for n, t in pockets if n in q.OldPockets]):
                g = g.cut(tools) if tools else g
                out["join"] += [x for x in g.Solids if x.Volume > 1e-3]
        have = {tuple(h.split(" | ")[:3]) for h in out["holes"]}
        out["holes"] += [h for h in s["holes"] if tuple(h.split(" | ")[:3]) not in have]
        out["notes"] += [n for n in s["notes"] if n not in out["notes"]]
    return out


def gap(part, pockets):
    """Free space between a joined part and the walls of its pocket; recesses in the part itself stay open."""
    out = []
    for s in [s for p in pockets for s in p.Solids]:
        c = s.common(part)
        if c.Volume < 1e-3:
            continue
        inside = outline(part, c.BoundBox.Center.z, s.BoundBox)
        if not inside:
            continue
        for g in s.cut(part).Solids:
            r = g.cut(inside)
            out += [g] if r.Volume > 0.8 * g.Volume else r.Solids
    return out


def outline(part, z, box):
    """Solids with the outer contour of part at height z, over the height of box."""
    out = []
    for f in [Part.Face(x) for x in part.slice(V(0, 0, 1), z) if x.isClosed()]:
        f.translate(V(0, 0, box.ZMin - 1 - z))
        out.append(f.extrude(V(0, 0, box.ZLength + 2)))
    return out


def recesses(part, body):
    """Hollows of a joined part that the plate would fill: (inside its contour, open to its sides)."""
    c = body.common(part)
    if c.Volume < 1e-3:
        return [], []
    enclosed, open_ = [], []
    for s in outline(part, c.BoundBox.Center.z, part.BoundBox):
        bb = part.BoundBox
        s = s.common(Part.makeBox(bb.XLength + 2, bb.YLength + 2, bb.ZLength, V(bb.XMin - 1, bb.YMin - 1, bb.ZMin)))
        side = [f for f in s.Faces if abs(f.normalAt(*[(f.ParameterRange[i] + f.ParameterRange[i + 1]) / 2 for i in (0, 2)]).z) < 0.5]
        side = Part.makeCompound(side)
        for g in s.cut(part).Solids:
            if g.common(body).Volume > 1e-3:
                (open_ if g.distToShape(side)[0] < 1e-4 else enclosed).append(g)
    return enclosed, open_


def pieces(o, frame):
    """Shapes for the steps of a part file whose coordinates sit at frame in the closed mold."""
    mb = controller(o)
    w = work(o, mb)
    r = solids(o, mb, w, frame.inverse())
    one = lambda l: None if not l else (l[0] if len(l) == 1 else l[0].multiFuse(l[1:]))
    return dict(holes=one(r["tools"]), room=one(r["room"]), join=one(r["join"]), body=r["body"])


def closed_solid(o):
    """The part without holes, in closed-mold coordinates."""
    return blank(o, work(o, controller(o)))


def merged_into(o):
    return next((p for p in o.InList if o in (getattr(p, "Merged", None) or [])), None)


def solo(mb):
    """Plates and cut parts that are parts of their own, not joined into another one."""
    return [p for p in plates(mb) if merged_into(p) is None]


def eyebolt_dims(mb, m):
    cfg = json.loads(mb.Config)
    return std.catalogs()[cfg["vendor"]]["components"]["eyebolt"][str(m)]


class Component(_Base):
    def __init__(self, o):
        super().__init__(o)
        L = "App::PropertyLength"
        _props(o, [("App::PropertyString", "MoldBase", "Component", "", ""),
                   ("App::PropertyString", "Kind", "Component", "Type", ""),
                   ("App::PropertyString", "Key", "Component", "Catalogue position, empty = added by user", ""),
                   (L, "D", "Component", "Diameter / thread size", 0), (L, "L", "Component", "Length", 0),
                   (L, "D1", "Component", "Second diameter (bush OD, bore, pillar screw)", 0),
                   (L, "HeadD", "Component", "Head diameter", 0), (L, "HeadH", "Component", "Head height", 0),
                   ("App::PropertyDistance", "X", "Position", "", 0), ("App::PropertyDistance", "Y", "Position", "", 0),
                   ("App::PropertyDistance", "Z", "Position", "", 0),
                   ("App::PropertyBool", "Down", "Position", "Inserted from above", False),
                   ("App::PropertyString", "Anchor", "Position", "plate:face the part is measured from", ""),
                   ("App::PropertyDistance", "Offset", "Position", "Distance from that face, inwards", 0),
                   ("App::PropertyString", "Into", "Position", "Plate that sets the automatic length", ""),
                   ("App::PropertyString", "Use", "Component", "", ""), ("App::PropertyString", "Note", "Component", "", "")])
        for p in ("MoldBase", "Key"):
            o.setEditorMode(p, 2)
        for p in ("Kind", "Anchor", "Into", "Z", "Down", "Use", "Note"):
            o.setEditorMode(p, 1)

    def execute(self, o):
        mb = controller(o)
        if mb and not o.Key:
            place_user(o, json.loads(mb.Layout))
        o.Shape = component_shape(o)
        o.Placement = App.Placement(V(o.X.Value, o.Y.Value, o.Z.Value),
                                    App.Rotation(V(1, 0, 0), 180 if o.Down else 0))


def place_user(o, lay):
    """Height (and automatic length) of a user-added component, measured from its anchor face."""
    plate, face = (o.Anchor.split(":") + ["top"])[:2]
    if plate not in lay:
        App.Console.PrintWarning("%s: plate '%s' is not in this mold base, position kept.\n" % (o.Label, plate))
        return
    z = lay[plate][5] if face == "top" else lay[plate][4]
    o.Z = z + (-o.Offset.Value if o.Down else o.Offset.Value)
    if o.Into:
        if o.Into not in lay:
            App.Console.PrintWarning("%s: target plate '%s' is not in this mold base, length kept.\n" % (o.Label, o.Into))
            return
        o.L = auto_length(o.Kind, o.D.Value, o.Z.Value, o.Down, lay[o.Into])


def auto_length(kind, d, z, down, box):
    near, far = (box[5], box[4]) if down else (box[4], box[5])
    if kind == "screw":
        m = int(round(d))
        seat = z - std.SCREW[m][2] if down else z + std.SCREW[m][2]
        grip = (seat - near) if down else (near - seat)
        if grip < 0:
            raise ValueError("The screw head sits past the plate it should tighten into.")
        return std.screw_length(m, grip, box[5] - box[4])
    if kind == "pillar":
        return abs(near - z)
    v = (z - far) if down else (far - z)
    if v <= 0:
        raise ValueError("The target plate is on the wrong side of the start face.")
    return v


# ------------------------------------------------------------------ building / updating
def _view(o, kind, color):
    if App.GuiUp:
        from . import views
        getattr(views, kind)(o.ViewObject)
        if color:
            o.ViewObject.ShapeColor = color


def color_of(o):
    if hasattr(o, "Kind"):
        return KIND_COLOR[o.Kind]
    if o.Role != "custom":
        return PLATE_COLOR[o.Role]
    n = [p.Name for p in plates(controller(o)) if p.Role == "custom"]
    return CUSTOM_COLORS[n.index(o.Name) % len(CUSTOM_COLORS)]


def upgrade(mb):
    """Bring a mold base made with an older version up to date."""
    for p in plates(mb):
        if p.getTypeIdOfProperty("Components") != LINKS:
            p.setEditorMode("Components", 0)
            p.removeProperty("Components")
        Plate(p)                             # adds missing properties
    from . import sketches
    for s in sketches.pinsets(mb):
        sketches.PinSet(s)
    if not hasattr(mb, "Palette"):
        mb.addProperty("App::PropertyInteger", "Palette", "Mold Base", "")
        mb.setEditorMode("Palette", 2)
    if mb.Palette < PALETTE:
        mb.Palette = PALETTE
        if App.GuiUp:
            for o in plates(mb) + components(mb):
                o.ViewObject.ShapeColor = color_of(o)


def new_plate(mb, asm, role):
    o = asm.newObject("Part::FeaturePython", "Plate_" + role)
    Plate(o)
    o.MoldBase, o.Role = mb.Name, role
    o.Label = PLATE_LABEL.get(role, "Cut Part")
    _view(o, "PlateView", color_of(o))
    return o


def new_component(mb, asm, kind, key=""):
    o = asm.newObject("Part::FeaturePython", "Comp_" + kind)
    Component(o)
    o.MoldBase, o.Kind, o.Key = mb.Name, kind, key
    _view(o, "ComponentView", KIND_COLOR[kind])
    return o


def set_params(o, prm):
    for k in ("D", "L", "D1", "HeadD", "HeadH"):
        v = prm.get(k, 0)
        if getattr(o, k).Value != v:
            setattr(o, k, v)
    for k in ("Use", "Note"):
        if k in prm and getattr(o, k) != prm[k]:
            setattr(o, k, prm[k])


def relink(mb):
    from . import features, sketches
    cs, rs = components(mb), features.cutters(mb)
    for g in features.gates(mb):
        if set(g.RunnerLinks) != set(sketches.runners(mb)):
            g.RunnerLinks = sketches.runners(mb)
    for p in plates(mb):
        if set(p.Components) != set(cs):
            p.Components = cs
        if set(p.Runners) != set(rs):
            p.Runners = rs
        p.touch()


def hide_locks(mb):
    """FreeCAD shows the lock symbol again when a grounded part is moved."""
    if App.GuiUp:
        mine = members(mb)
        for j in mb.Document.Objects:
            if getattr(j, "ObjectToGround", None) in mine and j.ViewObject.Visibility:
                j.ViewObject.Visibility = False


def relabel(mb):
    hide_locks(mb)
    """SHCS M14x35 #1, #2 ... - numbered here so FreeCAD does not mangle repeated labels."""
    n = {}
    for c in components(mb):
        b = comp_name(c)
        n[b] = n.get(b, 0) + 1
        lab = "%s #%d" % (b, n[b])
        if c.Label != lab:
            c.Label = lab


def order_code(cfg):
    return "%s-%s%s-A%g-B%g-C%g" % (cfg["size"], cfg["type"], cfg["form"], cfg["A"], cfg["B"], cfg["C"])


def ground(asm, objs):
    """Fix objects in their assembly so they cannot be dragged by accident."""
    try:
        import JointObject
        import UtilsAssembly
        grp = UtilsAssembly.getJointGroup(asm)
        done = {j.ObjectToGround for j in grp.Group if hasattr(j, "ObjectToGround")}
        for o in objs:
            if o in done:
                continue
            j = grp.newObject("App::FeaturePython", "GroundedJoint")
            JointObject.GroundedJoint(j, o)
            if App.GuiUp:
                JointObject.ViewProviderGroundedJoint(j.ViewObject)
                j.ViewObject.ShowInTree = False
        if App.GuiUp:
            for j in grp.Group:              # no lock symbols on top of the plates
                if getattr(j, "ObjectToGround", None) in objs:
                    j.ViewObject.Visibility = False
    except Exception as e:
        App.Console.PrintWarning("Mold Base: parts were not grounded in the assembly (%s)\n" % e)


def arrange(mb):
    """Put every part in its mold half, ground it there and set the opening."""
    from . import export, guard
    cfg = json.loads(mb.Config)
    halves = {k: ensure_side(mb, k) for k in (FIXED, MOVING)}
    moved = []
    for o in plates(mb) + components(mb):
        old = parent_assembly(o)
        new = to_side(mb, o, cfg)
        if old != new and hasattr(o, "Role"):
            moved.append(o)
        ln = export.link_of(o) if hasattr(o, "Role") else None
        if ln is not None and parent_assembly(ln) != new:
            new.addObject(ln)
            moved.append(ln)
        if ln is not None and App.GuiUp:
            export.paint_link(ln, o)
    if moved:                                # their old locks sit in the wrong assembly
        keep = [j.Name for a in halves.values() for g in a.Group if g.isDerivedFrom("Assembly::JointGroup") for j in g.Group]
        names = [o.Name for o in moved]
        for j in [j for j in mb.Document.Objects if hasattr(j, "ObjectToGround")]:
            if j.Name not in keep and (j.ObjectToGround is None or j.ObjectToGround.Name in names):
                mb.Document.removeObject(j.Name)
    for k, a in halves.items():
        for g in a.Group:                    # locks of parts that no longer exist
            if g.isDerivedFrom("Assembly::JointGroup"):
                for j in [j for j in g.Group if hasattr(j, "ObjectToGround") and j.ObjectToGround is None]:
                    mb.Document.removeObject(j.Name)
        ground(a, [o for o in guard.lockable(mb) if parent_assembly(o) == a])
        sort_side(a)
    pl = App.Placement(V(0, 0, -cfg.get("opening", 0.0)), App.Rotation())
    if not halves[MOVING].Placement.isSame(pl, 1e-7):
        halves[MOVING].Placement = pl
    if not halves[FIXED].Placement.isSame(App.Placement(), 1e-7):
        halves[FIXED].Placement = App.Placement()
    ground(parent_assembly(mb), list(halves.values()))
    if not hasattr(mb, "LockVersion"):
        mb.addProperty("App::PropertyInteger", "LockVersion", "Mold Base", "")
        mb.setEditorMode("LockVersion", 2)
    if mb.LockVersion != LOCKS:
        mb.LockVersion = LOCKS


def unground(doc, objs):
    names = [o.Name for o in objs]
    for j in [j for j in doc.Objects if hasattr(j, "ObjectToGround")]:
        if j.ObjectToGround is None or j.ObjectToGround.Name in names:
            j.Document.removeObject(j.Name)


def build(asm, cfg, mb=None):
    """Create the mold base, or update an existing one in place (user-added parts are kept)."""
    doc = asm.Document
    if mb is None:
        mb = asm.newObject("App::FeaturePython", "MoldBase")
        MoldBase(mb)
        _view(mb, "MoldBaseView", None)
    upgrade(mb)
    lay = layout(cfg)
    specs = base_components(cfg, lay)
    if cfg.get("chamfer", 0) > max_chamfer(cfg, lay):
        raise ValueError("The datum chamfer can be %g mm at most in this size; a larger one runs into a hole."
                         % max_chamfer(cfg, lay))
    mb.Config, mb.Layout, mb.OrderCode = json.dumps(cfg), json.dumps(lay), order_code(cfg)
    mb.Label = "%s %s" % (cfg["vendor"], mb.OrderCode)
    mb.Height = max(b[5] for b in lay.values())
    size = std.catalogs()[cfg["vendor"]]["systems"][cfg["system"]]["sizes"][cfg["size"]]

    have = {p.Role: p for p in plates(mb) if p.Role != "custom"}
    gone = [p for r, p in have.items() if r not in lay]
    for role, _, _ in PLATES:
        if role not in lay:
            continue
        p = have.get(role) or new_plate(mb, ensure_side(mb, FIXED if role in FIXED_PLATES else MOVING), role)
        ch = 0.0 if role == "spacer_l" else cfg.get("chamfer", 0.0)     # the left block has no datum corner
        if p.Chamfer.Value != ch:
            p.Chamfer = ch
        box = json.dumps(lay[role])
        if p.Box != box:
            p.Box = box
        t, m = lay[role][5] - lay[role][4], 0
        if cfg.get("eyebolts") and role in ("a", "b"):
            opts = [x for x in (12, 16, 20, 24, 30, 36) if x <= size["eyebolt"] and x * 1.5 <= t]
            m = opts[-1] if opts else 0
        if p.Eyebolt != m:
            p.Eyebolt = m
    comps = {c.Key: c for c in components(mb) if c.Key}
    keys = set()
    for key, kind, prm, x, y, z, down in specs:
        keys.add(key)
        c = comps.get(key) or new_component(mb, ensure_side(mb, MOVING), kind, key)
        set_params(c, prm)
        c.X, c.Y, c.Z, c.Down = x, y, z, down
        for q in ("X", "Y", "D", "L", "D1", "HeadD", "HeadH"):
            c.setEditorMode(q, 1)
    gone += [c for k, c in comps.items() if k not in keys]
    from . import export
    for o in gone:
        if hasattr(o, "Role"):
            release(mb, o)
            export.drop_link(o)
    unground(doc, gone)
    for o in gone:
        doc.removeObject(o.Name)
    for c in components(mb):
        if not c.Key:
            c.touch()
    from . import sketches
    sketches.refresh(mb)
    relink(mb)
    arrange(mb)
    doc.recompute()
    for p in plates(mb):
        ln = export.link_of(p)
        if ln:
            ln.Placement = export.origin(p)
    relabel(mb)
    return mb


def add_components(mb, kind, prm, points, down, anchor, offset, into):
    upgrade(mb)
    asm = ensure_side(mb, MOVING)
    lay = json.loads(mb.Layout)
    out = []
    if into:                                       # fail before anything is created
        pl, face = anchor.split(":")
        z = (lay[pl][5] if face == "top" else lay[pl][4]) + (-offset if down else offset)
        auto_length(kind, prm["D"], z, down, lay[into])
    for x, y in points:
        c = new_component(mb, asm, kind)
        update_component(c, prm, x, y, down, anchor, offset, into)
        out.append(c)
    relink(mb)
    arrange(mb)
    mb.Document.recompute()
    relabel(mb)
    return out


def update_component(c, prm, x, y, down, anchor, offset, into):
    set_params(c, prm)
    c.X, c.Y, c.Down, c.Anchor, c.Offset, c.Into = x, y, down, anchor, offset, into


def cut_part(mb, src):
    upgrade(mb)
    if any(p.Role == "custom" and p.Source == src for p in plates(mb)):
        raise ValueError("This part is already cut by the mold base.")
    half = next((a for a in containers(src) if getattr(a, "MoldBaseSide", "") and a.MoldBase == mb.Name), None)
    if half is None:
        g = world(src)
        sh = Part.getShape(src).copy()
        sh.Placement = root_assembly(mb).getGlobalPlacement().inverse().multiply(g).multiply(
            src.Placement.inverse()).multiply(sh.Placement)
        zc = sh.BoundBox.Center.z
        half = ensure_side(mb, FIXED if zc > json.loads(mb.Layout)["a"][4] else MOVING)
    o = new_plate(mb, half, "custom")
    o.Source = src
    o.Label = src.Label + " (with holes)"
    relink(mb)
    arrange(mb)
    mb.Document.recompute()
    if App.GuiUp:
        src.ViewObject.Visibility = False
    return o


def release(mb, o):
    """Before o is deleted: the parts joined into it stand on their own again."""
    from . import join
    for q in list(getattr(o, "Merged", None) or []):
        join.separate(mb, q)


def remove_all(mb):
    doc = mb.Document
    halves = [a for a in (side_asm(mb, FIXED), side_asm(mb, MOVING)) if a is not None]
    objs = [o for o in members(mb) if o not in halves]
    unground(doc, objs + halves)
    for o in objs:
        doc.removeObject(o.Name)
    for a in halves:                         # keep a half that still holds the user's own parts
        if all(g.isDerivedFrom("Assembly::JointGroup") for g in a.Group):
            for g in list(a.Group):
                for j in list(g.Group):
                    doc.removeObject(j.Name)
                doc.removeObject(g.Name)
            doc.removeObject(a.Name)


# ------------------------------------------------------------------ hole groups and tables
def hole_groups(plate):
    """[(label, side, text, [(x,y),...])] grouped by identical text and side."""
    d = {}
    for h in plate.Holes:
        x, y, side, txt = [s.strip() for s in h.split("|")]
        d.setdefault((side, txt), []).append((float(x), float(y)))
    out = []
    for i, ((side, txt), pts) in enumerate(sorted(d.items(), key=lambda t: (t[0][0], t[0][1]))):
        out.append(("%s" % (chr(65 + i) if i < 26 else "A" + chr(39 + i)), side, txt, pts))
    return out


def bom(mb):
    rows = {}
    for p in solo(mb):
        if p.Role == "custom":
            k = (p.Label, "", "")
        else:
            b = json.loads(p.Box)
            k = (p.Label.replace(" Left", "").replace(" Right", ""),
                 "%g x %g x %g" % (b[1] - b[0], b[3] - b[2], b[5] - b[4]), "")
        rows[k] = rows.get(k, 0) + 1
    for c in components(mb):
        k = (KIND_LABEL[c.Kind], comp_name(c).replace(KIND_LABEL[c.Kind] + " ", ""), c.Note)
        rows[k] = rows.get(k, 0) + 1
    return [(k[0], k[1], n, k[2]) for k, n in rows.items()]

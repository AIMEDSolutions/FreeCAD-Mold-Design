# SPDX-License-Identifier: LGPL-2.1-or-later
# Copyright (c) 2026 Zaki ur Rahman

"""Gates (edge and submarine) and insert pockets."""
import json
import math

import FreeCAD as App
import Part

from . import model
from . import sketches as sk

V = App.Vector
EPS = 1e-4
UP = V(0, 0, 1)


def gates(mb):
    return [o for o in model.members(mb) if hasattr(o, "GateType")]


def pockets(mb):
    return [o for o in model.members(mb) if hasattr(o, "PocketShape")]


def cutters(mb):
    return sk.runners(mb) + gates(mb) + pockets(mb)


# ------------------------------------------------------------------ gate geometry
def runner_point(paths, p, z):
    """Nearest point of the runner centre lines, seen from above, at the parting face."""
    best = None
    for path in paths:
        zp = path.Edges[0].Vertexes[0].Z
        d, pts, _ = path.distToShape(Part.Vertex(V(p[0], p[1], zp)))
        if best is None or d < best[0]:
            best = (d, V(pts[0][0].x, pts[0][0].y, z))
    if best is None:
        raise ValueError("Make the runner first: the gate joins the cavity to the nearest runner.")
    return best


def edge_gate(p, r, width, thick, overlap, up):
    a = V(p.x, p.y, r.z)
    d = r - a
    d.normalize()
    s = d.cross(UP) * (width / 2.0)
    a = a - d * overlap
    f = Part.Face(Part.makePolygon([a - s, a + s, a + s + UP * thick * up, a - s + UP * thick * up, a - s]))
    return f.extrude(r - a)


def sub_tip(p, r, angle, up):
    """Tip of the tunnel. A point drawn below (or above) the parting face keeps its own height."""
    dist = math.hypot(p.x - r.x, p.y - r.y)
    if abs(p.z - r.z) > 0.05:
        up = 1 if p.z > r.z else -1
        ang = math.degrees(math.atan2(abs(p.z - r.z), dist))
        if not 15 <= ang <= 75:
            raise ValueError("The submarine gate at (%g, %g) would lie at %.0f degrees. Move the point, or end the runner "
                             "nearer or further away (15 to 75 degrees is possible)." % (p.x, p.y, ang))
        return V(p), up, ang
    return V(p.x, p.y, r.z + up * dist * math.tan(math.radians(angle))), up, angle


def sub_gate(tip, r, d, cone, up):
    ax = r - tip
    L = ax.Length + d + 10
    big = d + 2 * L * math.tan(math.radians(cone / 2.0))
    c = Part.makeCone(d / 2.0, big / 2.0, L, tip, ax)
    b = 4 * L
    half = Part.makeBox(b, b, b, V(r.x - b / 2, r.y - b / 2, r.z if up > 0 else r.z - b))
    return c.common(half)                      # nothing on the other side of the parting face


def gate_shape(o, z, paths):
    out = []
    up = 1 if o.Side == "cavity" else -1
    for q in json.loads(o.Points):
        p = V(*q)
        dist, r = runner_point(paths, p, z)
        if dist < 0.05:
            raise ValueError("The runner runs into the cavity at (%.4g, %.4g). End it 1 to 2 mm before, that gap is the gate."
                             % (p.x, p.y))
        if o.GateType == "edge":
            out.append(edge_gate(p, r, o.Width.Value, o.Thickness.Value, o.Overlap.Value, up))
        else:
            tip, u, _ = sub_tip(p, r, o.Angle.Value, up)
            out.append(sub_gate(tip, r, o.TipD.Value, o.Cone.Value, u))
    if not out:
        raise ValueError("The gate has no position.")
    s = out[0].multiFuse(out[1:]) if len(out) > 1 else out[0]
    if not s.isValid() or not s.Solids:
        raise ValueError("The gate could not be made with these sizes.")
    return s


def paths_of(mb):
    return [r.Path for r in sk.runners(mb) if not r.Path.isNull()]


# ------------------------------------------------------------------ cavity edges
def edge_mid(e, paths):
    """Middle of an edge; on a closed edge (round cavity) the point nearest to the runner."""
    if e.isClosed():
        if not paths:
            raise ValueError("Make the runner first: on a round edge the gate goes to the point nearest to the runner.")
        z = e.Vertexes[0].Z
        best = None
        for path in paths:
            m = path.copy()
            m.translate(V(0, 0, z - path.Edges[0].Vertexes[0].Z))
            d, pts, _ = e.distToShape(m)
            if best is None or d < best[0]:
                best = (d, pts[0][0])
        return best[1]
    return e.valueAt(e.getParameterByLength(e.Length / 2.0))


def find_edge(mb, pnt, parts=()):
    """Cavity edge under a picked 3D point. parts: the user's parts that are not cut yet."""
    root = model.root_assembly(mb)
    p = root.getGlobalPlacement().inverse().multVec(V(*pnt))
    cand = []
    for q in model.plates(mb):
        side = model.parent_assembly(q)
        if q.Role == "custom" and q.Source is not None:
            cand.append((0, q.Source.Name, model.custom_base(q), side))
        else:
            from . import export
            ln = export.link_of(q)
            if ln is not None:
                sh = Part.getShape(ln)
                if not sh.isNull():
                    cand.append((1, "", sh, side))
    for q in parts:
        half = next((a for a in model.containers(q) if getattr(a, "MoldBaseSide", "")), None)
        cand.append((0, q.Name, model.closed_part(mb, q), half))
    best = None
    for prio, name, sh, side in cand:
        if sh is None:
            continue
        c = side.Placement.inverse().multVec(p) if side is not None else p
        v = Part.Vertex(c)
        for i, e in enumerate(sh.Edges):
            bb = e.BoundBox
            bb.enlarge(1.0)
            if not bb.isInside(c):
                continue
            d = e.distToShape(v)[0]
            key = (round(d, 1), prio)
            if d < 1.0 and (best is None or key < best[0]):
                best = (key, dict(src=name, i=i, n=len(sh.Edges), len=round(e.Length, 4)), e)
    if best is None:
        return None
    m = edge_mid(best[2], paths_of(mb))
    return dict(best[1], p=[round(m.x, 5), round(m.y, 5), round(m.z, 5)])


def resolve_edge(mb, d):
    """Position of a remembered edge; it follows the insert, an edge of a plate file keeps its place."""
    src = mb.Document.getObject(d["src"]) if d["src"] else None
    if src is None:
        return d
    sh = model.closed_part(mb, src)
    if sh is None:
        return d
    paths, old = paths_of(mb), V(*d["p"])
    es, hit = sh.Edges, None
    if len(es) == d["n"]:
        hit = d["i"]
    else:                                      # edges were renumbered: only accept one at the same place
        near = [((edge_mid(e, paths) - old).Length, i) for i, e in enumerate(es)]
        if near and min(near)[0] < 1.0:
            hit = min(near)[1]
    if hit is None:
        App.Console.PrintWarning("Mold Base: a gate edge on %s was not found again, the gate stays where it was.\n" % src.Label)
        return d
    m = edge_mid(es[hit], paths)
    return dict(d, i=hit, n=len(es), len=round(es[hit].Length, 4), p=[round(m.x, 5), round(m.y, 5), round(m.z, 5)])


def points3(sh):
    out = []
    used = [v.Point for e in sh.Edges for v in e.Vertexes]
    pts = [v.Point for v in sh.Vertexes if not any((v.Point - u).Length < 1e-5 for u in used)]
    pts += [e.Curve.Center for e in sh.Edges if isinstance(e.Curve, Part.Circle) and e.isClosed()]
    for p in pts:
        q = [round(p.x, 5), round(p.y, 5), round(p.z, 5)]
        if q not in out:
            out.append(q)
    return out


def gate_points(mb, reference, edges):
    """(points, edges updated) from the sketch and the picked edges."""
    pts, new = [], [resolve_edge(mb, d) for d in edges]
    z = json.loads(mb.Layout)["a"][4]
    for d in new:
        pts.append(d["p"][:2] + [z])
    if reference:
        sh = sk.closed_shape(mb, reference)
        if sh is not None:
            lay = json.loads(mb.Layout)
            for q in points3(sh):              # only a height inside the A or B plate is meant as a depth
                pts.append(q if lay["b"][4] < q[2] < lay["a"][5] else [q[0], q[1], z])
    return pts, new


# ------------------------------------------------------------------ pocket geometry
def rounded_rect(x, y, r, z):
    a, b = x / 2.0, y / 2.0
    r = min(r, a - 0.01, b - 0.01)
    if r < 0.01:
        return Part.makePolygon([V(-a, -b, z), V(a, -b, z), V(a, b, z), V(-a, b, z), V(-a, -b, z)])
    es = []
    k = r * (1 - math.sqrt(0.5))
    cs = [((a - r, -b), (a, -b + r), (a - k, -b + k)), ((a, b - r), (a - r, b), (a - k, b - k)),
          ((-a + r, b), (-a, b - r), (-a + k, b - k)), ((-a, -b + r), (-a + r, -b), (-a + k, -b + k))]
    for i, (p, q, m) in enumerate(cs):
        es.append(Part.Arc(V(p[0], p[1], z), V(m[0], m[1], z), V(q[0], q[1], z)).toShape())
        n = cs[(i + 1) % 4][0]
        if math.hypot(n[0] - q[0], n[1] - q[1]) > 1e-6:
            es.append(Part.makeLine(V(q[0], q[1], z), V(n[0], n[1], z)))
    return Part.Wire(es)


def pocket_tool(shape, x, y, r, taper, depth, z, up):
    """One pocket at the origin; full size at the parting side, taper makes it smaller towards the bottom."""
    t = depth * math.tan(math.radians(taper))
    if min(x, y if shape == "rect" else x) - 2 * t < 1:
        raise ValueError("With this taper the pocket closes before it reaches its depth.")
    if shape == "round":
        if t < 1e-6:
            return Part.makeCylinder(x / 2.0, depth, V(0, 0, z), V(0, 0, up))
        return Part.makeCone(x / 2.0, x / 2.0 - t, depth, V(0, 0, z), V(0, 0, up))
    if 2 * r > min(x, y) + EPS:
        raise ValueError("The corner radius is too large for this pocket.")
    w = rounded_rect(x, y, r, z)
    if t < 1e-6:
        return Part.Face(w).extrude(V(0, 0, up * depth))
    rb = 0 if r < 0.01 else max(r - t, 0.05)
    return Part.makeLoft([w, rounded_rect(x - 2 * t, y - 2 * t, rb, z + up * depth)], True, True)


def pocket_shape(o, lay):
    if o.Plate not in lay:
        raise ValueError("This mold base has no %s." % model.PLATE_LABEL[o.Plate])
    b = lay[o.Plate]
    up = 1 if o.Plate == "a" else -1
    z = b[4] if up > 0 else b[5]
    t = b[5] - b[4]
    depth = t + 1 if o.Through else o.Depth.Value
    one = pocket_tool(o.PocketShape, o.SizeX.Value, o.SizeY.Value, o.Radius.Value, o.Taper.Value, depth, z, up)
    out = []
    for x, y in json.loads(o.Points):
        s = one.copy()
        s.translate(V(x, y, 0))
        out.append(s)
    return out[0].multiFuse(out[1:]) if len(out) > 1 else out[0]


def check_pocket(mb, o, lay, sh):
    """Reasons why this pocket cannot be machined into its plate."""
    b, bb = lay[o.Plate], sh.BoundBox
    if bb.XMin < b[0] + 1 or bb.XMax > b[1] - 1 or bb.YMin < b[2] + 1 or bb.YMax > b[3] - 1:
        raise ValueError("The pocket does not fit in the %s (%g x %g mm)." % (model.PLATE_LABEL[o.Plate], b[1] - b[0], b[3] - b[2]))
    if not o.Through and o.Depth.Value >= b[5] - b[4]:
        raise ValueError("The pocket is as deep as the plate (%g mm). Use 'Through the plate' if that is wanted."
                         % (b[5] - b[4]))
    slab = Part.makeBox(b[1] - b[0], b[3] - b[2], b[5] - b[4], V(b[0], b[2], b[4]))
    cut = sh.common(slab)
    hit = sorted({model.KIND_LABEL[c.Kind] for c in model.components(mb) if c.Key and c.Shape.BoundBox.intersect(cut.BoundBox)
                  and c.Shape.common(cut).Volume > 0.01})
    if hit:
        raise ValueError("The pocket runs into: %s.\nMake it smaller, shallower or move it." % ", ".join(hit))


def pocket_name(o):
    d = "through" if o.Through else "%g deep" % o.Depth.Value
    t = ", taper %g deg" % o.Taper.Value if o.Taper.Value > 0 else ""
    if o.PocketShape == "round":
        return "Pocket D%g, %s%s" % (o.SizeX.Value, d, t)
    return "Pocket %g x %g, %s, R%g%s" % (o.SizeX.Value, o.SizeY.Value, d, o.Radius.Value, t)


# ------------------------------------------------------------------ objects
class Gate(model._Base):
    def __init__(self, o):
        super().__init__(o)
        L = "App::PropertyLength"
        model._props(o, sk.REF + [("App::PropertyString", "Edges", "Source", "Picked cavity edges (JSON)", "[]"),
                                  ("App::PropertyString", "Points", "Source", "", "[]"),
                                  (model.LINKS, "RunnerLinks", "Source", "", None),
                                  ("App::PropertyString", "GateType", "Gate", "edge or submarine", "edge"),
                                  (L, "Width", "Gate", "Edge gate width", 3), (L, "Thickness", "Gate", "Edge gate thickness", 1),
                                  (L, "Overlap", "Gate", "How far the edge gate reaches into the cavity", 0.3),
                                  (L, "TipD", "Gate", "Submarine gate: tip diameter", 1.2),
                                  ("App::PropertyAngle", "Cone", "Gate", "Submarine gate: full cone angle", 20),
                                  ("App::PropertyAngle", "Angle", "Gate", "Submarine gate: angle to the parting face", 45),
                                  ("App::PropertyString", "Side", "Gate", "core or cavity", "core")])
        sk._hide(o)
        for p in ("Edges", "Points", "RunnerLinks"):
            o.setEditorMode(p, 2)
        for p in ("GateType", "Side"):
            o.setEditorMode(p, 1)

    def execute(self, o):
        mb = model.controller(o)
        if not mb:
            return
        o.Shape = gate_shape(o, json.loads(mb.Layout)["a"][4], [r.Path for r in o.RunnerLinks if not r.Path.isNull()])
        o.Placement = App.Placement()


class Pocket(model._Base):
    def __init__(self, o):
        super().__init__(o)
        L = "App::PropertyLength"
        model._props(o, [("App::PropertyString", "MoldBase", "Pocket", "", ""),
                         ("App::PropertyString", "PocketShape", "Pocket", "rect or round", "rect"),
                         ("App::PropertyString", "Plate", "Pocket", "a or b", "b"),
                         ("App::PropertyString", "Targets", "Pocket", "", "b"),
                         (L, "SizeX", "Pocket", "Length in X, or diameter", 100), (L, "SizeY", "Pocket", "Length in Y", 100),
                         (L, "Depth", "Pocket", "", 30), ("App::PropertyBool", "Through", "Pocket", "", False),
                         (L, "Radius", "Pocket", "Corner radius", 10),
                         ("App::PropertyAngle", "Taper", "Pocket", "Taper of each side", 0),
                         ("App::PropertyString", "Points", "Pocket", "", "[[0, 0]]"),
                         ("App::PropertyString", "NoteText", "Pocket", "", "")])
        for p in ("MoldBase", "Targets", "Points", "NoteText"):
            o.setEditorMode(p, 2)
        for p in ("PocketShape", "Plate"):
            o.setEditorMode(p, 1)

    def execute(self, o):
        mb = model.controller(o)
        if not mb:
            return
        lay = json.loads(mb.Layout)
        o.Shape = pocket_shape(o, lay)
        o.Placement = App.Placement()
        try:
            check_pocket(mb, o, lay, o.Shape)
        except ValueError as e:
            App.Console.PrintWarning("%s: %s\n" % (o.Label, e))
        o.NoteText = "%s  at %s" % (pocket_name(o), "  ".join("(%g, %g)" % tuple(p) for p in json.loads(o.Points)))


class _Draft:
    """Values of a dialog in the form of an object, to test them before anything is changed."""
    def __init__(self, **k):
        for n, v in k.items():
            setattr(self, n, _Q(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else v)


class _Q:
    def __init__(self, v):
        self.Value = v


def _new(mb, name, cls, view, side):
    o = model.ensure_side(mb, side).newObject("Part::FeaturePython", name)
    cls(o)
    o.MoldBase = mb.Name
    model._view(o, view, (0.98, 0.75, 0.10))
    return o


def set_gate(mb, o, entry, edges, values, inserts=()):
    """values: GateType, Width, Thickness, Overlap, TipD, Cone, Angle, Side. Returns (object, warnings)."""
    z = json.loads(mb.Layout)["a"][4]
    for d in edges:
        if abs(d["p"][2] - z) > 0.1:
            raise ValueError("An edge at height %.4g is not on the parting face (%g).\nPick the cavity edge that lies on the "
                             "parting face." % (d["p"][2], z))
    pts, edges = gate_points(mb, entry, edges)
    if not pts:
        raise ValueError("Pick a cavity edge, or choose a sketch with a point for every gate.")
    if values["GateType"] == "edge":
        pts = [[p[0], p[1], z] for p in pts]
    paths = paths_of(mb)
    test = _Draft(Points=json.dumps(pts), **values)
    gate_shape(test, z, paths)
    warn = gate_warnings(mb, test, z, paths, inserts)
    model.upgrade(mb)
    for p in inserts:
        model.cut_part(mb, p)
    o = o or _new(mb, "Gate", Gate, "GateView", model.MOVING)
    o.Reference = sk._entry(entry) if entry else ""
    o.SketchName = entry["label"] if entry else ""
    o.Edges, o.Points = json.dumps(edges), json.dumps(pts)
    for k, v in values.items():
        setattr(o, k, v)
    o.SketchState = o.Points
    o.Label = "Edge gate %g x %g" % (values["Width"], values["Thickness"]) if values["GateType"] == "edge" else \
        "Submarine gate D%g" % values["TipD"]
    o.touch()
    sk._finish(mb)
    if App.GuiUp and entry and entry["obj"].ViewObject:
        entry["obj"].ViewObject.Visibility = False
    return o, warn


def gate_warnings(mb, g, z, paths, inserts):
    out = []
    solids = [(p.Label, model.custom_base(p)) for p in model.plates(mb) if p.Role == "custom"]
    solids += [(p.Label, model.closed_part(mb, p)) for p in inserts]
    up = 1 if g.Side == "cavity" else -1
    for q in json.loads(g.Points):
        p = V(*q)
        dist, r = runner_point(paths, p, z)
        if g.GateType == "edge":
            land = min(Part.Vertex(V(p.x, p.y, z)).distToShape(s.Shape)[0] for s in sk.runners(mb))
            if land < 0.3:
                out.append("At (%.4g, %.4g) the runner almost touches the cavity (%.2g mm). End it 1 to 2 mm before."
                           % (p.x, p.y, land))
            elif land > 5:
                out.append("At (%.4g, %.4g) the gate is %.3g mm long. Bring the runner nearer for a short gate." % (p.x, p.y, land))
        else:
            tip, _, ang = sub_tip(p, r, g.Angle.Value, up)
            for lab, s in solids:
                if s is not None and s.isInside(tip, 1e-3, False):
                    out.append("The tip at (%.4g, %.4g), %.3g mm from the parting face, is still inside the steel of %s and does "
                               "not reach the cavity. Move the point further into the cavity or change the angle."
                               % (tip.x, tip.y, abs(tip.z - z), lab))
    return out


def set_pocket(mb, o, values, points):
    """values: PocketShape, Plate, SizeX, SizeY, Depth, Through, Radius, Taper."""
    lay = json.loads(mb.Layout)
    test = _Draft(Points=json.dumps(points), **values)
    check_pocket(mb, test, lay, pocket_shape(test, lay))
    model.upgrade(mb)
    side = model.FIXED if values["Plate"] == "a" else model.MOVING
    fresh = o is None
    o = o or _new(mb, "InsertPocket", Pocket, "PocketView", side)
    for k, v in values.items():
        setattr(o, k, v)
    o.Targets, o.Points = values["Plate"], json.dumps(points)
    o.Label = "%s - %s" % (pocket_name(o), model.PLATE_LABEL[o.Plate])
    a = model.ensure_side(mb, side)
    if model.parent_assembly(o) != a:
        a.addObject(o)
    o.touch()
    sk._finish(mb)
    if fresh and App.GuiUp:
        o.ViewObject.Visibility = False        # it would fill the pocket on the screen
    return o


# ------------------------------------------------------------------ following changes
def gate_changed(mb, g):
    pts, _ = gate_points(mb, json.loads(g.Reference) if g.Reference else None, json.loads(g.Edges))
    if g.GateType == "edge":
        z = json.loads(mb.Layout)["a"][4]
        pts = [[p[0], p[1], z] for p in pts]
    return pts if pts and json.dumps(pts) != g.Points else None


def refresh(mb):
    for g in gates(mb):
        pts = gate_changed(mb, g)
        if pts:
            _, edges = gate_points(mb, None, json.loads(g.Edges))
            g.Edges, g.Points = json.dumps(edges), json.dumps(pts)
            g.SketchState = g.Points
        g.touch()
    for p in pockets(mb):
        p.touch()

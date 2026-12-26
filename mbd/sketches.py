# SPDX-License-Identifier: LGPL-2.1-or-later
# Copyright (c) 2026 Zaki ur Rahman

"""Runners and ejector pins that follow a sketch.

The sketch is remembered by its path in the assembly, not by a link: a sketch drawn on a plate that the runner cuts
would otherwise be a circular dependency. A document observer notices changes and updates runner and pins."""
import hashlib
import json
import math

import FreeCAD as App
import Part

from . import model, std

V = App.Vector
EPS = 1e-4
SECTIONS = [("trapezoid", "Trapezoid"), ("round", "Round (half in each side)"), ("half", "Half round")]


# ------------------------------------------------------------------ finding and reading sketches
def is_sketch(o):
    return o.isDerivedFrom("Part::Part2DObject")


def _children(o):
    t = o.getLinkedObject(True) if o.isDerivedFrom("App::Link") else o
    return t, [k for k in getattr(t, "Group", []) if not k.isDerivedFrom("Assembly::JointGroup")]


def _walk(o, path, where, depth=0):
    t, kids = _children(o)
    if t is not None and is_sketch(t):
        yield dict(label="%s  (%s)" % (t.Label, where), sub=path, obj=t)
        return
    if depth > 7:
        return
    for k in kids:
        yield from _walk(k, path + k.Name + ".", where if k.isDerivedFrom("App::DocumentObjectGroup") or is_sketch(k)
                         else k.Label.replace(" (part file)", ""), depth + 1)


def available(mb):
    """Every sketch that can be reached from the assembly, also inside linked part files."""
    root = model.root_assembly(mb)
    out = [dict(e, top=root.Name) for e in _walk(root, "", root.Label)]
    seen = {id(e["obj"]) for e in out}
    for o in mb.Document.RootObjects:
        if o != root and not o.isDerivedFrom("TechDraw::DrawPage"):
            out += [dict(e, top=o.Name) for e in _walk(o, "", "outside the assembly") if id(e["obj"]) not in seen]
    return out


def closed_shape(mb, ref):
    """Shape of the sketch in the coordinates of the closed mold, or None if the sketch is gone."""
    doc = mb.Document
    top = doc.getObject(ref["top"])
    if top is None:
        return None
    try:
        sh = Part.getShape(top, ref["sub"], needSubElement=False)
    except Exception:
        return None
    if sh is None or sh.isNull():
        return None
    root = model.root_assembly(mb)
    if top == root:
        frame = root.Placement
        half = doc.getObject(ref["sub"].split(".")[0])
        if half is not None and getattr(half, "MoldBaseSide", ""):
            frame = frame.multiply(half.Placement)          # undo the opening of the mold
    else:
        frame = root.getGlobalPlacement()
    sh = sh.copy()
    sh.Placement = frame.inverse().multiply(sh.Placement)
    return sh


def points_of(sh):
    """Free points and circle centres."""
    used = [v.Point for e in sh.Edges for v in e.Vertexes]
    pts = [v.Point for v in sh.Vertexes if not any((v.Point - u).Length < 1e-5 for u in used)]
    pts += [e.Curve.Center for e in sh.Edges if isinstance(e.Curve, Part.Circle) and e.isClosed()]
    out = []
    for p in pts:
        if not any(math.hypot(p.x - q[0], p.y - q[1]) < 1e-3 for q in out):
            out.append((round(p.x, 5), round(p.y, 5)))
    return out


def _sig(sh):
    v = []
    for e in sh.Edges:
        a, b = e.ParameterRange
        v += [tuple(e.valueAt(a + (b - a) * i / 4.0)) for i in range(5)]
    v += [tuple(x.Point) for x in sh.Vertexes]
    return hashlib.md5(repr([[round(c, 4) + 0.0 for c in p] for p in v]).encode()).hexdigest()


# ------------------------------------------------------------------ runner geometry
def section_name(o):
    s = dict(SECTIONS)[o.Section].split(" (")[0]
    if o.Section == "trapezoid":
        return "%s %g x %g, %g deg" % (s, o.Width.Value, o.Depth.Value, o.Angle.Value)
    return "%s D%g" % (s, o.Width.Value)


def check_section(section, w, h, ang):
    if section == "trapezoid" and w - 2 * h * math.tan(math.radians(ang)) < 0.5:
        raise ValueError("With this depth and angle the trapezoid closes to a point. "
                         "Make it wider, shallower, or reduce the angle.")


def runner_shape(path, z, section, w, h, ang, up, rounded):
    """Solid of all runner branches. path lies in a horizontal plane; z is the parting face."""
    check_section(section, w, h, ang)
    r = w / 2.0
    sg = 1.0 if up else -1.0
    zs = [e.valueAt(e.FirstParameter + (e.LastParameter - e.FirstParameter) * t).z for e in path.Edges for t in (0, .3, .7, 1)]
    if not zs:
        raise ValueError("The sketch has no lines. Draw the runner as lines or arcs.")
    if max(zs) - min(zs) > 1e-3:
        raise ValueError("The runner sketch must be parallel to the parting face.")
    mv = V(0, 0, z - zs[0])

    def face(p, t):
        """Section at p, square to the direction t."""
        s = V(t.y, -t.x, 0).normalize()
        zz = V(0, 0, sg)
        if section == "trapezoid":
            b = r - h * math.tan(math.radians(ang))
            pts = [p - s * r, p + s * r, p + s * b + zz * h, p - s * b + zz * h]
            return Part.Face(Part.makePolygon(pts + [pts[0]]))
        if section == "round":
            return Part.Face(Part.Wire(Part.Circle(p, V(t), r).toShape()))
        arc = Part.Arc(p - s * r, p + zz * r, p + s * r).toShape()
        return Part.Face(Part.Wire([arc, Part.makeLine(p + s * r, p - s * r)]))

    def cap(p):
        if section == "trapezoid":
            return Part.makeCone(r, r - h * math.tan(math.radians(ang)), h, p, V(0, 0, sg))
        if section == "round":
            return Part.makeSphere(r, p)
        return Part.makeSphere(r, p, V(0, 0, sg), 0, 90, 360)

    ends, solids = [], []
    for e in path.Edges:
        a, b = e.ParameterRange
        pa, pb = e.valueAt(a) + mv, e.valueAt(b) + mv
        t = e.tangentAt(a)
        if isinstance(e.Curve, (Part.Line, Part.LineSegment)):
            solids.append(face(pa, pb - pa).extrude(pb - pa))
        elif isinstance(e.Curve, Part.Circle):
            c = e.Curve.Center + mv
            if e.Curve.Radius <= r:
                raise ValueError("An arc in the sketch is too tight for this runner width.")
            d = 1 if (pa - c).cross(t).z > 0 else -1
            solids.append(face(pa, t).revolve(c, V(0, 0, d), math.degrees(e.Length / e.Curve.Radius)))
        else:
            ed = e.copy()
            ed.translate(mv)
            ps = Part.BRepOffsetAPI.MakePipeShell(Part.Wire([ed]))
            ps.setBiNormalMode(V(0, 0, 1))
            ps.add(face(pa, t).OuterWire)
            ps.build()
            ps.makeSolid()
            solids.append(ps.shape())
        if not e.isClosed():
            ends += [pa, pb]
    caps = []
    for i, p in enumerate(ends):
        n = sum(1 for q in ends if (q - p).Length < 1e-3)
        if (rounded or n > 1) and not any((q - p).Length < 1e-3 for q in caps):
            caps.append(p)
    solids += [cap(p) for p in caps]
    for s in solids:
        if s.Volume < 0:
            s.reverse()
    out = solids[0].multiFuse(solids[1:]) if len(solids) > 1 else solids[0]
    try:
        out = out.removeSplitter()
    except Exception:
        pass
    if not out.isValid() or not out.Solids:
        raise ValueError("The runner could not be made from this sketch. Look for lines that lie on top of each other.")
    return out


# ------------------------------------------------------------------ objects
REF = [("App::PropertyString", "MoldBase", "Source", "", ""),
       ("App::PropertyString", "Reference", "Source", "Path of the sketch (JSON)", ""),
       ("App::PropertyString", "SketchName", "Source", "Sketch it follows", ""),
       ("App::PropertyString", "SketchState", "Source", "", "")]


def _hide(o):
    for p in ("MoldBase", "Reference", "SketchState"):
        o.setEditorMode(p, 2)
    o.setEditorMode("SketchName", 1)


class Runner(model._Base):
    def __init__(self, o):
        super().__init__(o)
        L = "App::PropertyLength"
        model._props(o, REF + [("Part::PropertyPartShape", "Path", "Source", "", None),
                               ("App::PropertyString", "Section", "Runner", "trapezoid, round or half", "trapezoid"),
                               (L, "Width", "Runner", "Width at the parting face, or diameter", 6), (L, "Depth", "Runner", "", 5),
                               ("App::PropertyAngle", "Angle", "Runner", "Angle of each side", 10),
                               ("App::PropertyString", "Side", "Runner", "core or cavity", "core"),
                               ("App::PropertyBool", "RoundedEnds", "Runner", "Rounded ends, as left by the cutter", True)])
        _hide(o)
        o.setEditorMode("Path", 2)
        for p in ("Section", "Side"):
            o.setEditorMode(p, 1)

    def execute(self, o):
        mb = model.controller(o)
        if not mb or o.Path.isNull():
            return
        z = json.loads(mb.Layout)["a"][4]
        o.Shape = runner_shape(o.Path, z, o.Section, o.Width.Value, o.Depth.Value, o.Angle.Value, o.Side == "cavity",
                               o.RoundedEnds)
        o.Placement = App.Placement()


class PinSet(model._Base):
    def __init__(self, o):
        super().__init__(o)
        L = "App::PropertyLength"
        model._props(o, REF + [("App::PropertyString", "Points", "Pins", "", "[]"), (L, "D", "Pins", "Pin diameter", 6),
                               ("App::PropertyString", "InsertState", "Pins", "", ""),
                               ("App::PropertyString", "Standard", "Pins", "Head standard", "DIN"),
                               (L, "HeadD", "Pins", "Own head diameter", 0), (L, "HeadH", "Pins", "Own head height", 0),
                               ("App::PropertyString", "End", "Pins", "surface, parting or manual", "surface"),
                               (L, "Length", "Pins", "Length when set by hand", 100),
                               ("App::PropertyDistance", "Extra", "Pins", "Added to the automatic length", 0)])
        _hide(o)
        o.setEditorMode("Points", 2)
        o.setEditorMode("InsertState", 2)
        for p in ("D", "End", "Length", "Extra", "Standard", "HeadD", "HeadH"):
            o.setEditorMode(p, 1)

    def execute(self, o):
        pass


def runners(mb):
    return [o for o in model.members(mb) if hasattr(o, "Section") and hasattr(o, "Path")]


def pinsets(mb):
    return [o for o in model.members(mb) if hasattr(o, "Points") and hasattr(o, "End")]


def pins_of(s):
    return [c for c in s.Document.Objects if getattr(c, "Set", "") == s.Name and hasattr(c, "Kind")]


# ------------------------------------------------------------------ pins
def pin_end(mb, lay, inserts, x, y, d, end):
    """(z of the pin tip, name of the part it ends in, '' for a plate)."""
    inside = lambda k: k in lay and lay[k][0] < x < lay[k][1] and lay[k][2] < y < lay[k][3]
    if not inside("b"):
        raise ValueError("The point (%g, %g) is outside the B plate." % (x, y))
    z, part = lay["a"][4], ""
    if end != "surface":
        return z, part
    best = None
    rim = [(0, 0)] + [(d * 0.5 * math.cos(i * math.pi / 4), d * 0.5 * math.sin(i * math.pi / 4)) for i in range(8)]
    for p, base in inserts:
        tops = [s[1] for s in (model.span_in_solid(V(x + a, y + b, 0), V(0, 0, 1), base) for a, b in rim) if s]
        if tops and (best is None or max(tops) > best[0]):
            best = (max(tops), p.Name)
    # an insert decides where the pin ends (also below the parting face); without one it is the parting face
    return best if best else (z, part)


def _inserts(mb):
    """[(cut part, its uncut shape)] on the core side."""
    out = []
    for p in model.plates(mb):
        if p.Role == "custom" and model.side_of(p, {}) == model.MOVING:
            b = model.custom_base(p)
            if b is not None:
                out.append((p, b))
    return out


def _insert_state(ins):
    f = lambda b: [round(v, 3) + 0.0 for v in (b.XMin, b.XMax, b.YMin, b.YMax, b.ZMin, b.ZMax)]
    return repr([(p.Name, f(b.BoundBox), len(b.Faces), round(b.Area, 2)) for p, b in ins])


def pin_head(standard, d, hd=0, hh=0):
    t = std.EJECTOR_STD.get(standard)
    if t is None:
        if hd <= d or hh <= 0:
            raise ValueError("Give the head diameter (larger than the pin) and the head height.")
        return hd, hh
    h = next((h for k, h in t.items() if abs(k - d) < 1e-6), None)
    if h is None:
        raise ValueError("D%g is not a size of the %s standard. Choose 'Own head size' for it." % (d, standard))
    return h


def sync_pins(s, strict):
    """Make the pins of a set match its points. strict: raise on points outside the plates, else skip them."""
    mb = model.controller(s)
    lay = json.loads(mb.Layout)
    pts = [tuple(p) for p in json.loads(s.Points)]
    d = s.D.Value
    head = pin_head(s.Standard, d, s.HeadD.Value, s.HeadH.Value)
    ins = _inserts(mb) if s.End == "surface" else []
    s.InsertState = _insert_state(ins)
    r, z0, todo = lay["retainer"], lay["retainer"][4], []
    for x, y in pts:
        try:
            m = head[0] / 2.0
            if not (r[0] + m < x < r[1] - m and r[2] + m < y < r[3] - m):
                raise ValueError("The point (%g, %g) is outside the ejector plate, a pin cannot sit there." % (x, y))
            z, part = pin_end(mb, lay, ins, x, y, d, s.End)
            L = s.Length.Value if s.End == "manual" else z - z0 + s.Extra.Value
            if L <= head[1]:
                raise ValueError("The pin at (%g, %g) would have no length." % (x, y))
            todo.append((x, y, L, part))
        except ValueError as e:
            if strict:
                raise
            App.Console.PrintWarning("%s: %s Pin skipped.\n" % (s.Label, e))
    have = pins_of(s)
    side = model.ensure_side(mb, model.MOVING)
    for i, (x, y, L, part) in enumerate(todo):
        if i < len(have):
            c = have[i]
        else:
            c = model.new_component(mb, side, "ejector_pin")
            c.addProperty("App::PropertyString", "Set", "Component", "Sketch pin set")
            c.addProperty("App::PropertyString", "Tip", "Component", "Part the pin ends in")
            c.setEditorMode("Set", 2)
            c.setEditorMode("Tip", 2)
            c.Set = s.Name
        model.set_params(c, dict(D=d, L=round(L, 3), HeadD=head[0], HeadH=head[1],
                                 Note=std.ejector_note(s.Standard, round(L, 3))))
        for k, v in (("Down", False), ("Anchor", "retainer:bottom"), ("Into", ""), ("Tip", part)):
            if getattr(c, k) != v:
                setattr(c, k, v)
        for k, v in (("X", x), ("Y", y), ("Offset", 0.0)):
            if abs(getattr(c, k).Value - v) > 1e-6:
                setattr(c, k, v)
        for q in ("X", "Y", "D", "L", "HeadD", "HeadH", "Offset"):
            c.setEditorMode(q, 1)
    for c in have[len(todo):]:
        s.Document.removeObject(c.Name)


# ------------------------------------------------------------------ keeping up with the sketches
def _read(mb, o, ref):
    sh = closed_shape(mb, ref)
    if sh is None:
        return False
    sig = _sig(sh)
    if sig == o.SketchState:
        return False
    if hasattr(o, "Path"):
        if not sh.Edges:
            return False
        o.Path = Part.makeCompound([e.copy() for e in sh.Edges])
    else:
        o.Points = json.dumps(points_of(sh))
    o.SketchState = sig
    return True


def needs_refresh(mb):
    for o in runners(mb) + pinsets(mb):
        sh = closed_shape(mb, json.loads(o.Reference))
        if sh is not None and _sig(sh) != o.SketchState:
            return True
    from . import features
    if any(features.gate_changed(mb, g) for g in features.gates(mb)):
        return True
    auto = [s for s in pinsets(mb) if s.End == "surface"]
    if auto:
        st = _insert_state(_inserts(mb))
        return any(s.InsertState != st for s in auto)
    return False


def refresh(mb, strict=False):
    """Re-read the sketches and bring runners and pins up to date. Does not recompute."""
    for o in runners(mb) + pinsets(mb):
        _read(mb, o, json.loads(o.Reference))
    for r in runners(mb):
        r.touch()
    from . import features
    features.refresh(mb)
    for s in pinsets(mb):
        sync_pins(s, strict)


def _finish(mb):
    model.relink(mb)
    model.arrange(mb)
    mb.Document.recompute()
    model.relabel(mb)


def _new(mb, name, cls, view):
    o = model.ensure_side(mb, model.MOVING).newObject("Part::FeaturePython" if cls is Runner else "App::FeaturePython", name)
    cls(o)
    o.MoldBase = mb.Name
    model._view(o, view, (0.98, 0.75, 0.10) if cls is Runner else None)
    return o


def _entry(e):
    return json.dumps(dict(top=e["top"], sub=e["sub"]))


def set_runner(mb, o, entry, section, width, depth, angle, side, rounded, inserts=()):
    """Create (o=None) or change a runner. entry: item of available()."""
    sh = closed_shape(mb, entry)
    if sh is None:
        raise ValueError("The sketch could not be read.")
    runner_shape(sh, json.loads(mb.Layout)["a"][4], section, width, depth, angle, side == "cavity", rounded)   # check first
    model.upgrade(mb)
    for p in inserts:
        model.cut_part(mb, p)
    o = o or _new(mb, "Runner", Runner, "RunnerView")
    o.Reference, o.SketchName, o.SketchState = _entry(entry), entry["label"], ""
    o.Section, o.Width, o.Depth, o.Angle, o.Side, o.RoundedEnds = section, width, depth, angle, side, rounded
    _read(mb, o, entry)
    o.Label = "Runner " + section_name(o)
    o.touch()
    _finish(mb)
    if App.GuiUp and entry["obj"].ViewObject:
        entry["obj"].ViewObject.Visibility = False
    return o


def set_pins(mb, o, entry, d, end, length, extra, inserts=(), standard="JIS", head=(0, 0)):
    sh = closed_shape(mb, entry)
    if sh is None:
        raise ValueError("The sketch could not be read.")
    pts = points_of(sh)
    if not pts:
        raise ValueError("This sketch has no points. Use the Point tool in the sketch (circles count with their centre).")
    pin_head(standard, d, *head)
    model.upgrade(mb)
    for p in inserts:
        model.cut_part(mb, p)
    o = o or _new(mb, "EjectorPins", PinSet, "PinSetView")
    o.Reference, o.SketchName = _entry(entry), entry["label"]
    o.Points, o.SketchState = json.dumps(pts), _sig(sh)
    o.D, o.End, o.Length, o.Extra = d, end, length, extra
    o.Standard, o.HeadD, o.HeadH = standard, head[0], head[1]
    sync_pins(o, True)
    o.Label = "Ejector pins D%g - %s" % (d, entry["obj"].Label)
    _finish(mb)
    return o


class _Observer:
    """After any recompute: update runners and pins whose sketch changed."""
    waiting = False

    def slotRecomputedDocument(self, doc):
        if not App.GuiUp or self.waiting:
            return
        from PySide import QtCore
        self.waiting = True
        QtCore.QTimer.singleShot(50, self.run)

    def run(self):
        import FreeCADGui as Gui
        from PySide import QtCore
        try:
            editing = any(Gui.getDocument(n).getInEdit() for n in App.listDocuments())
        except Exception:
            editing = False
        if editing:                      # wait until the sketch is closed
            QtCore.QTimer.singleShot(700, self.run)
            return
        try:
            for d in list(App.listDocuments().values()):
                for mb in [o for o in d.Objects if hasattr(o, "OrderCode") and hasattr(o, "Config")]:
                    from . import features
                    if not (features.cutters(mb) or pinsets(mb)) or not needs_refresh(mb):
                        continue
                    act = App.ActiveDocument.Name if App.ActiveDocument else None
                    d.openTransaction("Update from sketch")
                    try:
                        refresh(mb)
                        _finish(mb)
                        d.commitTransaction()
                    except Exception as e:
                        d.abortTransaction()
                        App.Console.PrintError("Mold Base: update from sketch failed: %s\n" % e)
                    if act in App.listDocuments():
                        App.setActiveDocument(act)
                    from . import gui
                    gui.warn_stale(mb)
        finally:
            self.waiting = False


_observer = None


def watch():
    global _observer
    if _observer is None:
        _observer = _Observer()
        App.addDocumentObserver(_observer)

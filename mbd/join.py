# SPDX-License-Identifier: LGPL-2.1-or-later
# Copyright (c) 2026 Zaki ur Rahman

"""Joining parts (one part becomes a piece of another) and the steps written into part files.

A part file keeps its own features. What the mold base adds is held in up to three marked boolean steps:
room (cuts the place of a joined part), join (adds the joined parts) and holes (screws, pins, runners, gates).
Updating changes only the shapes behind these steps, so nothing piles up and everything can be taken out again."""
import os

import FreeCAD as App
import Part

from . import model

STEPS = (("room", "Cut", "Place of joined parts"), ("join", "Fuse", "Joined parts"), ("holes", "Cut", "Holes from mold base"))


# ------------------------------------------------------------------ the steps in a part file
def steps(body):
    return [o for o in body.Group if hasattr(o, "MoldBaseStep")]


def own_features(body):
    """Features made by the user, not by this workbench."""
    return [o for o in body.Group if o.isDerivedFrom("PartDesign::Feature") and not hasattr(o, "MoldBaseStep")
            and not o.isDerivedFrom("PartDesign::FeatureBase")]


def _tool(bo):
    tb = next(iter(bo.Group), None)
    return tb, (tb.BaseFeature if tb is not None else None)


def _show_tip(body):
    if App.GuiUp:
        for f in body.Group:
            if f.isDerivedFrom("PartDesign::Feature"):
                f.ViewObject.Visibility = f == body.Tip


def _color(o):
    vo = getattr(o, "ViewObject", None)
    return vo.ShapeColor if vo is not None and hasattr(vo, "ShapeColor") else None


def _drop_step(d, body, bo):
    tb, src = _tool(bo)
    body.removeObject(bo)
    d.removeObject(bo.Name)
    if tb is not None:
        for f in list(tb.Group):
            tb.removeObject(f)
            d.removeObject(f.Name)
        d.removeObject(tb.Name)
    if src is not None:
        d.removeObject(src.Name)
    _show_tip(body)


def set_steps(d, body, ident, shapes):
    """shapes: {step: shape or None}, in the coordinates of the Body."""
    have = {o.MoldBaseStep: o for o in steps(body)}
    if any(o.MoldBaseId != ident for o in have.values()):
        raise ValueError("'%s' already has holes from another mold base. Nothing was changed in it." % body.Label)
    if len(own_features(body)) + len(have) == 0 and not any(shapes.values()):
        return
    for tag, typ, label in STEPS:
        sh, bo = shapes.get(tag), have.get(tag)
        if sh is None or sh.isNull() or not sh.Solids:
            if bo is not None:
                _drop_step(d, body, bo)
            continue
        if bo is not None:
            tb, src = _tool(bo)
            src.Shape = sh
            for f in tb.Group:
                f.Placement = src.Placement
                f.touch()
            continue
        color = _color(body.Tip) if body.Tip else None
        src = d.addObject("Part::Feature", "MoldBase_" + tag)
        src.Shape = sh
        src.Label = label + " (shape)"
        tb = d.addObject("PartDesign::Body", "MoldBase_%s_Body" % tag)
        tb.Label = label + " (body)"
        tb.BaseFeature = src
        tb.Placement = body.Placement
        box = next((p for p in body.InList if body in getattr(p, "Group", []) and p.isDerivedFrom("App::Part")), None)
        if box is not None:
            box.addObject(src)
            box.addObject(tb)
        d.recompute()
        bo = body.newObject("PartDesign::Boolean", "MoldBase_%s_Step" % tag)
        bo.addProperty("App::PropertyString", "MoldBaseStep", "Mold Base", "Written by Mold Design; do not change")
        bo.addProperty("App::PropertyString", "MoldBaseId", "Mold Base", "")
        bo.MoldBaseStep, bo.MoldBaseId = tag, ident
        bo.setEditorMode("MoldBaseStep", 1)
        bo.setEditorMode("MoldBaseId", 2)
        bo.Type = typ
        bo.setObjects([tb])
        bo.Label = label
        body.Tip = bo
        d.recompute()
        if App.GuiUp:
            src.ViewObject.Visibility = tb.ViewObject.Visibility = False
            if color:
                bo.ViewObject.ShapeColor = color
            _show_tip(body)
    d.recompute()


# ------------------------------------------------------------------ the insert without these steps
def body_of(src):
    """The Body behind a part of the assembly (directly, through links, or alone in an App::Part)."""
    o = src
    for _ in range(5):
        if o is None or not o.isDerivedFrom("App::Link"):
            break
        o = o.LinkedObject
    if o is not None and o.isDerivedFrom("App::Part"):
        bs = [b for b in o.Group if b.isDerivedFrom("PartDesign::Body") and not b.Name.startswith("MoldBase_")]
        rest = [b for b in o.Group if b not in bs and b.isDerivedFrom("Part::Feature") and not b.Name.startswith("MoldBase_")
                and not b.isDerivedFrom("Part::Part2DObject") and b.ViewObject is not None and b.ViewObject.Visibility]
        return bs[0] if len(bs) == 1 and not rest else None
    return o if o is not None and o.isDerivedFrom("PartDesign::Body") else None


def has_solid(o):
    try:
        return bool(Part.getShape(o).Solids)
    except Exception:
        return False


def frame(src, sh=None):
    """Placement of the Body's coordinates in Part.getShape(src)."""
    b = body_of(src)
    sh = Part.getShape(src) if sh is None else sh
    if b is None or b.Tip is None or sh.isNull():
        return None
    inner = b.Tip.Shape
    if body_holder(src).isDerivedFrom("App::Part"):
        sh = next((c for c in sh.childShapes() if c.Solids), None)
        if sh is None:
            return None
    return sh.Placement.multiply(inner.Placement.inverse())


def body_holder(src):
    o = src
    while o is not None and o.isDerivedFrom("App::Link"):
        o = o.LinkedObject
    return o


def raw_shape(src):
    """Shape of a part without the steps this workbench wrote into its file."""
    sh = Part.getShape(src)
    b = body_of(src)
    ours = steps(b) if b is not None else []
    if not ours or sh.isNull():
        return sh
    T = frame(src, sh)
    feats = [f for f in b.Group if f.isDerivedFrom("PartDesign::Feature")]
    first = min(feats.index(o) for o in ours)
    later = [f for f in feats[first:] if f not in ours]
    if not later:
        out = ours[0].BaseFeature.Shape.copy()
    else:                                    # features of the user come after: take the steps back out
        out = b.Tip.Shape.copy()
        for bo in reversed(ours):
            tool, before = _tool(bo)[1].Shape, bo.BaseFeature.Shape
            out = out.fuse(before.common(tool)) if bo.Type == "Cut" else out.cut(tool.cut(before))
        out = out.removeSplitter()
    out.Placement = T.multiply(out.Placement)
    return out


# ------------------------------------------------------------------ writing into the insert's own file
def own_file(mb, p):
    """(object to change, "") if the holes can go into the insert's own part file, else (None, why not)."""
    src = p.Source
    if src is None or not src.isDerivedFrom("App::Link") or src.LinkedObject is None:
        return None, "it is not in a part file of its own"
    o = body_holder(src)
    if o is None or o.Document == mb.Document or not o.Document.FileName:
        return None, "it is not in a part file of its own"
    twin = [x for x in mb.Document.Objects if x is not src and x.isDerivedFrom("App::Link") and body_holder(x) == o]
    if twin:
        return None, "the same part file is used more than once in this assembly"
    b = body_of(src)
    if b is not None:
        return (b, "") if b.Tip is not None else (None, "its Body is empty")
    if o.isDerivedFrom("Part::Feature") and o.Placement.isSame(App.Placement(), 1e-9) and src.LinkedObject == o:
        return o, ""
    return None, "its part file holds no single Body"


def write_own(mb, p, ident):
    """Put holes and joined parts into the insert's own file. Returns (path, names of failing features)."""
    from . import export
    target, why = own_file(mb, p)
    if target is None:
        raise ValueError("%s: %s." % (p.Label, why))
    d = target.Document
    if getattr(d, "Partial", False):
        d = App.openDocument(d.FileName, True)
        target = own_file(mb, p)[0]
    if not os.access(d.FileName, os.W_OK):
        raise ValueError("%s cannot be written." % os.path.basename(d.FileName))
    src, body = p.Source, target
    before = {o.Name for o in d.Objects if not o.isValid()}
    if not target.isDerivedFrom("PartDesign::Body"):      # a plain shape: give it a Body to work in
        body = d.addObject("PartDesign::Body", "Body")
        body.Label = target.Label + " (Body)"
        body.BaseFeature = target
        d.recompute()
        c = _color(target)
        if App.GuiUp:
            target.ViewObject.Visibility = False
            if c:
                for f in [body] + list(body.Group):
                    if hasattr(f.ViewObject, "ShapeColor"):
                        f.ViewObject.ShapeColor = c
        src.LinkedObject = body
        mb.Document.recompute()
        settle()
    loc = model.closed_place(mb, src).multiply(frame(src))
    set_steps(d, body, ident, model.pieces(p, loc))
    d.recompute()
    bad = [o.Label for o in d.Objects if not o.isValid() and o.Name not in before]
    export._check(d, body, p.Label)
    d.save()
    return d.FileName, bad


def clear_own(p):
    """Take the steps out of the insert's own file again."""
    b = body_of(p.Source) if p.Source is not None else None
    if b is None or b.Document == p.Document or not steps(b):
        return
    for bo in reversed(steps(b)):
        _drop_step(b.Document, b, bo)
    b.Document.recompute()
    b.Document.save()


# ------------------------------------------------------------------ joints keep their place
class KeepJoints:
    """New holes move the centre of a face or give it another number; a joint on it would break or move the insert.
    Here a joint finds its face again by its geometry and keeps its old spot as long as that plane is still there."""

    def __init__(self, doc):
        self.doc = doc

    def joints(self):
        return [j for j in self.doc.Objects if hasattr(j, "Reference1") and hasattr(j, "Placement1") and hasattr(j, "Detach1")]

    @staticmethod
    def _part(ref):
        """(start of the element names, shape of the jointed part in the coordinates of the joint)"""
        import UtilsAssembly
        ref = (ref[0], [s.replace("?", "") for s in ref[1]])     # a lost face is marked with a question mark
        o, sub = ref[0], ref[1][0]
        pre = sub.rsplit(".", 1)[0] + "." if "." in sub else ""
        sh = Part.getShape(o, pre, needSubElement=False).copy()
        up = model.world(o).multiply(o.Placement.inverse())
        zero = UtilsAssembly.getJcsGlobalPlc(App.Placement(), ref)
        sh.Placement = zero.inverse().multiply(up).multiply(sh.Placement)
        return pre, sh

    @staticmethod
    def _geo(e):
        if e.ShapeType == "Vertex":
            return ("V", e.Point)
        c = e.Surface if e.ShapeType == "Face" else e.Curve
        kind, mid = e.ShapeType[0] + c.TypeId, e.CenterOfMass
        ax = getattr(c, "Axis", None) or getattr(c, "Direction", None)
        at = getattr(c, "Position", None) or getattr(c, "Center", None) or getattr(c, "Location", None)
        return (kind, mid, ax, at, getattr(c, "Radius", 0.0))

    @staticmethod
    def _same(a, b):
        """None if two elements do not lie on the same plane, cylinder, line or point, else their distance."""
        if a[0] != b[0]:
            return None
        far = (a[1] - b[1]).Length
        if a[0] == "V":
            return far if far < 1e-4 else None
        if a[2] is None or b[2] is None or a[3] is None or b[3] is None:
            return far if far < 1e-4 else None
        if abs(abs(a[2].dot(b[2])) - 1) > 1e-6 or abs(a[4] - b[4]) > 1e-4:
            return None
        d, n = b[3] - a[3], a[2]
        off = abs(d.dot(n)) if a[0].endswith("Plane") else (d - n * d.dot(n)).Length
        return far if off < 1e-4 else None

    def __enter__(self):
        global _keep
        _keep, self.old = self, {}
        for j in self.joints():
            sides = []
            for i in (1, 2):
                ref, geo = getattr(j, "Reference%d" % i), None
                try:
                    if ref and not any("?" in s for s in ref[1]):
                        _, sh = self._part(ref)
                        geo = [self._geo(sh.getElement(s.rsplit(".", 1)[-1])) for s in ref[1]]
                except Exception as e:
                    App.Console.PrintLog("Mold Base: joint %s: %s\n" % (j.Label, e))
                sides.append((getattr(j, "Placement%d" % i).copy(), geo))
            self.old[j.Name] = sides
        self.pos = {o.Name: o.Placement.copy() for o in self.doc.Objects if hasattr(o, "Placement") and
                    not getattr(o, "MoldBase", "") and any(hasattr(q, "Reference1") for q in o.InList)}
        return self

    def _side(self, j, i, place, geo):
        """Repair one side of a joint. True if something had to be changed."""
        ref = getattr(j, "Reference%d" % i)
        pre, sh = self._part(ref)
        new = []
        for k, (sub, g) in enumerate(zip(ref[1], geo)):
            name = sub.rsplit(".", 1)[-1]
            try:
                if "?" not in name and self._same(g, self._geo(sh.getElement(name))) is not None:
                    new.append(name)
                    continue
            except Exception:
                pass
            word = {"F": "Face", "E": "Edge", "V": "Vertex"}[g[0][0]]
            all_ = {"Face": sh.Faces, "Edge": sh.Edges, "Vertex": sh.Vertexes}[word]
            hits = [(d, n) for n, d in enumerate((self._same(g, self._geo(e)) for e in all_), 1) if d is not None]
            if hits:
                new.append("%s%d" % (word, min(hits)[1]))
            elif k and new:
                new.append(new[0])                  # the corner was cut away: the face alone is enough
            else:
                return False                        # really another shape now: the joint follows it
        done = False
        if [pre + n for n in new] != list(ref[1]):
            setattr(j, "Reference%d" % i, [ref[0], [pre + n for n in new]])
            done = True
        if not getattr(j, "Placement%d" % i).isSame(place, 1e-6) and not getattr(j, "Detach%d" % i):
            setattr(j, "Detach%d" % i, True)
            setattr(j, "Placement%d" % i, place)
            done = True
        return done

    def __exit__(self, typ, *a):
        global _keep
        _keep = None
        if typ is None and self.settle():
            self.doc.save()
        return False

    def settle(self):
        fixed = []
        for j in self.joints():
            if j.Name not in self.old:
                continue
            for i, (place, geo) in enumerate(self.old[j.Name], 1):
                try:
                    if geo and self._side(j, i, place, geo):
                        fixed.append(j)
                except Exception as e:
                    App.Console.PrintWarning("Mold Base: joint %s could not be checked (%s)\n" % (j.Label, e))
        if fixed:
            names = {r[0].Name for j in fixed for r in (j.Reference1, j.Reference2) if r}
            for n in names & set(self.pos):
                o = self.doc.getObject(n)
                if o is not None and not o.Placement.isSame(self.pos[n], 1e-6):
                    o.Placement = self.pos[n]
            self.doc.recompute()
        return bool(fixed)


_keep = None                                 # the one at work during an export


def settle():
    if _keep is not None:
        _keep.settle()


# ------------------------------------------------------------------ joining
def _props(q):
    model._props(q, [("App::PropertyBool", "FillGap", "Mold Base", "Close the gap of the pocket around this part", True),
                     ("App::PropertyStringList", "OldPockets", "Mold Base", "Pockets that were there before joining", []),
                     ("App::PropertyStringList", "HeldJoints", "Mold Base", "Joints switched off while joined", [])])
    for n in ("OldPockets", "HeldJoints"):
        q.setEditorMode(n, 2)


def owner(mb, o):
    """The plate or cut copy that stands for o in the mold base, None if there is none yet."""
    if hasattr(o, "Role"):
        return o
    return next((p for p in model.plates(mb) if p.Role == "custom" and p.Source == o), None)


def _half(mb, o):
    p = owner(mb, o)
    if p is not None and (p.Role != "custom" or p.Source is None):
        return model.parent_assembly(p)
    src = p.Source if p is not None else o
    return next((a for a in model.containers(src) if getattr(a, "MoldBaseSide", "") and a.MoldBase == mb.Name), None)


def _user_work(mb, p):
    """Names of the user's own features in the file saved for this part."""
    from . import export
    r, ln = export.records(mb).get(export.plate_key(p)), export.link_of(p)
    if not r or r.get("own"):
        return []
    path = os.path.join(export.folder(mb), r["file"])
    if not os.path.exists(path):
        return []
    d = export._doc_for(path)
    opened = d is not None
    d = d or App.openDocument(path, True)
    try:
        b = ln.LinkedObject if ln is not None else export._body(d, export._marker(d))
        return [f.Label for f in own_features(b)] if b is not None else []
    finally:
        if not opened:
            App.closeDocument(d.Name)
            App.setActiveDocument(mb.Document.Name)


def join(mb, first, second, fill=True):
    """second becomes a piece of first. Returns (first, warnings)."""
    if first is None or second is None:
        raise ValueError("Choose two parts.")
    a, b = owner(mb, first), owner(mb, second)
    if first == second or (a is not None and a == b):
        raise ValueError("Choose two different parts.")
    for p in (a, b):
        if p is not None and model.merged_into(p) is not None:
            raise ValueError("%s is already joined into %s." % (p.Label, model.merged_into(p).Label))
    ha, hb = _half(mb, first), _half(mb, second)
    if ha is not None and hb is not None and ha != hb:
        raise ValueError("One part is in the fixed half and the other in the moving half of the mold.\n"
                         "They cannot be one part.")
    import json
    if json.loads(mb.Config).get("opening", 0) and (ha is None or hb is None):
        raise ValueError("Close the mold first (Mold Base > Open mold by = 0), so the parts are where they belong.")
    if b is not None:
        work = _user_work(mb, b)
        if work:
            raise ValueError("The saved file of %s has features of your own (%s).\nThey would be lost by joining. "
                             "Make them in the file of the main part instead, then join." % (b.Label, ", ".join(work[:4])))
    model.upgrade(mb)
    a = a or model.cut_part(mb, first)
    b = b or model.cut_part(mb, second)
    half = ha or hb or model.parent_assembly(a)
    for p in (a, b):
        if model.parent_assembly(p) != half:
            half.addObject(p)
    _props(b)
    shape = _actual(mb, a)
    piece = model.closed_solid(b)
    if shape.distToShape(piece)[0] > 1e-3:
        raise ValueError("The two parts do not touch each other. Move the second one into place first.")
    warn = []
    left = model.recesses(piece, shape)[1]
    if left:
        warn.append("%s has no pocket for %s, so cut-outs at the sides of the joined part (%.0f mm3) are filled with the steel of "
                    "the plate. If they must stay open, make an Insert Pocket first and join again."
                    % (a.Label, b.Label, sum(g.Volume for g in left)))
    b.FillGap = fill
    b.OldPockets = [r.Name for r in b.Runners if hasattr(r, "PocketShape")]
    held = []
    if b.Role == "custom" and b.Source is not None:
        for j in mb.Document.Objects:
            if hasattr(j, "Reference1") and hasattr(j, "Suppressed") and not j.Suppressed and \
                    any(r and r[0] in (b, b.Source) for r in (j.Reference1, j.Reference2)):
                held.append(j.Name)
    where = b.Source.Placement.copy() if b.Source is not None else None
    for n in held:
        mb.Document.getObject(n).Suppressed = True
    b.HeldJoints = held
    a.Merged = list(a.Merged) + [b]
    from . import export
    export.drop_link(b)
    if hasattr(mb, "SavedParts"):
        r = export.records(mb)
        if r.pop(export.plate_key(b), None):
            mb.SavedParts = json.dumps(r)
    if where is not None:
        b.Source.Placement = where
    model.relink(mb)
    model.arrange(mb)
    mb.Document.recompute()
    if not a.isValid():
        raise ValueError("%s and %s could not be united. Nothing was changed.\nCheck that the second part sits exactly in its place."
                         % (a.Label, b.Label))
    if len(a.Shape.Solids) != 1:
        raise ValueError("The two parts do not become one solid. They must share a face.")
    show(mb, a)
    return a, warn


def show(mb, a):
    """Only the main part is visible."""
    if not App.GuiUp:
        return
    from . import export
    for q in a.Merged:
        q.ViewObject.Visibility = False
        if q.Role == "custom" and q.Source is not None and q.Source.ViewObject:
            q.Source.ViewObject.Visibility = False
    r = export.records(mb).get(export.plate_key(a), {})
    if export.link_of(a) is None and not r.get("own"):
        a.ViewObject.Visibility = True
        if a.Role == "custom" and a.Source is not None and a.Source.ViewObject:
            a.Source.ViewObject.Visibility = False


def separate(mb, q):
    a = model.merged_into(q)
    if a is not None:
        a.Merged = [x for x in a.Merged if x != q]
    for n in getattr(q, "HeldJoints", []):
        j = mb.Document.getObject(n)
        if j is not None and hasattr(j, "Suppressed"):
            j.Suppressed = False
    q.HeldJoints = []
    if App.GuiUp:
        q.ViewObject.Visibility = True
    model.relink(mb)
    mb.Document.recompute()


def _actual(mb, p):
    """What the part looks like now, with the user's own work in its saved file (closed-mold coordinates)."""
    from . import export
    ln = export.link_of(p)
    if ln is not None:
        sh = Part.getShape(ln)
        if not sh.isNull():
            return sh
    sh = p.Shape.copy()
    sh.Placement = p.Placement
    return sh

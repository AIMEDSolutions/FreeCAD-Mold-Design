# SPDX-License-Identifier: LGPL-2.1-or-later
# Copyright (c) 2026 Zaki ur Rahman

"""Keeps the mold base in place.

FreeCAD's joint tool may move a grounded plate (or a whole mold half) to the insert instead of the other way round.
Every part of the mold base has one known position; when something else moves it, it is put back and the assembly is
solved again, so that the insert moves to the plate."""
import json

import FreeCAD as App

from . import model

TOL = 1e-6


def expected(mb, o):
    """Placement this member of the mold base must have, None if it has none of its own."""
    from . import export
    side = getattr(o, "MoldBaseSide", "")
    if side == model.FIXED:
        return App.Placement()
    if side == model.MOVING:
        return App.Placement(App.Vector(0, 0, -json.loads(mb.Config).get("opening", 0.0)), App.Rotation())
    if hasattr(o, "Role"):
        if o.Role == "custom":
            return getattr(o, "Home", None)
        return App.Placement(App.Vector(0, 0, json.loads(o.Box)[4]), App.Rotation())
    if hasattr(o, "Kind"):
        return App.Placement(App.Vector(o.X.Value, o.Y.Value, o.Z.Value),
                             App.Rotation(App.Vector(1, 0, 0), 180 if o.Down else 0))
    if o.isDerivedFrom("App::Link"):
        p = next((p for p in model.plates(mb) if getattr(p, "SavedLink", "") == o.Name), None)
        return export.origin(p) if p is not None else None
    if o.isDerivedFrom("Part::Feature"):          # runner, gate, pocket
        return App.Placement()
    return None


def lockable(mb):
    return [o for o in model.members(mb) if hasattr(o, "Placement") and getattr(o, "Role", "") != "custom"
            and not getattr(o, "MoldBaseSide", "") and expected(mb, o) is not None]


# ------------------------------------------------------------------ user parts
def ground_joints(doc, o):
    return [j for j in doc.Objects if getattr(j, "ObjectToGround", None) == o]


def has_joint(doc, o):
    for j in doc.Objects:
        for r in ("Reference1", "Reference2"):
            v = getattr(j, r, None)
            if v and v[0] == o:
                return True
    return False


def _is_part(o):
    """A solid part of the user: a body, a shape, or a link to one (links are no GeoFeature in FreeCAD)."""
    if not hasattr(o, "Placement") or getattr(o, "MoldBase", ""):
        return False
    if any(o.isDerivedFrom(t) for t in ("Part::Part2DObject", "App::Origin", "App::LocalCoordinateSystem", "App::DatumElement",
                                        "Assembly::AssemblyObject", "Assembly::AssemblyLink")):
        return False
    if o.isDerivedFrom("App::Link"):
        t = o.LinkedObject
        return t is not None and not t.isDerivedFrom("Part::Part2DObject") and not getattr(t, "MoldBase", "")
    return o.isDerivedFrom("App::GeoFeature")


def user_parts(mb, deep=False):
    """The user's own parts (inserts ...) in the assembly or one of its halves, plain folders included.
    deep: also parts inside sub-assemblies."""
    root = model.root_assembly(mb)
    out, seen = [], set()

    def walk(box):
        if box is None or box in seen:
            return
        seen.add(box)
        for o in box.Group:
            if o.isDerivedFrom("App::DocumentObjectGroup") and not o.isDerivedFrom("Assembly::JointGroup"):
                walk(o)
            elif deep and not getattr(o, "MoldBaseSide", "") and \
                    (o.isDerivedFrom("Assembly::AssemblyObject") or o.isDerivedFrom("Assembly::AssemblyLink")):
                walk(o)
            elif _is_part(o) and o not in out:
                out.append(o)
    for a in (root, model.side_asm(mb, model.FIXED), model.side_asm(mb, model.MOVING)):
        walk(a)
    return out


def set_lock(o, on):
    doc = o.Document
    js = ground_joints(doc, o)
    if on and not js:
        model.ground(model.parent_assembly(o), [o])
    elif not on:
        model.unground(doc, [o])


# ------------------------------------------------------------------ putting things back
def _pass_on(mb, copy, home):
    """An insert is moved through its cut copy: move the original the same way."""
    src = copy.Source
    root = model.root_assembly(mb)
    box = model.parent_assembly(src) if src is not None else None
    if box is None or not (box == root or getattr(box, "MoldBaseSide", "")):
        return False
    if ground_joints(src.Document, src) or has_joint(src.Document, src):
        return False
    src.Placement = copy.Placement.multiply(home.inverse()).multiply(src.Placement)
    return True


def _left_behind(mb, copy):
    """True if the insert moved and its cut copy has not followed yet."""
    sh = model.custom_base(copy)
    return sh is not None and not sh.Placement.isSame(copy.Home, 1e-5)


def heal(mb):
    """Restore moved parts. Returns the labels of what was put back."""
    doc, back = mb.Document, []
    for _ in range(3):
        moved, solve, redo = [], [], False
        for o in model.members(mb):
            want = expected(mb, o)
            if want is None or not hasattr(o, "Placement"):
                continue
            same = o.Placement.isSame(want, TOL)
            if same and getattr(o, "Role", "") != "custom":
                continue
            if not same and getattr(o, "Role", "") == "custom":
                redo = _pass_on(mb, o, want) or redo
                o.Placement = want
                o.touch()
                redo = True
                continue
            if getattr(o, "Role", "") == "custom" and _left_behind(mb, o):
                o.touch()
                redo = True
                continue
            if same:
                continue
            o.Placement = want
            moved.append(o)
            a = model.parent_assembly(o)
            if a is not None and a not in solve:
                solve.append(a)
        back += [o.Label for o in moved if o.Label not in back]
        for a in solve:
            try:
                a.solve()
            except Exception as e:
                App.Console.PrintLog("Mold Base: solve: %s\n" % e)
        if redo:
            doc.recompute()
        if not moved and not redo:
            break
    return back


class _Guard:
    names = None

    def __init__(self):
        self.names = set()

    def slotChangedObject(self, o, prop):
        if prop not in ("Placement", "LinkPlacement") or not App.GuiUp or App.isRestoring():
            return
        n, wait = getattr(o, "MoldBase", ""), 0
        if not n:                                 # an insert that has a cut copy
            c = next((p for p in o.InList if getattr(p, "Role", "") == "custom"), None)
            if c is None:
                return
            n, wait = c.MoldBase, 250
        if (o.Document.Name, n) in self.names:
            return
        from PySide import QtCore
        self.names.add((o.Document.Name, n))
        QtCore.QTimer.singleShot(wait, lambda k=(o.Document.Name, n): self.run(*k))

    def run(self, docname, name):
        try:
            d = App.listDocuments().get(docname)
            mb = d.getObject(name) if d else None
            if mb is None or d.Recomputing or not hasattr(mb, "Config"):
                return
            back = heal(mb)
            if back:
                import FreeCADGui as Gui
                Gui.getMainWindow().statusBar().showMessage("Mold base kept in place: " + ", ".join(back[:4]), 6000)
        except Exception as e:
            App.Console.PrintWarning("Mold Base: positions could not be checked (%s)\n" % e)
        finally:
            self.names.discard((docname, name))


_guard = None


def watch():
    global _guard
    if _guard is None:
        _guard = _Guard()
        App.addDocumentObserver(_guard)


def opened(docname, name):
    """After a file was opened: lock parts of older versions and repair what was moved."""
    d = App.listDocuments().get(docname)
    mb = d.getObject(name) if d else None
    if mb is None or getattr(mb, "Layout", "{}") == "{}" or model.parent_assembly(mb) is None:
        return
    try:
        if getattr(mb, "LockVersion", 0) < model.LOCKS:
            d.openTransaction("Lock mold base")
            model.upgrade(mb)
            model.arrange(mb)
            for p in model.plates(mb):
                p.touch()
            d.recompute()
            d.commitTransaction()
        back = heal(mb)
        if back:
            App.Console.PrintMessage("Mold Base: put back in place: %s\n" % ", ".join(back))
    except Exception as e:
        App.Console.PrintWarning("Mold Base: positions could not be repaired (%s)\n" % e)

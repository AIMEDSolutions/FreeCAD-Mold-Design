# SPDX-License-Identifier: LGPL-2.1-or-later
# Copyright (c) 2026 Zaki ur Rahman

"""Save plates and components as separate part files.

Every file holds a normal PartDesign Body. The first feature of the Body is the shape from the mold base,
so pockets, pads and sketches go on top of it. Exporting again replaces only that first shape;
the features made in the part file stay."""
import hashlib
import json
import os
import re
import uuid

import FreeCAD as App

from . import join, model

SOURCE = "MoldBaseShape"      # hidden object inside a part file that carries the shape
PIN_KINDS = ("ejector_pin",)
KIND_ORDER = ["ejector_pin", "return_pin", "guide_pin", "shoulder_bush", "straight_bush", "sprue", "ring", "pillar",
              "dowel", "screw"]


# ------------------------------------------------------------------ records on the mold base
def _ensure(mb):
    model._props(mb, [("App::PropertyString", "ExportId", "Mold Base", "", ""),
                      ("App::PropertyString", "SavedParts", "Mold Base", "Exported part files (JSON)", "{}"),
                      ("App::PropertyString", "ExportFolder", "Mold Base", "Folder of the part files", "")])
    for p in ("ExportId", "SavedParts"):
        mb.setEditorMode(p, 2)
    mb.setEditorMode("ExportFolder", 1)
    if not mb.ExportId:
        mb.ExportId = uuid.uuid4().hex


def records(mb):
    return json.loads(getattr(mb, "SavedParts", "") or "{}")


def asm_dir(mb):
    f = mb.Document.FileName
    return os.path.dirname(os.path.abspath(f)) if f else ""


def folder(mb):
    """Absolute export folder; stored relative to the assembly so the whole project can be moved."""
    d = getattr(mb, "ExportFolder", "")
    if d:
        return os.path.normpath(os.path.join(asm_dir(mb), d))
    return os.path.join(asm_dir(mb), project(mb) + "_parts")


def project(mb):
    n = os.path.splitext(os.path.basename(mb.Document.FileName))[0]
    return safe(n[:-5] if n.lower().endswith(".kasm") else n)


def safe(s):
    return re.sub(r"[^\w.\-]+", "_", s, flags=re.UNICODE).strip("_.") or "Part"


# ------------------------------------------------------------------ what can be exported
def origin(o):
    """Placement of the part file's origin in the assembly. X=Y=0 is the mold centre, Z=0 the underside of the plate;
    in the B plate Z=0 is its top (the parting face), so a pocket keeps its place when the thickness changes."""
    if getattr(o, "Role", "") == "b":
        b = json.loads(o.Box)
        return o.Placement.multiply(App.Placement(App.Vector(0, 0, b[5] - b[4]), App.Rotation()))
    return o.Placement


def plate_key(p):
    return "plate:" + (p.Role if p.Role != "custom" else p.Name)


def local_shape(o):
    """Shape in the part file's own coordinates."""
    sh = o.Shape.copy()
    if sh.ShapeType != "Solid" and len(sh.Solids) == 1:
        sh = sh.Solids[0]
    sh.Placement = origin(o).inverse().multiply(sh.Placement)
    return sh


def signature(sh):
    vol = sum(x.Volume for x in sh.Solids) or 1.0
    c = App.Vector()
    for x in sh.Solids:
        c += x.CenterOfMass * (x.Volume / vol)
    v = [sh.Volume, sh.Area, c.x, c.y, c.z, len(sh.Faces), len(sh.Edges)]
    return hashlib.md5(" ".join("%.4f" % (x + 0.0) for x in v).encode()).hexdigest()


def state(o):
    """Signature of a part with what is joined into it (a joined part may fill its place exactly)."""
    sig = signature(local_shape(o))
    kids = getattr(o, "Merged", None) or []
    return sig + "".join("+%s:%s" % (q.Name, state(q)) for q in kids)


def items(mb, plate_names, kinds, pin_each):
    """[(key, file stem, object, quantity)]"""
    out, seen, pre = [], {}, project(mb)
    order = {k: i for i, (k, _, _) in enumerate(model.PLATES)}
    for p in sorted(model.solo(mb), key=lambda p: (order.get(p.Role, 99), p.Name)):
        if p.Name in plate_names:
            out.append([plate_key(p), "%s_%s" % (pre, safe(p.Label)), p, 1])
    n = 0
    for k in KIND_ORDER:
        if k not in kinds:
            continue
        for c in [c for c in model.components(mb) if c.Kind == k]:
            if k in PIN_KINDS and pin_each:
                n += 1
                out.append(["pin:" + c.Name, "%s_Ejector_Pin_No%02d" % (pre, int(re.sub(r"\D", "", c.Name) or 0) + 1),
                            c, 1])
                continue
            key = "comp:" + model.comp_name(c) + "|%g|%g|%g" % (c.HeadD.Value, c.HeadH.Value, c.D1.Value)
            if key in seen:
                seen[key][3] += 1
            else:
                it = [key, "%s_%s" % (pre, safe(model.comp_name(c))), c, 1]
                seen[key] = it
                out.append(it)
    used = set()
    for it in out:                                   # two custom parts may share a label
        base, i = it[1], 2
        while it[1].lower() in used:
            it[1] = "%s_%d" % (base, i)
            i += 1
        used.add(it[1].lower())
    return out


def stale(mb):
    """Labels of exported plates whose saved file no longer matches the mold base."""
    rec, out = records(mb), []
    for p in model.solo(mb):
        r = rec.get(plate_key(p))
        if r and r["sig"] != state(p):
            out.append(p.Label)
    return out


# ------------------------------------------------------------------ one part file
def _doc_for(path):
    rp = os.path.realpath(path)
    return next((d for d in App.listDocuments().values() if d.FileName and os.path.realpath(d.FileName) == rp), None)


def _marker(doc):
    return next((o for o in doc.Objects if hasattr(o, "MoldBaseId")), None)


def _new_file(path, label, ident, sh, color, more=None):
    d = App.newDocument("Part", label, True)
    try:
        src = d.addObject("Part::Feature", SOURCE)
        src.addProperty("App::PropertyString", "MoldBaseId", "Mold Base", "Written by Mold Design; do not change")
        src.MoldBaseId = ident
        src.setEditorMode("MoldBaseId", 1)
        src.Label = "From mold base"
        src.Shape = sh
        body = d.addObject("PartDesign::Body", "Body")
        body.Label = label
        body.BaseFeature = src
        d.recompute()
        if App.GuiUp:
            src.ViewObject.Visibility = False
            paint_body(d, body, color)
        if more:
            join.set_steps(d, body, ident, more)
        _check(d, body, label)
        d.saveAs(path)
    except Exception:
        App.closeDocument(d.Name)
        raise
    return d, body


def _check(d, body, label):
    if body.Shape.isNull() or not body.Shape.Solids:
        raise ValueError("%s: the Body could not be made." % label)


def _body(d, src):
    return next((b for b in d.Objects if b.isDerivedFrom("PartDesign::Body") and b.BaseFeature == src), None)


def write(path, label, ident, sh, color, more=None):
    """Create or update a part file. Returns (document, body, was already open, names of features that now fail)."""
    if not os.path.exists(path):
        d, body = _new_file(path, label, ident, sh, color, more)
        return d, body, False, []
    d = _doc_for(path)
    opened = d is not None
    if not opened:
        d = App.openDocument(path, True)
    src = _marker(d)
    body = _body(d, src) if src else None
    if src is None or src.MoldBaseId != ident or body is None:
        if not opened:
            App.closeDocument(d.Name)
        raise ValueError("'%s' already exists and does not belong to this mold base.\n"
                         "Nothing was changed in it. Choose another folder." % os.path.basename(path))
    src.Shape = sh
    for f in body.Group:                # the Body's base feature copies the placement only once, when it is made
        if f.isDerivedFrom("PartDesign::FeatureBase"):
            f.Placement = src.Placement
            f.touch()
    d.recompute()
    if more or join.steps(body):
        join.set_steps(d, body, ident, more or {})
    bad = [o.Label for o in d.Objects if not o.isValid()]
    paint_body(d, body, color)
    d.save()
    return d, body, opened, bad


# ------------------------------------------------------------------ links in the assembly
def link_of(plate):
    n = getattr(plate, "SavedLink", "")
    return plate.Document.getObject(n) if n else None


def set_link(mb, plate, body):
    asm = model.parent_assembly(plate)
    model._props(plate, [("App::PropertyString", "SavedLink", "Mold Base", "", "")])
    plate.setEditorMode("SavedLink", 2)
    ln = link_of(plate)
    if ln is None:
        ln = asm.newObject("App::Link", "Saved_" + plate.Role)
        ln.addProperty("App::PropertyString", "MoldBase", "Mold Base", "", 0)
        ln.MoldBase = mb.Name
        plate.SavedLink = ln.Name
    if ln.LinkedObject != body:
        ln.LinkedObject = body
    ln.Label = plate.Label + " (part file)"
    ln.Placement = origin(plate)
    if App.GuiUp:
        paint_link(ln, plate)
        ln.ViewObject.Visibility = True
        plate.ViewObject.Visibility = False


def paint_link(ln, plate):
    """The plate keeps its own colour in the assembly, whatever the last feature of its Body looks like."""
    vo = ln.ViewObject
    try:
        mat = App.Material()
        mat.DiffuseColor = tuple(plate.ViewObject.ShapeColor[:3]) + (0.0,)
        if hasattr(vo, "ShapeAppearance"):
            vo.ShapeAppearance = (mat,)
        else:                                # FreeCAD before the appearance change
            vo.ShapeMaterial = mat
        vo.OverrideMaterial = True
    except Exception as e:
        App.Console.PrintWarning("Mold Base: link colour not set (%s)\n" % e)


def paint_body(d, body, color):
    """Colour a part file once per palette, so a colour chosen later by the user is kept. True if changed."""
    src = _marker(d)
    if src is None or not App.GuiUp:
        return False
    if not hasattr(src, "PlateColor"):
        src.addProperty("App::PropertyString", "PlateColor", "Mold Base", "")
        src.setEditorMode("PlateColor", 2)
    c = "%.2f %.2f %.2f" % tuple(color[:3])
    if src.PlateColor == c:
        return False
    src.PlateColor = c
    for o in [body] + [f for f in body.Group if f.isDerivedFrom("PartDesign::Feature")]:
        if hasattr(o.ViewObject, "ShapeColor"):
            o.ViewObject.ShapeColor = color
    return True


def drop_link(plate):
    ln = link_of(plate)
    if ln is not None:
        model.unground(plate.Document, [ln])
        plate.Document.removeObject(ln.Name)
        plate.SavedLink = ""
        if App.GuiUp and model.merged_into(plate) is None:
            plate.ViewObject.Visibility = True


# ------------------------------------------------------------------ export
def update_saved(mb, progress=None):
    """Write the already exported parts again with the choices of the last export."""
    rec = records(mb)
    names = [p.Name for p in model.solo(mb) if plate_key(p) in rec]
    linked = any(link_of(p) is not None for p in model.plates(mb))
    return export(mb, names, rec.get("kinds", []), rec.get("each", False), folder(mb), linked, progress, True, rec.get("own", False))


def export(mb, plate_names, kinds, pin_each, target, link, progress=None, again=False, own=False):
    """own: cut inserts are updated in their own part file instead of being saved as a second file.
    Returns a dict with the results for the message window."""
    with join.KeepJoints(mb.Document):
        return _export(mb, plate_names, kinds, pin_each, target, link, progress, again, own)


def _own(mb, o, key, sig, rec, res):
    """True if this insert was handled in its own file."""
    old = rec.get(key)
    where, why = join.own_file(mb, o)
    if where is None:
        res["notes"].append("%s was saved as a separate file: %s." % (o.Label, why))
        return False
    if old and not old.get("own"):
        work = join._user_work(mb, o)
        if work:
            res["notes"].append("%s keeps its separate file %s, because it has features of your own (%s)."
                                % (o.Label, old["file"], ", ".join(work[:4])))
            return False
    b = join.body_of(o.Source)
    if old and old.get("own") and old["sig"] == sig and b is not None and (join.steps(b) or not o.Holes and not o.Notes):
        res["same"].append(os.path.basename(b.Document.FileName))
    else:
        path, bad = join.write_own(mb, o, mb.ExportId + "/" + key)
        mb.Document.recompute()
        join.settle()
        sig = state(o)
        name = os.path.basename(path)
        res["updated"].append(name)
        if bad:
            res["bad"].append("%s: %s" % (name, ", ".join(bad)))
        if old and not old.get("own"):
            res["notes"].append("%s is no longer used; %s is updated instead." % (old["file"], name))
        rec[key] = dict(file=name, sig=sig, qty=1, own=True)
    drop_link(o)
    if App.GuiUp:                       # the insert itself shows its holes now
        o.ViewObject.Visibility = False
        o.Source.ViewObject.Visibility = True
    return True


def _export(mb, plate_names, kinds, pin_each, target, link, progress, again, own):
    doc = mb.Document
    if not doc.FileName:
        raise ValueError("Save the assembly first, then export the parts.")
    _ensure(mb)
    model.upgrade(mb)
    model.relink(mb)
    model.arrange(mb)
    doc.recompute()
    todo = items(mb, plate_names, kinds, pin_each)
    if not todo:
        raise ValueError("Choose at least one part.")
    os.makedirs(target, exist_ok=True)
    base = asm_dir(mb)
    try:
        rel = os.path.relpath(target, base)
    except ValueError:                  # other drive on Windows
        rel = target
    if rel.startswith(os.pardir + os.sep + os.pardir):
        rel = target
    active = App.ActiveDocument.Name if App.ActiveDocument else None
    rec = records(mb) if os.path.normpath(os.path.join(base, getattr(mb, "ExportFolder", ""))) == os.path.normpath(target) \
        else {}
    res = dict(new=[], updated=[], same=[], bad=[], failed=[], notes=[], folder=target)
    try:
        for i, (key, stem, o, qty) in enumerate(todo):
            if progress and progress(i, len(todo), stem) is False:
                res["failed"].append("Stopped by the user after %d of %d parts." % (i, len(todo)))
                break
            if getattr(o, "Role", "") == "custom":
                join.settle()
            sh = local_shape(o)
            sig, old = (state(o) if hasattr(o, "Role") else signature(sh)), rec.get(key)
            if getattr(o, "Role", "") == "custom":
                try:
                    if own and _own(mb, o, key, sig, rec, res):
                        continue
                    if old and old.get("own") or not own:
                        join.clear_own(o)
                        doc.recompute()
                except Exception as e:
                    res["failed"].append("%s: %s" % (o.Label, e))
                    continue
                old = rec.get(key)
                if old and old.get("own"):
                    old = rec.pop(key) and None
                if App.GuiUp:
                    o.Source.ViewObject.Visibility = False
            path = os.path.join(target, (old["file"] if old else stem + ".FCStd"))
            exists = os.path.exists(path)
            plate = hasattr(o, "Role")
            need_doc = link and plate
            if old and old["sig"] == sig and exists and not need_doc:
                res["same"].append(os.path.basename(path))
                if plate:
                    drop_link(o)
                continue
            try:
                same = bool(old and old["sig"] == sig and exists)
                if same:
                    d = _doc_for(path)
                    opened = d is not None
                    d = d or App.openDocument(path, True)
                    body, bad = _body(d, _marker(d)), []
                    if paint_body(d, body, model.color_of(o)):
                        d.save()
                else:
                    col, more = model.color_of(o), None
                    if getattr(o, "Merged", None):      # joined parts go in after the user's own features
                        more = model.pieces(o, origin(o))
                        sh = more.pop("body")
                        more["holes"] = None
                    d, body, opened, bad = write(path, o.Label.split(" #")[0], mb.ExportId + "/" + key, sh, col, more)
            except Exception as e:
                res["failed"].append("%s: %s" % (os.path.basename(path), e))
                continue
            name = os.path.basename(path)
            res["same" if same else ("updated" if exists else "new")].append(name)
            if bad:
                res["bad"].append("%s: %s" % (name, ", ".join(bad)))
            rec[key] = dict(file=name, sig=sig, qty=qty)
            if need_doc:
                set_link(mb, o, body)
            else:
                if plate:
                    drop_link(o)
                if not opened:
                    App.closeDocument(d.Name)
    finally:                            # also after an error: remember the files that were written
        if active and active in App.listDocuments():
            App.setActiveDocument(active)
        if not again:
            rec["skipped"] = [plate_key(p) for p in model.solo(mb) if p.Name not in plate_names]
            rec["kinds"], rec["each"] = list(kinds), bool(pin_each)
            if any(p.Role == "custom" for p in model.solo(mb)):
                rec["own"] = bool(own)
        mb.ExportFolder = rel
        mb.SavedParts = json.dumps(rec)
    model.arrange(mb)
    doc.recompute()
    doc.save()
    return res

# SPDX-License-Identifier: LGPL-2.1-or-later
# Copyright (c) 2026 Zaki ur Rahman

"""Dialogs (separate movable windows) and commands."""
import json

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui, QtWidgets

from . import model, std
from .views import ICON

_open = {}      # keeps modeless windows alive


def main():
    return Gui.getMainWindow()


def error(msg, title="Mold Design"):
    QtWidgets.QMessageBox.warning(main(), title, str(msg))


def current_assembly():
    """The active assembly, else the only one in the document."""
    doc = App.ActiveDocument
    if not doc:
        return None
    try:
        a = Gui.ActiveDocument.ActiveView.getActiveObject("part")
        if a and a.isDerivedFrom("Assembly::AssemblyObject"):
            return model.root_assembly(a)
    except Exception:
        pass
    a = [x for x in model.assemblies(doc) if not model.parent_assembly(x)]
    return a[0] if len(a) == 1 else None


def moldbases(doc):
    return [o for o in doc.Objects if hasattr(o, "Config") and hasattr(o, "OrderCode")] if doc else []


class Dialog(QtWidgets.QDialog):
    key = "dialog"

    def __init__(self, title, doc):
        super().__init__(main(), QtCore.Qt.Tool)
        self.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        self.setWindowTitle(title)
        self.doc = doc
        self.observer = None
        self.box = QtWidgets.QVBoxLayout(self)
        old = _open.pop(self.key, None)
        if old:
            try:
                old.reject()
            except RuntimeError:
                pass
        _open[self.key] = self

    def buttons(self):
        b = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        b.accepted.connect(self.ok)
        b.rejected.connect(self.reject)
        self.okb = b.button(QtWidgets.QDialogButtonBox.Ok)
        self.box.addWidget(b)

    warnings = ()

    def ok(self):
        doc = self.doc
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        doc.openTransaction(self.windowTitle())
        try:
            self.apply()
        except Exception as e:
            doc.abortTransaction()
            QtWidgets.QApplication.restoreOverrideCursor()
            if not isinstance(e, ValueError):
                import traceback
                App.Console.PrintError(traceback.format_exc())
            error(e)
            return
        doc.commitTransaction()
        QtWidgets.QApplication.restoreOverrideCursor()
        warn = list(self.warnings)
        self.accept()
        if warn:
            error("Done, but please check:\n\n" + "\n\n".join(warn))
        for m in moldbases(doc):
            offer_update(m)

    def done(self, r):               # every way of closing (OK, Cancel, Esc, the cross) ends here
        self.stop_pick()
        if _open.get(self.key) is self:
            _open.pop(self.key)
        super().done(r)

    def stop_pick(self):
        if self.observer:
            Gui.Selection.removeObserver(self.observer)
            self.observer = None


def combo(items, cur=None):
    c = QtWidgets.QComboBox()
    for it in items:
        lab, dat = it if isinstance(it, tuple) else (str(it), it)
        c.addItem(lab, dat)
    if cur is not None:
        i = c.findData(cur)
        if i >= 0:
            c.setCurrentIndex(i)
    return c


def spin(v=0.0, lo=-5000.0, hi=5000.0):
    s = QtWidgets.QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(3)
    s.setSuffix(" mm")
    s.setValue(v)
    return s


# ------------------------------------------------------------------ mold base window
class MoldBaseDialog(Dialog):
    key = "moldbase"

    def __init__(self, asm, mb=None):
        super().__init__("Mold Base" if mb is None else "Edit Mold Base", asm.Document)
        self.asm, self.mb = asm, mb
        cfg = json.loads(mb.Config) if mb else model.config()
        self.cat = std.catalogs()
        self.vendor = combo(list(self.cat), cfg["vendor"])
        self.system, self.series, self.size = combo([]), combo([]), combo([])
        self.type = combo([("A  -  with support plate", "A"), ("B  -  stripper + support plate", "B"),
                           ("C  -  no support plate", "C"), ("D  -  stripper, no support plate", "D")], cfg["type"])
        self.form = combo([("I  -  wide clamp plates", "I"), ("H  -  no top clamp plate", "H"),
                           ("T  -  clamp plates same width", "T")], cfg["form"])
        self.A, self.B, self.C = combo([]), combo([]), combo([])
        self.eye = QtWidgets.QCheckBox("Eyebolt holes in A and B plates")
        self.eye.setChecked(cfg["eyebolts"])
        self.pins = combo([("B plate, bushes in A plate  (LKM standard)", "b"),
                           ("A plate, bushes in B plate  (reversed)", "a")], cfg.get("pins_in", "b"))
        self.cham = QtWidgets.QCheckBox("Chamfer on the datum corner")
        self.cham.setToolTip("Marks the corner with the offset guide pin on every plate.")
        c0 = cfg.get("chamfer", 5.0)
        self.cham.setChecked(c0 > 0)
        self.chs = spin(c0 or 5.0, 0.5, 30)
        self.chs.setDecimals(1)
        self.chs.setEnabled(c0 > 0)
        self.cham.toggled.connect(self.chs.setEnabled)
        self.opening = spin(cfg.get("opening", 0.0), 0, 5000)
        self.opening.setToolTip("Only moves the moving side away for a look inside; holes and sizes do not change.")
        self.info = QtWidgets.QLabel()
        self.info.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        f = QtWidgets.QFormLayout()
        for lab, w in (("Vendor", self.vendor), ("System", self.system), ("Series (width)", self.series),
                       ("Size", self.size), ("Type", self.type), ("Clamp plates", self.form), ("A plate", self.A),
                       ("B plate", self.B), ("Spacer block (C)", self.C), ("Guide pins in", self.pins), ("", self.eye),
                       ("", self.cham), ("Chamfer size", self.chs), ("Open mold by", self.opening)):
            f.addRow(lab, w)
        self.box.addLayout(f)
        self.box.addWidget(self.info)
        self.buttons()
        self.want = cfg
        self.vendor.currentIndexChanged.connect(self.fill_system)
        self.system.currentIndexChanged.connect(self.fill_series)
        self.series.currentIndexChanged.connect(self.fill_size)
        self.size.currentIndexChanged.connect(self.fill_thick)
        for w in (self.type, self.form, self.A, self.B, self.C):
            w.currentIndexChanged.connect(self.show_info)
        self.fill_system()

    def _fill(self, c, items, cur):
        c.blockSignals(True)
        c.clear()
        for lab, d in items:
            c.addItem(lab, d)
        i = c.findData(cur)
        c.setCurrentIndex(i if i >= 0 else 0)
        c.blockSignals(False)

    def sizes(self):
        return self.cat[self.vendor.currentData()]["systems"][self.system.currentData()]["sizes"]

    def fill_system(self, *_):
        self._fill(self.system, [(k, k) for k in self.cat[self.vendor.currentData()]["systems"]], self.want["system"])
        self.fill_series()

    def fill_series(self, *_):
        ws = sorted({s["W"] for s in self.sizes().values()})
        cur = self.sizes().get(self.want["size"], {}).get("W")
        self._fill(self.series, [("%d  (%d mm)" % (w // 10, w), w) for w in ws], cur)
        self.fill_size()

    def fill_size(self, *_):
        w = self.series.currentData()
        it = [("%s   %d x %d mm" % (k, s["W"], s["L"]), k) for k, s in self.sizes().items() if s["W"] == w]
        self._fill(self.size, it, self.want["size"])
        self.fill_thick()

    def fill_thick(self, *_):
        s = self.sizes()[self.size.currentData()]
        th = [("%d mm" % t, t) for t in s["thickness"]]
        mid = s["thickness"][len(s["thickness"]) // 2]
        self._fill(self.A, th, self.A.currentData() or self.want["A"] or mid)
        self._fill(self.B, th, self.B.currentData() or self.want["B"] or mid)
        sp = [("%d mm%s" % (t, "  (standard)" if i == 0 else ""), t) for i, t in enumerate(s["spacer"])]
        self._fill(self.C, sp, self.C.currentData() or self.want["C"] or s["spacer"][0])
        self.show_info()

    def config(self):
        return model.config(self.vendor.currentData(), self.system.currentData(), self.size.currentData(),
                            self.type.currentData(), self.form.currentData(), self.A.currentData(), self.B.currentData(),
                            self.C.currentData(), self.eye.isChecked(),
                            self.chs.value() if self.cham.isChecked() else 0.0, self.pins.currentData(),
                            self.opening.value())

    def show_info(self, *_):
        cfg = self.config()
        lay = model.layout(cfg)
        s = self.sizes()[cfg["size"]]
        stroke = lay["spacer_l"][5] - lay["retainer"][5]
        self.info.setText(
            "<b>%s</b><br>Closed height %g mm &nbsp; Ejector space %g mm<br>Guide pins 4 x D%d &nbsp; "
            "Return pins 4 x D%d &nbsp; Screws M%d / M%d / M%d" % (
                model.order_code(cfg), max(b[5] for b in lay.values()), stroke, s["guide"]["d"], s["ret_pin"]["d"],
                s["main"]["M"], s["lower"]["M"], s["ej_screw"]["M"]))

    def apply(self):
        fresh = self.mb is None
        model.build(self.asm, self.config(), self.mb)
        if fresh:
            QtCore.QTimer.singleShot(0, lambda: Gui.SendMsgToActiveView("ViewFit"))


def open_moldbase(mb=None):
    if mb is not None:
        asm = model.root_assembly(mb)
    else:
        doc = App.ActiveDocument
        asm = current_assembly()
        if asm is None and doc and not doc.Objects:
            asm = doc.addObject("Assembly::AssemblyObject", "Assembly")
            doc.recompute()
        if asm is None:
            error("Mold Base works only in an assembly file.\nOpen or create an assembly (one main assembly) first.")
            return
        have = [m for m in moldbases(doc) if model.root_assembly(m) == asm]
        if have:
            mb = have[0]
    if asm is None:
        error("This mold base is no longer inside an assembly.")
        return
    d = MoldBaseDialog(asm, mb)
    d.show()
    return d


# ------------------------------------------------------------------ component window
class _Picker:
    def __init__(self, dlg):
        self.dlg = dlg

    def addSelection(self, doc, obj, sub, pnt):
        self.dlg.picked(doc, obj, sub, pnt)


DEFAULTS = {     # kind: (start face, from above, target plate)
    "screw": ("top_clamp:top", True, "a"), "dowel": ("a:bottom", True, "b"),
    "ejector_pin": ("retainer:bottom", False, "b"), "pillar": ("bottom_clamp:top", False, "support"),
    "ring": ("top_clamp:top", True, ""), "sprue": ("top_clamp:top", True, ""),
}


class HeadChooser:
    """Pin size + head standard rows, shared by both ejector pin windows."""

    def __init__(self, form, d=6.0, standard=None, head=(0, 0)):
        pref = App.ParamGet("User parameter:BaseApp/Preferences/Mod/MoldBaseDesign")
        self.std = combo([(l, k) for k, l in std.EJECTOR_LABEL.items()], standard or pref.GetString("PinStandard", "JIS"))
        self.D = combo([])
        self.hd, self.hh = spin(head[0], 0, 100), spin(head[1], 0, 50)
        form.addRow("Head standard", self.std)
        form.addRow("Pin size", self.D)
        form.addRow("Head diameter", self.hd)
        form.addRow("Head height", self.hh)
        self.std.currentIndexChanged.connect(lambda *_: self.fill())
        self.D.currentIndexChanged.connect(lambda *_: self.show())
        self.fill(d)

    def fill(self, d=None):
        d = d or self.D.currentData() or 6.0
        t = std.EJECTOR_STD.get(self.std.currentData())
        sizes = sorted(t) if t else sorted(set().union(*std.EJECTOR_STD.values()) | {d})
        self.D.blockSignals(True)
        self.D.clear()
        for x in sizes:
            self.D.addItem("D%g" % x, float(x))
        i = min(range(len(sizes)), key=lambda k: abs(sizes[k] - d))
        self.D.setCurrentIndex(i)
        self.D.blockSignals(False)
        self.show()

    def show(self):
        t = std.EJECTOR_STD.get(self.std.currentData())
        for w in (self.hd, self.hh):
            w.setEnabled(t is None)
        if t:
            h = t[next(k for k in t if abs(k - self.D.currentData()) < 1e-6)]
            self.hd.setValue(h[0])
            self.hh.setValue(h[1])

    def values(self):
        """(standard, d, head d, head h), checked."""
        from . import sketches
        st, d = self.std.currentData(), self.D.currentData()
        h = sketches.pin_head(st, d, self.hd.value(), self.hh.value())
        if st in std.EJECTOR_STD:
            App.ParamGet("User parameter:BaseApp/Preferences/Mod/MoldBaseDesign").SetString("PinStandard", st)
        return st, d, h[0], h[1]


class ComponentDialog(Dialog):
    key = "component"

    def __init__(self, mb, kind, comp=None):
        super().__init__(("Edit " if comp else "Add ") + model.KIND_LABEL[kind], mb.Document)
        self.mb, self.kind, self.comp = mb, kind, comp
        self.lay = json.loads(mb.Layout)
        c = comp
        f = QtWidgets.QFormLayout()
        self.box.addLayout(f)
        self.extra = {}
        d0 = c.D.Value if c else None
        if kind == "screw":
            self.D = combo([("M%d" % m, float(m)) for m in std.SCREW], d0 or 10.0)
        elif kind == "dowel":
            self.D = combo([("D%g" % d, float(d)) for d in std.DOWEL], d0 or 10.0)
        elif kind == "ejector_pin":
            own = None
            if c:
                own = next((k for k, t in std.EJECTOR_STD.items() if t.get(d0) == (c.HeadD.Value, c.HeadH.Value)), "OWN")
            self.head = HeadChooser(f, d0 or 6.0, own, (c.HeadD.Value, c.HeadH.Value) if c else (0, 0))
            self.D = self.head.D
        elif kind == "pillar":
            self.D = combo([("D%d  (screw M%d)" % (d, m), float(d)) for d, m in std.PILLAR.items()], d0 or 40.0)
        else:
            self.D = spin(d0 or (100.0 if kind == "ring" else 16.0), 1, 500)
        if kind != "ejector_pin":
            f.addRow("Size", self.D)
        if kind == "ring":
            self.extra["D1"] = spin(c.D1.Value if c else 36.0, 1, 400)
            f.addRow("Bore", self.extra["D1"])
        if kind == "sprue":
            for k, lab, v in (("D1", "Orifice", 3.5), ("HeadD", "Head diameter", 35.0), ("HeadH", "Head height", 15.0)):
                self.extra[k] = spin(getattr(c, k).Value if c else v, 0.5, 200)
                f.addRow(lab, self.extra[k])

        anchor, down, into = DEFAULTS[kind]
        if c:
            anchor, down, into = c.Anchor, c.Down, c.Into
        elif anchor.split(":")[0] not in self.lay:
            anchor = "a:top"
        if into and into not in self.lay:
            into = "b"
        names = [(k, l) for k, l, _ in model.PLATES if k in self.lay]
        self.anchor = combo([("%s - %s" % (l, fc), "%s:%s" % (k, fc)) for k, l in names for fc in ("top", "bottom")], anchor)
        self.down = combo([("From above, downwards", True), ("From below, upwards", False)], down)
        dflt = {"screw": std.HEAD_GAP, "ring": -10.0, "sprue": 5.0}.get(kind, 0.0)
        if kind == "dowel":
            dflt = -20.0
        self.offset = spin(c.Offset.Value if c else dflt)
        self.offset.setToolTip("Distance from the start face, measured into the plate. Negative = outside the plate.")
        f.addRow("Start face", self.anchor)
        f.addRow("Offset from face", self.offset)
        f.addRow("Direction", self.down)
        self.into = combo([("Manual length", "")] + [("Automatic, into " + l, k) for k, l in names], into)
        if kind not in ("ring", "sprue", "dowel"):
            f.addRow("Length", self.into)
        else:
            self.into.setCurrentIndex(0)
        self.L = spin(c.L.Value if c else {"ring": 15.0, "sprue": 60.0, "dowel": 40.0}.get(kind, 50.0), 1, 2000)
        f.addRow("Length value", self.L)
        self.into.currentIndexChanged.connect(self.toggle)
        self.toggle()

        self.table = QtWidgets.QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["X (mm)", "Y (mm)"])
        self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        self.box.addWidget(QtWidgets.QLabel("Positions, measured from the mold centre"))
        self.box.addWidget(self.table)
        if c:
            self.add_row(c.X.Value, c.Y.Value)
        elif kind in ("ring", "sprue"):
            self.add_row(0, 0)
        h = QtWidgets.QHBoxLayout()
        self.pick = QtWidgets.QPushButton("Pick in 3D")
        self.pick.setCheckable(True)
        self.pick.setToolTip("Click a hole edge or cylinder for its centre, a vertex, or any point on a face.")
        self.pick.toggled.connect(self.toggle_pick)
        h.addWidget(self.pick)
        if not c:
            for lab, fn in (("Add", lambda: self.add_row(0, 0)), ("Remove", self.del_row)):
                b = QtWidgets.QPushButton(lab)
                b.clicked.connect(fn)
                h.addWidget(b)
        self.box.addLayout(h)
        self.sym = combo([("No symmetry", 0), ("Mirror left / right", 1), ("Mirror front / back", 2), ("All four corners", 3)])
        if not c:
            self.box.addWidget(self.sym)
        self.with_screw = QtWidgets.QCheckBox("Add its fixing screw from the bottom clamp plate")
        self.with_screw.setChecked(True)
        if kind == "pillar" and not c:
            self.box.addWidget(self.with_screw)
        self.buttons()
        self.resize(360, 520)

    def toggle(self, *_):
        self.L.setEnabled(not self.into.currentData())

    def add_row(self, x, y):
        r = self.table.rowCount()
        self.table.insertRow(r)
        for i, v in enumerate((x, y)):
            self.table.setItem(r, i, QtWidgets.QTableWidgetItem("%g" % round(v, 3)))

    def del_row(self):
        r = self.table.currentRow()
        self.table.removeRow(r if r >= 0 else self.table.rowCount() - 1)

    def toggle_pick(self, on):
        self.stop_pick()
        if on:
            Gui.Selection.clearSelection()
            self.observer = _Picker(self)
            Gui.Selection.addObserver(self.observer)

    def picked(self, doc, obj, sub, pnt):
        if doc != self.doc.Name or not pnt:
            return
        p = App.Vector(*pnt)
        try:
            o = self.doc.getObject(obj)
            el = o.getSubObject(sub) if sub else None
            if el is not None and el.ShapeType == "Vertex":
                p = el.Point
            elif el is not None and el.ShapeType == "Edge" and hasattr(el.Curve, "Center"):
                p = el.Curve.Center
            elif el is not None and el.ShapeType == "Face" and hasattr(el.Surface, "Center") and hasattr(el.Surface, "Radius"):
                p = el.Surface.Center
        except Exception:
            pass
        asm = model.root_assembly(self.mb)
        p = asm.getGlobalPlacement().inverse().multVec(p)
        if self.comp:
            for i, v in enumerate((p.x, p.y)):
                self.table.item(0, i).setText("%g" % round(v, 3))
        else:
            self.add_row(p.x, p.y)

    def points(self):
        pts = []
        for r in range(self.table.rowCount()):
            try:
                x, y = (float(self.table.item(r, i).text().replace(",", ".")) for i in (0, 1))
            except (ValueError, AttributeError):
                raise ValueError("Row %d: X and Y must be numbers." % (r + 1))
            s = self.sym.currentData()
            for q in [(x, y)] + ([(-x, y)] if s & 1 else []) + ([(x, -y)] if s & 2 else []) + ([(-x, -y)] if s == 3 else []):
                if q not in pts:
                    pts.append(q)
        if not pts:
            raise ValueError("Add at least one position.")
        return pts

    def params(self):
        d = self.D.currentData() if isinstance(self.D, QtWidgets.QComboBox) else self.D.value()
        p = dict(D=d, L=self.L.value(), Use="", Note="")
        p.update({k: w.value() for k, w in self.extra.items()})
        if self.kind == "ejector_pin":
            _, _, p["HeadD"], p["HeadH"] = self.head.values()
        if self.kind == "pillar":
            p["D1"] = std.PILLAR[int(d)]
        if self.kind == "ring" and p["D1"] >= d:
            raise ValueError("The bore must be smaller than the ring.")
        if self.kind == "sprue" and p["HeadD"] <= d:
            raise ValueError("The head must be larger than the shank.")
        return p

    def apply(self):
        p, pts = self.params(), self.points()
        down, anchor = self.down.currentData(), self.anchor.currentData()
        off, into = self.offset.value(), self.into.currentData()
        if self.comp:
            if into:
                pl, face = anchor.split(":")
                z = (self.lay[pl][5] if face == "top" else self.lay[pl][4]) + (-off if down else off)
                model.auto_length(self.kind, p["D"], z, down, self.lay[into])
            model.update_component(self.comp, p, pts[0][0], pts[0][1], down, anchor, off, into)
            model.upgrade(self.mb)
            model.relink(self.mb)
            model.arrange(self.mb)
            self.doc.recompute()
            model.relabel(self.mb)
            return
        model.add_components(self.mb, self.kind, p, pts, down, anchor, off, into)
        if self.kind == "pillar" and self.with_screw.isChecked():
            m = int(p["D1"])
            box = self.lay["bottom_clamp"]
            grip = box[5] - box[4] - std.HEAD_GAP - std.SCREW[m][2]
            L = next((l for l in std.SCREW_L if l - grip >= 1.5 * m), std.SCREW_L[-1])
            model.add_components(self.mb, "screw", dict(D=m, L=L, Use="Support pillar"), pts, False,
                                 "bottom_clamp:bottom", std.HEAD_GAP, "")


def the_moldbase():
    asm = current_assembly()
    have = [m for m in moldbases(App.ActiveDocument) if asm is None or model.root_assembly(m) == asm]
    if not have:
        error("Insert a mold base in this assembly first.")
        return None
    return have[0]


def open_component(kind, comp=None):
    mb = model.controller(comp) if comp else the_moldbase()
    if not mb:
        return
    d = ComponentDialog(mb, kind, comp)
    d.show()
    return d


# ------------------------------------------------------------------ cut another part
def part_from_pick(mb, doc, obj, sub, cut_too=False):
    """The user's own part under the mouse, None for plates, screws, pins and assemblies."""
    o = App.getDocument(doc).getObject(obj)
    for part in (sub or "").split(".")[:-1]:       # walk assembly -> part
        n = o.Document.getObject(part) if o else None
        if n is None:
            break
        if o.isDerivedFrom("Assembly::AssemblyObject"):
            o = n
    if cut_too and getattr(o, "Role", "") == "custom":
        return o.Source
    if o is None or getattr(o, "MoldBase", "") or o.isDerivedFrom("Assembly::AssemblyObject") or \
            o.isDerivedFrom("Part::Part2DObject"):
        return None
    if o.Document != mb.Document:                    # picked in the window of its own file: find it in the assembly
        return next((x for x in mb.Document.Objects if x.isDerivedFrom("App::Link") and not getattr(x, "MoldBase", "")
                     and x.LinkedObject is not None and x.LinkedObject.Document == o.Document), None)
    return o


class SketchDialog(Dialog):
    """Common part of Runner and Ejector Pins: choose a sketch, and inserts that must be cut as well."""

    def start(self, mb, obj, hint):
        from . import sketches
        self.sk, self.mb, self.obj, self.inserts, self.mode = sketches, mb, obj, [], None
        self.items = sketches.available(mb)
        self.box.addWidget(QtWidgets.QLabel(hint))
        h = QtWidgets.QHBoxLayout()
        self.sketch = combo([("Choose a sketch ...", -1)] + [(e["label"], i) for i, e in enumerate(self.items)])
        if obj and obj.Reference:
            ref = json.loads(obj.Reference)
            for i, e in enumerate(self.items):
                if (e["top"], e["sub"]) == (ref["top"], ref["sub"]):
                    self.sketch.setCurrentIndex(self.sketch.findData(i))
        h.addWidget(self.sketch, 1)
        self.b_sk = self.pick_button("Pick in 3D", "sketch")
        h.addWidget(self.b_sk)
        self.box.addLayout(h)
        self.form = QtWidgets.QFormLayout()
        self.box.addLayout(self.form)

    def finish(self, text):
        self.box.addWidget(QtWidgets.QLabel(text))
        self.list = QtWidgets.QListWidget()
        self.list.setMaximumHeight(90)
        for p in model.plates(self.mb):
            if p.Role == "custom":
                self.list.addItem(p.Label)
        self.box.addWidget(self.list)
        self.b_in = self.pick_button("Pick an insert in 3D", "insert")
        self.box.addWidget(self.b_in)
        self.buttons()
        self.resize(400, self.sizeHint().height())

    def pick_button(self, text, mode):
        b = QtWidgets.QPushButton(text)
        b.setCheckable(True)
        b.setAutoDefault(False)
        b.toggled.connect(lambda on, m=mode: self.set_mode(m, on))
        return b

    def set_mode(self, mode, on):
        if on:
            for m, n in (("sketch", "b_sk"), ("insert", "b_in"), ("edge", "b_ed")):
                if m != mode and hasattr(self, n):
                    getattr(self, n).setChecked(False)
            self.stop_pick()
            self.mode = mode
            Gui.Selection.clearSelection()
            self.observer = _Picker(self)
            Gui.Selection.addObserver(self.observer)
        elif self.mode == mode:
            self.mode = None
            self.stop_pick()

    def picked(self, doc, obj, sub, pnt):
        if self.mode == "edge":
            self.pick_edge(doc, obj, sub, pnt)
            return
        if self.mode == "insert":
            o = part_from_pick(self.mb, doc, obj, sub)
            if o is None or o in self.inserts or any(p.Role == "custom" and p.Source == o for p in model.plates(self.mb)):
                return
            self.inserts.append(o)
            self.list.addItem(o.Label)
            return
        o = App.getDocument(doc).getObject(obj)
        chain = [o]
        try:
            chain += o.getSubObjectList(sub or "")
        except Exception:
            pass
        chain = [c.getLinkedObject(True) or c for c in chain if c is not None]
        for i, e in enumerate(self.items):
            if e["obj"] in chain:
                self.sketch.setCurrentIndex(self.sketch.findData(i))
                self.b_sk.setChecked(False)
                return

    def entry(self):
        i = self.sketch.currentData()
        if i is None or i < 0:
            raise ValueError("Choose a sketch first.\nIt must be in this assembly, or in a part file shown in it."
                             if self.items else "No sketch was found.\nDraw one in the assembly or in a part file shown in it.")
        return self.items[i]


class RunnerDialog(SketchDialog):
    key = "runner"

    def __init__(self, mb, obj=None):
        super().__init__("Edit Runner" if obj else "Runner", mb.Document)
        self.start(mb, obj, "Sketch with the centre lines of the runner")
        g = lambda n, d: getattr(obj, n).Value if obj else d
        self.section = combo([(l, k) for k, l in self.sk.SECTIONS], obj.Section if obj else "trapezoid")
        self.W, self.H, self.ang = spin(g("Width", 6.0), 0.5, 100), spin(g("Depth", 5.0), 0.5, 100), spin(g("Angle", 10.0), 0, 45)
        self.ang.setSuffix(" deg")
        self.side = combo([("Core side (B plate)", "core"), ("Cavity side (A plate)", "cavity")], obj.Side if obj else "core")
        self.ends = QtWidgets.QCheckBox("Rounded ends (as left by the cutter)")
        self.ends.setChecked(obj.RoundedEnds if obj else True)
        self.lw, self.lh, self.la = QtWidgets.QLabel(), QtWidgets.QLabel("Depth"), QtWidgets.QLabel("Angle of each side")
        self.form.addRow("Cross-section", self.section)
        self.form.addRow(self.lw, self.W)
        self.form.addRow(self.lh, self.H)
        self.form.addRow(self.la, self.ang)
        self.form.addRow("Cut into", self.side)
        self.form.addRow("", self.ends)
        self.section.currentIndexChanged.connect(self.toggle)
        self.toggle()
        self.finish("The runner cuts the plates and these inserts:")

    def toggle(self, *_):
        s = self.section.currentData()
        self.lw.setText("Width at parting face" if s == "trapezoid" else "Diameter")
        for w in (self.H, self.lh, self.ang, self.la):
            w.setEnabled(s == "trapezoid")
        self.side.setEnabled(s != "round")

    def apply(self):
        self.sk.set_runner(self.mb, self.obj, self.entry(), self.section.currentData(), self.W.value(), self.H.value(),
                           self.ang.value(), self.side.currentData(), self.ends.isChecked(), self.inserts)


class PinSetDialog(SketchDialog):
    key = "pinset"

    def __init__(self, mb, obj=None):
        super().__init__("Edit Ejector Pins" if obj else "Ejector Pins from Sketch", mb.Document)
        self.start(mb, obj, "Sketch with a point for every pin (any part, any plane)")
        self.head = HeadChooser(self.form, obj.D.Value if obj else 6.0, getattr(obj, "Standard", "DIN") if obj else None,
                                (getattr(obj, "HeadD", 0), getattr(obj, "HeadH", 0)) if obj else (0, 0))
        self.end = combo([("Automatic, up to the insert surface", "surface"), ("Parting face (top of B plate)", "parting"),
                          ("Length set by hand", "manual")], obj.End if obj else "surface")
        self.L = spin(obj.Length.Value if obj else 100.0, 1, 2000)
        self.extra = spin(obj.Extra.Value if obj else 0.0, -50, 50)
        self.extra.setToolTip("Longer (+) or shorter (-) than the surface.")
        self.form.addRow("Pin ends at", self.end)
        self.form.addRow("Length", self.L)
        self.form.addRow("Extra length", self.extra)
        self.end.currentIndexChanged.connect(self.toggle)
        self.toggle()
        self.finish("The head sits at the underside of the ejector retainer plate.\n"
                    "Holes go through all plates on the way and these inserts:")

    def toggle(self, *_):
        m = self.end.currentData() == "manual"
        self.L.setEnabled(m)
        self.extra.setEnabled(not m)

    def apply(self):
        st, d, hd, hh = self.head.values()
        self.sk.set_pins(self.mb, self.obj, self.entry(), d, self.end.currentData(), self.L.value(),
                         self.extra.value(), self.inserts, st, (hd, hh))


class GateDialog(SketchDialog):
    key = "gate"

    def __init__(self, mb, obj=None):
        super().__init__("Edit Gate" if obj else "Gate", mb.Document)
        from . import features
        self.fe = features
        self.edges = json.loads(obj.Edges) if obj else []
        self.type = combo([("Edge gate", "edge"), ("Submarine gate", "submarine")], obj.GateType if obj else "edge")
        self.hint = QtWidgets.QLabel()
        self.box.addWidget(self.type)
        self.box.addWidget(self.hint)
        h = QtWidgets.QHBoxLayout()
        self.elist = QtWidgets.QListWidget()
        self.elist.setMaximumHeight(70)
        h.addWidget(self.elist, 1)
        v = QtWidgets.QVBoxLayout()
        self.b_ed = self.pick_button("Pick edges in 3D", "edge")
        self.b_rm = QtWidgets.QPushButton("Remove")
        self.b_rm.setAutoDefault(False)
        self.b_rm.clicked.connect(self.drop_edge)
        v.addWidget(self.b_ed)
        v.addWidget(self.b_rm)
        h.addLayout(v)
        self.box.addLayout(h)
        self.start(mb, obj, "Or a sketch with a point for every gate")
        self.sketch.setItemText(0, "No sketch")
        g = lambda n, d: getattr(obj, n).Value if obj else d
        rs = self.sk.runners(mb)
        self.W, self.T, self.ov = spin(g("Width", 3.0), 0.2, 100), spin(g("Thickness", 1.0), 0.1, 50), spin(g("Overlap", 0.3), 0, 20)
        self.tip, self.cone, self.ang = spin(g("TipD", 1.2), 0.2, 20), spin(g("Cone", 20.0), 5, 60), spin(g("Angle", 45.0), 20, 70)
        for w in (self.cone, self.ang):
            w.setSuffix(" deg")
        self.ov.setToolTip("Reaches a little into the cavity, so no thin steel is left on a drafted wall.")
        self.ang.setToolTip("Used for points on the parting face. A point drawn at its own depth keeps that depth.")
        self.side = combo([("Core side (B plate)", "core"), ("Cavity side (A plate)", "cavity")],
                          obj.Side if obj else (rs[0].Side if rs and rs[0].Section != "round" else "core"))
        self.rows = {}
        for k, lab, w in (("edge", "Width", self.W), ("edge", "Thickness", self.T), ("edge", "Overlap into cavity", self.ov),
                          ("submarine", "Tip diameter", self.tip), ("submarine", "Cone angle (full)", self.cone),
                          ("submarine", "Angle to parting face", self.ang)):
            l = QtWidgets.QLabel(lab)
            self.form.addRow(l, w)
            self.rows.setdefault(k, []).extend((l, w))
        self.form.addRow("Cut into", self.side)
        self.type.currentIndexChanged.connect(self.toggle)
        self.finish("The gate goes to the nearest runner. It cuts the plates and these inserts:")
        self.toggle()
        self.fill_edges()

    def toggle(self, *_):
        t = self.type.currentData()
        for k, ws in self.rows.items():
            for w in ws:
                w.setVisible(k == t)
        self.hint.setText("Cavity edges (the gate sits at the middle of the edge)" if t == "edge" else
                          "A submarine gate needs a sketch point inside the cavity")
        for w in (self.elist, self.b_ed, self.b_rm):
            w.setEnabled(t == "edge")
        if t != "edge":
            self.b_ed.setChecked(False)

    def fill_edges(self):
        self.elist.clear()
        for d in self.edges:
            o = self.doc.getObject(d["src"]) if d["src"] else None
            self.elist.addItem("%s  middle at (%.5g, %.5g)" % (o.Label if o else "Plate", d["p"][0], d["p"][1]))

    def drop_edge(self):
        r = self.elist.currentRow()
        if self.edges:
            self.edges.pop(r if r >= 0 else -1)
        self.fill_edges()

    def pick_edge(self, doc, obj, sub, pnt):
        if "Edge" not in (sub or "").split(".")[-1] or not pnt:
            return
        o = part_from_pick(self.mb, doc, obj, sub)
        cut = [p.Source for p in model.plates(self.mb) if p.Role == "custom"]
        own = [o] if o is not None and o not in cut else []
        try:
            d = self.fe.find_edge(self.mb, pnt, own)
        except ValueError as e:
            self.b_ed.setChecked(False)
            error(e)
            return
        if d is None:
            return
        if own and d["src"] == o.Name and o not in self.inserts:
            self.inserts.append(o)                   # its gate has to be cut into it
            self.list.addItem(o.Label)
        if not any((x["src"], x["i"]) == (d["src"], d["i"]) and x["p"] == d["p"] for x in self.edges):
            self.edges.append(d)
            self.fill_edges()

    def apply(self):
        t, i = self.type.currentData(), self.sketch.currentData()
        entry = self.items[i] if i is not None and i >= 0 else None
        if t == "submarine" and entry is None:
            raise ValueError("Choose a sketch with a point inside the cavity for every submarine gate.")
        v = dict(GateType=t, Width=self.W.value(), Thickness=self.T.value(), Overlap=self.ov.value(), TipD=self.tip.value(),
                 Cone=self.cone.value(), Angle=self.ang.value(), Side=self.side.currentData())
        _, self.warnings = self.fe.set_gate(self.mb, self.obj, entry, self.edges if t == "edge" else [], v, self.inserts)


class PocketDialog(Dialog):
    key = "pocket"

    def __init__(self, mb, obj=None):
        super().__init__("Edit Insert Pocket" if obj else "Insert Pocket", mb.Document)
        from . import features
        self.fe, self.mb, self.obj = features, mb, obj
        g = lambda n, d: getattr(obj, n).Value if obj else d
        f = QtWidgets.QFormLayout()
        self.box.addLayout(f)
        self.plate = combo([("B plate (core side)", "b"), ("A plate (cavity side)", "a")], obj.Plate if obj else "b")
        self.shape = combo([("Rectangle", "rect"), ("Round", "round")], obj.PocketShape if obj else "rect")
        self.X, self.Y = spin(g("SizeX", 100.0), 1, 3000), spin(g("SizeY", 100.0), 1, 3000)
        self.R, self.dep = spin(g("Radius", 10.0), 0, 500), spin(g("Depth", 30.0), 0.1, 1000)
        self.thr = QtWidgets.QCheckBox("Through the plate")
        self.thr.setChecked(bool(obj and obj.Through))
        self.tap = spin(g("Taper", 0.0), 0, 45)
        self.tap.setSuffix(" deg")
        self.tap.setToolTip("Each side; the pocket gets smaller towards the bottom. 0 = straight.")
        self.lx, self.ly, self.lr = QtWidgets.QLabel(), QtWidgets.QLabel("Size in Y"), QtWidgets.QLabel("Corner radius")
        for l, w in (("Plate", self.plate), ("Shape", self.shape), (self.lx, self.X), (self.ly, self.Y), (self.lr, self.R),
                     ("Depth", self.dep), ("", self.thr), ("Taper of the sides", self.tap)):
            f.addRow(l, w)
        self.b_in = QtWidgets.QPushButton("Take the size from an insert (pick in 3D)")
        self.b_in.setCheckable(True)
        self.b_in.setAutoDefault(False)
        self.b_in.toggled.connect(self.toggle_pick)
        self.box.addWidget(self.b_in)
        self.box.addWidget(QtWidgets.QLabel("Centre of the pocket(s), from the mold centre"))
        self.table = QtWidgets.QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["X (mm)", "Y (mm)"])
        self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        self.table.setMaximumHeight(130)
        self.box.addWidget(self.table)
        for x, y in (json.loads(obj.Points) if obj else [(0, 0)]):
            self.add_row(x, y)
        h = QtWidgets.QHBoxLayout()
        for lab, fn in (("Add", lambda: self.add_row(0, 0)), ("Remove", self.del_row)):
            b = QtWidgets.QPushButton(lab)
            b.setAutoDefault(False)
            b.clicked.connect(fn)
            h.addWidget(b)
        self.box.addLayout(h)
        self.sym = combo([("No symmetry", 0)])
        self.shape.currentIndexChanged.connect(self.toggle)
        self.thr.toggled.connect(self.toggle)
        self.toggle()
        self.buttons()
        self.resize(360, self.sizeHint().height())

    add_row, del_row, points = ComponentDialog.add_row, ComponentDialog.del_row, ComponentDialog.points

    def toggle(self, *_):
        r = self.shape.currentData() == "rect"
        self.lx.setText("Size in X" if r else "Diameter")
        for w in (self.Y, self.ly, self.R, self.lr):
            w.setEnabled(r)
        self.dep.setEnabled(not self.thr.isChecked())

    def toggle_pick(self, on):
        self.stop_pick()
        if on:
            Gui.Selection.clearSelection()
            self.observer = _Picker(self)
            Gui.Selection.addObserver(self.observer)

    def picked(self, doc, obj, sub, pnt):
        o = part_from_pick(self.mb, doc, obj, sub, True)
        if o is None:
            return
        self.from_insert(o)
        self.b_in.setChecked(False)

    def from_insert(self, o):
        import Part
        sh = model.closed_part(self.mb, o)
        lay = json.loads(self.mb.Layout)
        best = None
        for k in ("a", "b"):                          # the plate that holds most of the insert
            b = lay[k]
            c = sh.common(Part.makeBox(b[1] - b[0], b[3] - b[2], b[5] - b[4], App.Vector(b[0], b[2], b[4])))
            if c.Volume > 1 and (best is None or c.Volume > best[1].Volume):
                best = (k, c)
        if best is None:
            error("This part does not lie in the A or B plate yet. Place it first.")
            return
        k, c = best
        bb = c.BoundBox
        self.plate.setCurrentIndex(self.plate.findData(k))
        rnd = abs(bb.XLength - bb.YLength) < 1e-3 and abs(c.Volume / bb.ZLength - 3.14159265 * bb.XLength ** 2 / 4) < \
            0.02 * bb.XLength ** 2
        self.shape.setCurrentIndex(self.shape.findData("round" if rnd else "rect"))
        self.X.setValue(bb.XLength)
        self.Y.setValue(bb.YLength)
        t = lay[k][5] - lay[k][4]
        dep = (bb.ZMax - lay[k][4]) if k == "a" else (lay[k][5] - bb.ZMin)
        self.thr.setChecked(dep > t - 1e-3)
        if dep < t:
            self.dep.setValue(dep)
        rs = [fc.Surface.Radius for fc in c.Faces if hasattr(fc.Surface, "Radius") and hasattr(fc.Surface, "Axis")
              and abs(abs(fc.Surface.Axis.z) - 1) < 1e-6 and abs(fc.ParameterRange[1] - fc.ParameterRange[0] - 1.5708) < 0.01]
        self.R.setValue(min(rs) if rs and not rnd else 0)
        self.table.setRowCount(0)
        self.add_row(bb.Center.x, bb.Center.y)

    def apply(self):
        self.fe.set_pocket(self.mb, self.obj, dict(
            PocketShape=self.shape.currentData(), Plate=self.plate.currentData(), SizeX=self.X.value(), SizeY=self.Y.value(),
            Depth=self.dep.value(), Through=self.thr.isChecked(), Radius=self.R.value() if self.R.isEnabled() else 0.0,
            Taper=self.tap.value()), self.points())


def open_gate(obj=None):
    mb = model.controller(obj) if obj else the_moldbase()
    if mb:
        from . import sketches
        if not sketches.runners(mb):
            error("Make the runner first. The gate joins the cavity to the nearest runner.")
            return
        d = GateDialog(mb, obj)
        d.show()
        return d


def open_pocket(obj=None):
    mb = model.controller(obj) if obj else the_moldbase()
    if mb:
        d = PocketDialog(mb, obj)
        d.show()
        return d


def open_runner(obj=None):
    mb = model.controller(obj) if obj else the_moldbase()
    if mb:
        d = RunnerDialog(mb, obj)
        d.show()
        return d


def open_pinset(obj=None):
    mb = model.controller(obj) if obj else the_moldbase()
    if mb:
        d = PinSetDialog(mb, obj)
        d.show()
        return d


def offer_update(mb):
    """The assembly shows the saved part files, so new holes appear only after these are written again."""
    from . import export
    old = export.stale(mb)
    if not old:
        return
    pref = App.ParamGet("User parameter:BaseApp/Preferences/Mod/MoldBaseDesign")
    if not pref.GetBool("AlwaysUpdate", False):
        q = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Question, "Export Parts",
                                  "%d saved plate file(s) do not have this change yet:\n%s\n\nUpdate them now? "
                                  "Your own features in them stay." % (len(old), ", ".join(old)),
                                  QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, main())
        cb = QtWidgets.QCheckBox("Always update without asking")
        q.setCheckBox(cb)
        if q.exec_() != QtWidgets.QMessageBox.Yes:
            warn_stale(mb)
            return
        if cb.isChecked():
            pref.SetBool("AlwaysUpdate", True)
    QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
    try:
        r = export.update_saved(mb)
    except Exception as e:
        QtWidgets.QApplication.restoreOverrideCursor()
        error(e, "Export Parts")
        return
    QtWidgets.QApplication.restoreOverrideCursor()
    if r["bad"] or r["failed"]:
        report(r)


class LockDialog(Dialog):
    key = "lock"

    def __init__(self, mb):
        super().__init__("Lock Positions", mb.Document)
        from . import guard
        self.g, self.mb = guard, mb
        self.box.addWidget(QtWidgets.QLabel("Plates, screws and pins of the mold base are always locked.\n"
                                            "Tick your own parts that must stay where they are now."))
        self.list = QtWidgets.QListWidget()
        self.parts = guard.user_parts(mb)
        for o in self.parts:
            i = QtWidgets.QListWidgetItem(o.Label)
            i.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsUserCheckable)
            i.setCheckState(QtCore.Qt.Checked if guard.ground_joints(self.doc, o) else QtCore.Qt.Unchecked)
            self.list.addItem(i)
        self.box.addWidget(self.list)
        self.box.addWidget(QtWidgets.QLabel("OK also puts back everything of the mold base that has moved."))
        self.buttons()

    def apply(self):
        model.upgrade(self.mb)
        model.arrange(self.mb)
        self.g.heal(self.mb)
        for i, o in enumerate(self.parts):
            self.g.set_lock(o, self.list.item(i).checkState() == QtCore.Qt.Checked)
        for c in model.components(self.mb):
            c.touch()
        self.doc.recompute()
        model.hide_locks(self.mb)


def open_lock():
    mb = the_moldbase()
    if mb:
        d = LockDialog(mb)
        d.show()
        return d


class CutPartDialog(Dialog):
    key = "cutpart"

    def __init__(self, mb):
        super().__init__("Cut Holes in Part", mb.Document)
        self.mb, self.src = mb, None
        lab = QtWidgets.QLabel("Click a part of the assembly (core insert, cavity insert ...).\n"
                               "Every screw and pin that passes through it will make its hole.\n"
                               "The original part is hidden, not changed.")
        self.box.addWidget(lab)
        self.name = QtWidgets.QLineEdit()
        self.name.setReadOnly(True)
        self.name.setPlaceholderText("Nothing picked yet")
        self.box.addWidget(self.name)
        self.buttons()
        Gui.Selection.clearSelection()
        self.observer = _Picker(self)
        Gui.Selection.addObserver(self.observer)

    def picked(self, doc, obj, sub, pnt):
        o = part_from_pick(self.mb, doc, obj, sub)
        if o is None:
            return
        self.src = o
        self.name.setText(o.Label)

    def apply(self):
        if not self.src:
            raise ValueError("Pick a part first. Mold base plates are cut automatically already.")
        if self.src.Document != self.doc:
            raise ValueError("The part must be in this file (a link to an outside file is fine).")
        model.cut_part(self.mb, self.src)


class JoinDialog(Dialog):
    key = "join"

    def __init__(self, mb):
        super().__init__("Join Parts", mb.Document)
        from . import guard, join
        self.mb, self.j, self.row = mb, join, None
        self.box.addWidget(QtWidgets.QLabel("The second part becomes a piece of the main part.\n"
                                            "Both must lie in the same half of the mold and touch each other."))
        self.parts = list(model.solo(mb))
        cut = [p.Source for p in model.plates(mb) if p.Role == "custom"]
        self.parts += [o for o in guard.user_parts(mb, True) if o not in cut and join.has_solid(o)]
        items = [("Choose ...", -1)] + [(o.Source.Label if getattr(o, "Role", "") == "custom" and o.Source else o.Label, i)
                                        for i, o in enumerate(self.parts)]
        self.c, self.b = [], []
        f = QtWidgets.QFormLayout()
        for n, lab in enumerate(("Main part", "Join into it")):
            h, c, b = QtWidgets.QHBoxLayout(), combo(items), QtWidgets.QPushButton("Pick in 3D")
            b.setCheckable(True)
            b.setAutoDefault(False)
            b.toggled.connect(lambda on, n=n: self.set_row(n, on))
            h.addWidget(c, 1)
            h.addWidget(b)
            f.addRow(lab, h)
            self.c.append(c)
            self.b.append(b)
        self.box.addLayout(f)
        self.fill = QtWidgets.QCheckBox("Close the gap between the part and its Insert Pocket")
        self.fill.setChecked(True)
        self.box.addWidget(self.fill)
        self.old = [q for p in model.plates(mb) for q in (getattr(p, "Merged", None) or [])]
        self.list = QtWidgets.QListWidget()
        self.list.setMaximumHeight(90)
        for q in self.old:
            i = QtWidgets.QListWidgetItem("%s  in  %s" % (q.Source.Label if q.Role == "custom" and q.Source else q.Label,
                                                          model.merged_into(q).Label))
            i.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsUserCheckable)
            i.setCheckState(QtCore.Qt.Checked)
            self.list.addItem(i)
        if self.old:
            self.box.addWidget(QtWidgets.QLabel("Joined now (untick to separate again)"))
            self.box.addWidget(self.list)
        self.info = QtWidgets.QLabel()
        self.info.setWordWrap(True)
        self.box.addWidget(self.info)
        self.buttons()
        for c in self.c:
            c.currentIndexChanged.connect(lambda *a: self.tell())
        self.tell()
        self.resize(420, self.sizeHint().height())
        n = 0                                        # two parts selected before the command: use them in that order
        for s in Gui.Selection.getSelectionEx("", 0):
            for sub in (s.SubElementNames or ("",)):
                k = self.find(s.DocumentName, s.ObjectName, sub)
                if k is not None and n < 2 and k not in [c.currentData() for c in self.c]:
                    self.c[n].setCurrentIndex(self.c[n].findData(k))
                    n += 1
        if n < 2:
            self.b[n].setChecked(True)

    def tell(self, text=""):
        """One line that always says what is missing."""
        a, b = (c.currentData() for c in self.c)
        if not text:
            text = "Choose the main part." if a < 0 else "Now choose the part to join into it." if b < 0 else \
                "Choose two different parts." if a == b else "Ready. Press OK to join."
        self.info.setText(text)

    def set_row(self, n, on):
        if on:
            self.b[1 - n].setChecked(False)
            self.stop_pick()
            self.row = n
            Gui.Selection.clearSelection()
            self.observer = _Picker(self)
            Gui.Selection.addObserver(self.observer)
        elif self.row == n:
            self.row = None
            self.stop_pick()

    def find(self, doc, obj, sub):
        """Index of the picked plate or part in the lists."""
        from . import export
        o = App.getDocument(doc).getObject(obj)
        chain = [o]
        for part in (sub or "").split("."):
            n = chain[-1].Document.getObject(part) if part and chain[-1] is not None else None
            if n is None:
                break
            chain.append(n)
        for o in reversed(chain):
            if o in self.parts:
                return self.parts.index(o)
            for i, p in enumerate(self.parts):
                if hasattr(p, "Role") and (export.link_of(p) == o or (p.Role == "custom" and p.Source == o)):
                    return i
        o = part_from_pick(self.mb, doc, obj, sub, True)
        return self.parts.index(o) if o in self.parts else None

    def picked(self, doc, obj, sub, pnt):
        i, n = self.find(doc, obj, sub), self.row
        if n is None:
            return
        if i is None:
            o = App.getDocument(doc).getObject(obj)
            self.tell("This cannot be joined: %s. Pick a plate or a solid part of this assembly (no screw, pin or sketch)."
                      % " / ".join([o.Label if o else obj] + [s for s in (sub or "").split(".") if s]))
            return
        self.c[n].setCurrentIndex(self.c[n].findData(i))
        self.b[n].setChecked(False)
        if n == 0 and self.c[1].currentData() < 0:
            QtCore.QTimer.singleShot(0, lambda: self.b[1].setChecked(True))

    def apply(self):
        out = [q for i, q in enumerate(self.old) if self.list.item(i).checkState() != QtCore.Qt.Checked]
        a, b = (c.currentData() for c in self.c)
        if not out and (a < 0 or b < 0):
            raise ValueError("Choose the main part and the part to join into it.")
        for q in out:
            self.j.separate(self.mb, q)
        if a >= 0 and b >= 0:
            _, self.warnings = self.j.join(self.mb, self.parts[a], self.parts[b], self.fill.isChecked())


def open_join():
    mb = the_moldbase()
    if mb:
        d = JoinDialog(mb)
        d.show()
        return d


# ------------------------------------------------------------------ drawing and lists
class DrawingDialog(Dialog):
    key = "drawing"

    def __init__(self, mb):
        super().__init__("Plate Drawing", mb.Document)
        self.mb = mb
        self.list = QtWidgets.QListWidget()
        self.list.setSelectionMode(QtWidgets.QAbstractItemView.ExtendedSelection)
        self.ps = model.solo(mb)
        for p in self.ps:
            self.list.addItem(p.Label)
        self.box.addWidget(QtWidgets.QLabel("Plates to draw (Ctrl for several)"))
        self.box.addWidget(self.list)
        self.buttons()

    def apply(self):
        rows = [i.row() for i in self.list.selectedIndexes()]
        if not rows:
            raise ValueError("Choose at least one plate.")
        from . import drawing
        for r in rows:
            drawing.make_page(self.mb, self.ps[r])


class ExportDialog(Dialog):
    key = "export"

    def __init__(self, mb):
        super().__init__("Export Parts", mb.Document)
        from . import export, join
        self.mb, self.ex = mb, export
        rec = export.records(mb)
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderLabels(["Part", "Qty", "Saved file"])
        old = export.stale(mb)
        self.g1 = self.group("Plates")
        for p in sorted(model.solo(mb), key=lambda p: [k for k, _, _ in model.PLATES].index(p.Role)
                        if p.Role in model.PLATE_LABEL else 99):
            r = rec.get(export.plate_key(p))
            self.item(self.g1, p.Label, 1, p.Name, export.plate_key(p) not in rec.get("skipped", []),
                      ("out of date" if p.Label in old else "up to date") if r else ("new" if rec else ""))
        self.g2 = self.group("Pins, screws and other components")
        cs = model.components(mb)
        for k in export.KIND_ORDER:
            n = len([c for c in cs if c.Kind == k])
            if n:
                had = any(q.startswith("pin:") for q in rec) if k == "ejector_pin" else False
                names = {"comp:" + model.comp_name(c) for c in cs if c.Kind == k}
                had = had or any(q.split("|")[0] in names for q in rec)
                self.item(self.g2, model.KIND_LABEL[k], n, k, had if rec else k == "ejector_pin", "saved" if had else "")
        self.tree.expandAll()
        for i in range(3):
            self.tree.resizeColumnToContents(i)
        self.box.addWidget(self.tree)
        h = QtWidgets.QHBoxLayout()
        for lab, g, on in (("All plates", self.g1, True), ("No plates", self.g1, False),
                           ("All components", self.g2, True), ("No components", self.g2, False)):
            b = QtWidgets.QPushButton(lab)
            b.setAutoDefault(False)
            b.clicked.connect(lambda _=False, g=g, on=on: self.check(g, on))
            h.addWidget(b)
        self.box.addLayout(h)
        self.each = QtWidgets.QCheckBox("Separate file for every ejector pin (for pins trimmed to different lengths)")
        self.each.setChecked(any(q.startswith("pin:") for q in rec))
        self.each.setToolTip("Off: one file for each pin size, however many pins use it.")
        self.box.addWidget(self.each)
        self.link = QtWidgets.QCheckBox("Show the saved plate files in this assembly")
        self.link.setToolTip("Work done in a plate file (pockets, water lines ...) is then visible here.")
        self.link.setChecked(not rec or any(export.link_of(p) for p in model.plates(mb)))
        self.box.addWidget(self.link)
        self.own = QtWidgets.QCheckBox("Update inserts in their own part file (no second file)")
        self.own.setToolTip("On: holes, runners and gates are added to the part file the insert came from, as a last step.\n"
                            "Off: the insert with holes is saved as a new part, the original stays as it is.")
        cut = [p for p in model.solo(mb) if p.Role == "custom"]
        able = any(join.own_file(mb, p)[0] is not None for p in cut)
        self.own.setChecked(rec.get("own", able) and able)
        self.own.setEnabled(able)
        self.own.setVisible(bool(cut))
        self.box.addWidget(self.own)
        h = QtWidgets.QHBoxLayout()
        self.dir = QtWidgets.QLineEdit(export.folder(mb))
        b = QtWidgets.QPushButton("...")
        b.setAutoDefault(False)
        b.clicked.connect(self.browse)
        h.addWidget(QtWidgets.QLabel("Folder"))
        h.addWidget(self.dir)
        h.addWidget(b)
        self.box.addLayout(h)
        note = QtWidgets.QLabel("Exporting again updates the holes and size of a saved part.\n"
                                "Features you made in its Body stay. The assembly is saved too.")
        self.box.addWidget(note)
        self.buttons()
        self.okb.setText("Export")
        self.resize(520, 620)

    def group(self, name):
        g = QtWidgets.QTreeWidgetItem(self.tree, [name])
        g.setFlags(QtCore.Qt.ItemIsEnabled)
        return g

    def item(self, g, label, n, data, on, state):
        i = QtWidgets.QTreeWidgetItem(g, [label, str(n), state])
        i.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsUserCheckable)
        i.setCheckState(0, QtCore.Qt.Checked if on else QtCore.Qt.Unchecked)
        i.setData(0, QtCore.Qt.UserRole, data)

    def check(self, g, on):
        for i in range(g.childCount()):
            g.child(i).setCheckState(0, QtCore.Qt.Checked if on else QtCore.Qt.Unchecked)

    def chosen(self, g):
        return [g.child(i).data(0, QtCore.Qt.UserRole) for i in range(g.childCount())
                if g.child(i).checkState(0) == QtCore.Qt.Checked]

    def browse(self):
        d = QtWidgets.QFileDialog.getExistingDirectory(self, "Folder for the part files", self.dir.text())
        if d:
            self.dir.setText(d)

    def ok(self):                    # files cannot be undone, so this window does not use an undo step
        d = self.dir.text().strip()
        if not d:
            return error("Choose a folder.")
        bar = QtWidgets.QProgressDialog("Saving parts ...", "Stop", 0, 100, self)
        bar.setWindowModality(QtCore.Qt.WindowModal)
        bar.setMinimumDuration(0)

        def step(i, n, name):
            bar.setMaximum(n)
            bar.setValue(i)
            bar.setLabelText(name)
            QtWidgets.QApplication.processEvents()
            return not bar.wasCanceled()
        try:
            r = self.ex.export(self.mb, self.chosen(self.g1), self.chosen(self.g2), self.each.isChecked(), d,
                               self.link.isChecked(), step, own=self.own.isChecked())
        except Exception as e:
            bar.close()
            if not isinstance(e, ValueError):
                import traceback
                App.Console.PrintError(traceback.format_exc())
            return error(e, "Export Parts")
        bar.close()
        self.accept()
        report(r)


def report(r):
    t = "New files: %d\nUpdated: %d\nAlready up to date: %d\n\n%s" % (
        len(r["new"]), len(r["updated"]), len(r["same"]), r["folder"])
    if r["bad"]:
        t += "\n\nOpen these files, a feature of yours no longer fits the new shape:\n" + "\n".join(r["bad"])
    if r.get("notes"):
        t += "\n\n" + "\n".join(r["notes"])
    if r["failed"]:
        t += "\n\nNot saved:\n" + "\n".join(r["failed"])
    (QtWidgets.QMessageBox.warning if r["bad"] or r["failed"] else QtWidgets.QMessageBox.information)(main(), "Export Parts", t)


def open_export():
    mb = the_moldbase()
    if not mb:
        return
    if not mb.Document.FileName:
        error("Save the assembly first (File > Save), then press Export Parts again.\n"
              "The part files go into a folder next to it.", "Export Parts")
        return
    d = ExportDialog(mb)
    d.show()
    return d


def warn_stale(mb):
    """After a change: remind that saved part files need a new export."""
    from . import export
    try:
        n = len(export.stale(mb))
        if n:
            main().statusBar().showMessage("%d saved plate file(s) are out of date - press Export Parts" % n, 15000)
            App.Console.PrintWarning("Mold Base: %d saved plate file(s) are out of date, press Export Parts.\n" % n)
    except Exception as e:
        App.Console.PrintLog("Mold Base: %s\n" % e)


def open_cut():
    mb = the_moldbase()
    if mb:
        d = CutPartDialog(mb)
        d.show()
        return d


def open_drawing():
    mb = the_moldbase()
    if mb:
        d = DrawingDialog(mb)
        d.show()
        return d


def make_bom():
    mb = the_moldbase()
    if not mb:
        return
    from . import drawing
    doc = mb.Document
    doc.openTransaction("Mold base BOM")
    drawing.make_bom(mb)
    doc.commitTransaction()


# ------------------------------------------------------------------ commands
class _Cmd:
    def __init__(self, icon, text, tip, fn, needs=True):
        self.i, self.t, self.p, self.fn, self.needs = icon, text, tip, fn, needs

    def GetResources(self):
        return {"Pixmap": ICON(self.i), "MenuText": self.t, "ToolTip": self.p}

    def IsActive(self):
        doc = App.ActiveDocument
        if not doc:
            return False
        if self.needs:
            return bool(moldbases(doc))
        return bool(model.assemblies(doc)) or not doc.Objects

    def Activated(self):
        self.fn()


COMMANDS = [
    ("MoldBase_Insert", _Cmd("MoldBase", "Mold Base", "Choose a mold base from the catalogue, or edit the existing one",
                             lambda: open_moldbase(), False)),
    ("MoldBase_Screw", _Cmd("Bolt", "Screw", "Add socket head screws; holes, counterbores and threads are cut automatically",
                            lambda: open_component("screw"))),
    ("MoldBase_Dowel", _Cmd("Dowel", "Dowel Pin", "Add dowel pins", lambda: open_component("dowel"))),
    ("MoldBase_Ejector", _Cmd("Ejector", "Ejector Pin", "Add ejector pins", lambda: open_component("ejector_pin"))),
    ("MoldBase_PinSet", _Cmd("PinSet", "Ejector Pins from Sketch", "Ejector pins and their holes at the points of a sketch",
                             lambda: open_pinset())),
    ("MoldBase_Runner", _Cmd("Runner", "Runner", "Runner along a sketch, with trapezoid or round cross-section",
                             lambda: open_runner())),
    ("MoldBase_Gate", _Cmd("Gate", "Gate", "Edge gate or submarine gate between cavity and runner", lambda: open_gate())),
    ("MoldBase_Pocket", _Cmd("Pocket", "Insert Pocket", "Pocket for a core or cavity insert, rectangular or round",
                             lambda: open_pocket())),
    ("MoldBase_Pillar", _Cmd("Pillar", "Support Pillar", "Add support pillars", lambda: open_component("pillar"))),
    ("MoldBase_Ring", _Cmd("Ring", "Locating Ring", "Add the locating ring", lambda: open_component("ring"))),
    ("MoldBase_Sprue", _Cmd("Sprue", "Sprue Bush", "Add the sprue bush", lambda: open_component("sprue"))),
    ("MoldBase_Lock", _Cmd("Lock", "Lock Positions", "Put the mold base back in place and lock your own inserts",
                           lambda: open_lock())),
    ("MoldBase_CutPart", _Cmd("CutPart", "Cut Holes in Part", "Cut the screw and pin holes in another part of the assembly",
                              lambda: open_cut())),
    ("MoldBase_Join", _Cmd("Join", "Join Parts", "Make a part (an insert, for example) one piece with a plate or another part",
                           lambda: open_join())),
    ("MoldBase_Export", _Cmd("Export", "Export Parts", "Save the plates (and pins, if wanted) as separate part files with an "
                             "editable Body", lambda: open_export())),
    ("MoldBase_Drawing", _Cmd("Drawing", "Plate Drawing", "Drawing with hole and thread callouts", lambda: open_drawing())),
    ("MoldBase_BOM", _Cmd("BOM", "Parts List", "Spreadsheet with all plates, screws and pins", lambda: make_bom())),
]

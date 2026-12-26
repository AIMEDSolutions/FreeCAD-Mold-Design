# SPDX-License-Identifier: LGPL-2.1-or-later
# Copyright (c) 2026 Zaki ur Rahman

"""TechDraw pages with hole callouts, and the parts list."""
import glob
import json
import os

import FreeCAD as App

from . import model


def template():
    base = os.path.join(App.getResourceDir(), "Mod", "TechDraw", "Templates")
    for pat in ("**/A3_Landscape_blank.svg", "**/A3_Landscape*.svg", "**/*A3*andscape*.svg", "**/*andscape*.svg"):
        f = sorted(glob.glob(os.path.join(base, pat), recursive=True))
        if f:
            return f[0]
    raise ValueError("No TechDraw template was found in this FreeCAD installation.")


def make_page(mb, plate):
    doc = mb.Document
    groups = model.hole_groups(plate)
    page = doc.addObject("TechDraw::DrawPage", "Page")
    page.Label = "Drawing - " + plate.Label
    t = doc.addObject("TechDraw::DrawSVGTemplate", "Template")
    t.Template = template()
    page.Template = t
    bb = plate.Shape.BoundBox
    cx, cy = bb.Center.x, bb.Center.y
    # drawing frame 420 x 297: views left, table right
    fit = min(150.0 / bb.XLength, 175.0 / bb.YLength)
    scale = next((s for s in (2, 1, 0.5, 0.4, 0.25, 0.2, 0.1) if s <= fit), 0.05)
    # look at the side that has most of the counterbores and threads
    n = lambda s: sum(len(g[3]) for g in groups if g[1] == s)
    below = n("bottom") > n("top")
    V = App.Vector

    def view(name, d, xd, x, y, hidden):
        v = doc.addObject("TechDraw::DrawViewPart", name)
        page.addView(v)
        v.Source = [plate]
        v.Direction, v.XDirection = d, xd
        v.ScaleType, v.Scale = "Custom", scale
        v.X, v.Y = x, y
        v.HardHidden = hidden
        v.SmoothVisible = v.SeamVisible = False
        return v
    vx, vy = 118, 175
    main = view("Plan", V(0, 0, -1 if below else 1), V(1, 0, 0), vx, vy, True)
    main.Label = "Seen from " + ("below" if below else "above")
    front = view("Front", V(0, -1, 0), V(1, 0, 0), vx, vy - bb.YLength * scale / 2 - bb.ZLength * scale / 2 - 22, True)
    front.Label = "Front"

    for lab, side, txt, pts in groups:
        if side == "side":
            continue
        for x, y in pts:                      # balloon with the hole letter at every hole
            b = doc.addObject("TechDraw::DrawViewBalloon", "Hole")
            b.SourceView = main
            sy = -1 if below else 1
            ox, oy = x - cx, (y - cy) * sy
            b.OriginX, b.OriginY = ox, oy
            b.X, b.Y = ox + (9 / scale if ox >= 0 else -9 / scale), oy + 7 / scale
            b.Text = lab
            page.addView(b)
            b.X, b.Y = ox + (9 / scale if ox >= 0 else -9 / scale), oy + 7 / scale

    box = None if plate.Role == "custom" else json.loads(plate.Box)
    lines = ["%s   -   %s" % (plate.Label, mb.Label)]
    if box:
        lines.append("%g x %g x %g mm    Scale %g" % (box[1] - box[0], box[3] - box[2], box[5] - box[4], scale))
    if getattr(plate, "Chamfer", None) is not None and plate.Chamfer.Value > 0:
        lines.append("Datum corner (+X, -Y): chamfer %g x 45 deg, full thickness" % plate.Chamfer.Value)
    for n in getattr(plate, "Notes", []):
        lines.append(n)
    lines.append("Plan view: %s.  X, Y from plate centre, seen from above." % main.Label.lower())
    lines.append("")
    for lab, side, txt, pts in groups:
        lines.append("%s   %d x  %s" % (lab, len(pts), txt))
        where = {"top": "from top", "bottom": "from bottom", "side": "end faces"}[side]
        xy = ["(%g, %g)" % p for p in pts]
        lines.append("      %s:  %s" % (where, "  ".join(xy[:4])))
        for i in range(4, len(xy), 4):
            lines.append("            " + "  ".join(xy[i:i + 4]))
    size = min(4.0, 200.0 / max(len(lines), 1) / 1.6)
    a = doc.addObject("TechDraw::DrawViewAnnotation", "HoleTable")
    page.addView(a)
    a.Text = lines
    a.TextSize = size
    a.MaxWidth = -1
    a.LineSpace = 100
    a.X, a.Y = 305, 160
    a.Label = "Hole table " + plate.Label
    doc.recompute()
    if App.GuiUp:
        page.ViewObject.show()
    return page


def make_bom(mb):
    doc = mb.Document
    lab = "Parts list " + mb.Label
    sh = next((o for o in doc.Objects if o.isDerivedFrom("Spreadsheet::Sheet") and getattr(o, "MoldBaseBOM", "") == mb.Name), None)
    if sh is None:
        sh = doc.addObject("Spreadsheet::Sheet", "PartsList")
        sh.addProperty("App::PropertyString", "MoldBaseBOM")
        sh.MoldBaseBOM = mb.Name
    sh.Label = lab
    sh.clearAll()
    for i, h in enumerate(("Part", "Size", "Qty", "Note")):
        sh.set("ABCD"[i] + "1", h)
    sh.setStyle("A1:D1", "bold")
    for r, row in enumerate(model.bom(mb), 2):
        for i, v in enumerate(row):
            sh.set("%s%d" % ("ABCD"[i], r), str(v) if i == 2 else "'" + str(v))
    sh.setColumnWidth("A", 190)
    sh.setColumnWidth("B", 190)
    sh.setColumnWidth("D", 170)
    doc.recompute()
    if App.GuiUp:
        sh.ViewObject.doubleClicked()
    return sh

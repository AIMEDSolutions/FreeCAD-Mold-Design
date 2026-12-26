# SPDX-License-Identifier: LGPL-2.1-or-later
# Copyright (c) 2026 Zaki ur Rahman

"""Tree icons, double-click behaviour and clean deletion."""
import os

import FreeCAD as App
import FreeCADGui as Gui

from . import std

ICON = lambda n: os.path.join(std.ROOT, "icons", n + ".svg")


class _VP:
    icon = "MoldBase"

    def __init__(self, vo):
        vo.Proxy = self

    def attach(self, vo):
        self.Object = vo.Object

    def getIcon(self):
        return ICON(self.icon)

    def dumps(self):
        return None

    def loads(self, s):
        return None

    __getstate__ = dumps
    __setstate__ = loads

    def claimChildren(self):
        return []

    def setEdit(self, vo, mode=0):
        return False


class MoldBaseView(_VP):
    def doubleClicked(self, vo):
        from . import gui
        gui.open_moldbase(vo.Object)
        return True

    def onDelete(self, vo, sub):
        from . import model
        model.remove_all(vo.Object)
        return True


class PlateView(_VP):
    icon = "Plate"

    def getDisplayModes(self, vo):
        return []

    def doubleClicked(self, vo):
        from . import gui, model
        if vo.Object.Role != "custom":
            gui.open_moldbase(model.controller(vo.Object))
        return True

    def onDelete(self, vo, sub):
        from . import export, model
        o = vo.Object
        if o.Role == "custom":
            if o.Source and o.Source.ViewObject:
                o.Source.ViewObject.Visibility = True
        elif model.controller(o):
            App.Console.PrintWarning("%s was deleted; double-click the mold base and press OK to bring it back.\n" % o.Label)
        model.release(model.controller(o), o)
        export.drop_link(o)
        model.unground(o.Document, [o])
        return True


class RunnerView(_VP):
    icon = "Runner"

    def doubleClicked(self, vo):
        from . import gui
        gui.open_runner(vo.Object)
        return True

    def onDelete(self, vo, sub):
        for p in vo.Object.InList:
            if hasattr(p, "Role"):
                p.touch()
        return True


class GateView(RunnerView):
    icon = "Gate"

    def doubleClicked(self, vo):
        from . import gui
        gui.open_gate(vo.Object)
        return True


class PocketView(RunnerView):
    icon = "Pocket"

    def doubleClicked(self, vo):
        from . import gui
        gui.open_pocket(vo.Object)
        return True


class PinSetView(_VP):
    icon = "PinSet"

    def doubleClicked(self, vo):
        from . import gui
        gui.open_pinset(vo.Object)
        return True

    def onDelete(self, vo, sub):
        from . import sketches
        for c in sketches.pins_of(vo.Object):
            vo.Object.Document.removeObject(c.Name)
        return True


class ComponentView(_VP):
    icon = "Bolt"

    def getIcon(self):
        try:
            k = self.Object.Kind
        except Exception:
            k = "screw"
        return ICON({"screw": "Bolt", "ejector_pin": "Ejector", "pillar": "Pillar", "ring": "Ring", "sprue": "Sprue",
                     "dowel": "Dowel"}.get(k, "Pin"))

    def doubleClicked(self, vo):
        from . import gui, model
        o = vo.Object
        if getattr(o, "Set", "") and o.Document.getObject(o.Set):
            gui.open_pinset(o.Document.getObject(o.Set))
        elif o.Key:
            gui.open_moldbase(model.controller(o))
        else:
            gui.open_component(o.Kind, o)
        return True

    def onDelete(self, vo, sub):
        for p in vo.Object.InList:            # the holes this part made must close again
            if hasattr(p, "Role"):
                p.touch()
        return True

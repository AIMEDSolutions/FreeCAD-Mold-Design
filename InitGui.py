# SPDX-License-Identifier: LGPL-2.1-or-later
# Copyright (c) 2026 Zaki ur Rahman

import FreeCADGui as Gui


class MoldBaseDesignWorkbench(Gui.Workbench):
    MenuText = "Mold Design"
    ToolTip = "Mold base assemblies from the LKM catalogue, with automatic holes and threads"

    def __init__(self):
        from mbd import std
        import os
        self.__class__.Icon = os.path.join(std.ROOT, "icons", "MoldBase.svg")

    def Initialize(self):
        from mbd import gui
        names = []
        for n, c in gui.COMMANDS:
            Gui.addCommand(n, c)
            names.append(n)
        self.appendToolbar("Mold Base", names[:1])
        self.appendToolbar("Mold Components", names[1:11])
        self.appendToolbar("Mold Tools", names[11:])
        self.appendMenu("Mold Base", names[:1] + ["Separator"] + names[1:11] + ["Separator"] + names[11:])

    def GetClassName(self):
        return "Gui::PythonWorkbench"


Gui.addWorkbench(MoldBaseDesignWorkbench())

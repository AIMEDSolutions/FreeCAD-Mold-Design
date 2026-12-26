# Mold Design for FreeCAD

A FreeCAD workbench for injection mold bases. Choose a side gate mold base, and every plate, pin, bush and screw is built
as its own part in an assembly. Screws and pins make their own clearance holes, counterbores and threads.

![A mold base, closed and open](docs/mold_base.png)

## What it does

- Parametric side gate mold bases, 83 sizes (1515 to 6080), as an assembly with a fixed and a moving half
- Screws, dowels, ejector pins, support pillars, locating ring and sprue bush, with automatic holes
- Runners and ejector pins from sketches, edge and submarine gates, insert pockets
- Your own core and cavity inserts get the same holes, and can be joined with a plate
- Every plate can be saved as a part file with a Part Design Body; your own features stay when the mold base changes
- Plate drawings with all hole positions, and a parts list

![Gate, insert pocket and ejector pin windows](docs/windows.png)

## Installation

Needs FreeCAD 1.0 or newer with the built-in Assembly workbench. Tested with FreeCAD 26.3 on Linux, and in use on Windows 11.

**From this repository:** in FreeCAD open *Edit > Preferences > Addon Manager*, add
`https://github.com/AIMEDSolutions/FreeCAD-Mold-Design` with branch `main` to the custom repositories, then install
*Mold Design* with *Tools > Addon manager*.

**By hand:** download the repository as a ZIP file and unpack it into FreeCAD's `Mod` folder. In the Python console,
`App.getUserAppDataDir()` prints the folder that contains `Mod`. Restart FreeCAD.

If you used a version called *Mold Base Design*, delete its folder `MoldBaseDesign` first. Your files stay usable.

## How to use it

1. New file, choose the **Mold Design** workbench, press **Mold Base**. (An empty file gets an assembly by itself.)
2. Choose size, type and plate thicknesses, press OK. Double-click the mold base in the tree to change it later.
3. Add screws, dowels, ejector pins, support pillars, locating ring and sprue bush from the toolbar.
4. **Cut Holes in Part** makes the same holes in your own core or cavity insert.
5. **Plate Drawing** makes an A3 page with the thread, drill and position of every hole.
6. **Export Parts** saves every plate as its own FCStd file with a PartDesign Body. Work on that Body as usual.
   Pins and screws are optional. After a change to the mold base press Export Parts again: size and holes are
   updated, your own features stay. Z=0 is the underside of a plate; in the B plate it is the parting face.
7. The mold is split into two sub-assemblies, Fixed Side (Cavity) and Moving Side (Core). Files from an older version
   are converted when you double-click the mold base and press OK.
8. The corner with the offset guide pin is the datum corner; its chamfer is set in the mold base window.
9. **Runner**: draw the centre lines in a sketch parallel to the parting face, choose the sketch and the cross-section
   (trapezoid, round, half round). It is cut into the plates and the inserts you pick.
10. **Ejector Pins from Sketch**: one pin for every point of the sketch. The head sits at the underside of the retainer
    plate, the pin ends at the insert surface. Runner and pins follow later changes of the sketch.
11. **Gate**: edge gate at the middle of a picked cavity edge or at a sketch point; submarine gate at a sketch point
    inside the cavity. The gate joins the nearest runner, so make the runner first.
12. **Insert Pocket**: rectangular (corner radius) or round pocket in the A or B plate, with optional taper.
    The size can be taken from an insert that is already in place.
13. Ejector pins: head sizes to JIS, DIN 1530 or your own. The LKM catalogue used here has no ejector pin table.
14. All parts of the mold base are locked. If a joint moves one of them it is put back and the insert moves instead.
    **Lock Positions** repairs the positions and locks your own inserts.
15. **Join Parts** makes a second part (an insert, a plate) one piece with the main part. Untick it in the same window to
    separate it again. The gap to its Insert Pocket is closed; recesses in the part stay open.
16. **Export Parts > Update inserts in their own part file** adds holes, runners and gates to the file the insert came from,
    as a last step in its Body, instead of saving a second file. Untick and export again to take them out.

## Where the sizes come from

From the catalogue: plate sizes and thicknesses, all hole positions, guide pins and bushes, return pins, eyebolt holes.
Not in the catalogue, workshop standards were used: screw lengths, head and clearance holes (ISO 4762),
counterbores, ejector pin heads (DIN 1530), clearances around pins.

Another vendor is another JSON file in `catalogs`, in the same form as `lkm.json`.

**Check every size against the supplier's current catalogue before you order or cut steel.**

LKM is a trademark of its owner. This project is not made, checked or endorsed by LKM. The name only says which
mold bases the sizes fit.

## Help and bugs

Please open an [issue](https://github.com/AIMEDSolutions/FreeCAD-Mold-Design/issues) with your FreeCAD version
(*Help > About FreeCAD > Copy to clipboard*), what you did, and a small example file if you can share one.

## How it was made

Designed and directed by Zaki ur Rahman, mold designer, at AIMED Solutions. The code was written with the help of an
AI assistant (Claude by Anthropic).

## License

Copyright (c) 2026 Zaki ur Rahman

LGPL-2.1-or-later, see [LICENSE](LICENSE). The software comes without any warranty.

#!/usr/bin/env python3
"""Turn ground shaped by hand in the editor into smooth terrain.

Shape the ground in the engine's editor: E for edit mode, select an area,
H for heightmap mode, the mouse wheel to raise and lower it (hold 9 and
turn the wheel to change the brush), and /savemap sculpt. Then

    python3 tools/examples/sculpt_to_mesh.py games/platformer/maps/sculpt.ogz [newname]

reads the map's ground, rounds off the facets of its cubes and writes, next
to it, a map (sculptmesh by default) where that ground is a smooth mesh with
grass, rock on the slopes and sand by the water, as in hills_mesh.py. The
tiles go under media/models/generated/<newname>/, in the same folder tree as
the map (your home folder, if you play with -u). Water, entities and map
settings are kept; the cubes of the ground are taken away.

The map you shaped stays as it was: change it and run this again. Anything
built of cubes on the ground would be taken as ground too, so build after
converting (with lamiaemap's house(), or in the editor on the new map).
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import lamiaemap as lm

if len(sys.argv) < 2:
    sys.exit(__doc__)
SOURCE = os.path.abspath(sys.argv[1])
mapdir, filename = os.path.split(SOURCE)
NAME = sys.argv[2] if len(sys.argv) > 2 else os.path.splitext(filename)[0] + "mesh"
# the folder holding media/ and games/: maps live in <root>/games/<game>/maps
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(mapdir)))
SMOOTH = 16  # units over which the cubes' facets are rounded off

m = lm.Map.load(SOURCE)
size = m.worldsize
ground = lm.HeightGrid.from_map(m, area=(0, 0, size, size), step=8, smooth=SMOOTH)
water = m.water_level()
print("ground from %.0f to %.0f, water %s" % (ground.lowest(), ground.highest(), water))

terrain = lm.TerrainMesh(ground, area=(0, 0, size, size), tile=256, grid=8)
if water is not None:
    terrain.material("textures/pk02/pk02_sand01_C.png", lambda x, y, z, slope: z < water + 6,
                     normalmap="textures/pk02/pk02_sand01_N.png")
terrain.material("textures/blindabuser/ba_rock_new.png", lambda x, y, z, slope: slope > 34,
                 normalmap="textures/blindabuser/ba_rock_new_nm.png")
terrain.material("textures/blindabuser/ba_grass_new.png",
                 normalmap="textures/blindabuser/ba_grass_new_nm.png")
models = terrain.write(ROOT, "generated/" + NAME)

# take the cubes of the ground away, from a little below its lowest point;
# what stays below is hidden under the mesh. Cubes keep their material, so
# the water stays.
low = max(0, int(ground.lowest() - SMOOTH) // 64 * 64)
while True:
    try:
        m.carve((0, 0, low), (size, size, size))
        break
    except lm.MapError:
        if low == 0:
            raise
        low -= 64  # a deformed cube crossed that height: start lower
m.optimize()

# the art: the shaped map's, or the platformer's, with the tiles after its own models
artfile = os.path.join(mapdir, os.path.splitext(filename)[0] + "-art.cfg")
if not os.path.exists(artfile):
    artfile = os.path.join(HERE, "..", "..", "games", "platformer", "maps", "side-art.cfg")
with open(artfile) as f:
    lines = f.read().split("\n")
first = sum(1 for l in lines if l.strip().startswith("mmodel"))
at = max([i for i, l in enumerate(lines) if l.strip().startswith(("mmodel", "mapmodelreset"))] or [-1]) + 1
if at == 0:
    lines.insert(0, "mapmodelreset")
    at, first = 1, 0
lines[at:at] = lm.mapmodel_cfg(models, first).rstrip("\n").split("\n")
m.add_models(models, first=first)

m.save(os.path.join(mapdir, NAME + ".ogz"))
with open(os.path.join(mapdir, NAME + "-art.cfg"), "w") as f:
    f.write("\n".join(lines))
print("wrote %s with %d tiles: /map %s" % (os.path.join(mapdir, NAME + ".ogz"), len(models), NAME))

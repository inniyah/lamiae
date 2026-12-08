#!/usr/bin/env python3
"""The hills of hills.py as a smooth mesh instead of cubes.

    python3 tools/examples/hills_mesh.py ROOT [mapname]

writes, under ROOT (the repository, or your home folder for the engine):
  media/models/generated/<mapname>/tile_X_Y/   one OBJ model per tile
  games/platformer/maps/<mapname>.ogz          the map: stone floor, lake,
                                               the tiles placed as map models
  games/platformer/maps/<mapname>-art.cfg      textures and the tile models

then, in the platformer game: /map <mapname> (hillsmesh by default).

Sand by the water, rock on the steepest slopes, grass everywhere else. The
map's cubes only hold a floor and the lake's water.
"""

import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import lamiaemap as lm

ROOT = sys.argv[1] if len(sys.argv) > 1 else "."
NAME = sys.argv[2] if len(sys.argv) > 2 else "hillsmesh"
BASE, WATER = 96, 144
STONE = 4  # slot of side-art.cfg, for the floor under the lake


def height(x, y):
    return (160 + 40 * math.sin(x / 95.0) * math.cos(y / 120.0)
            + 18 * math.sin((x + 2 * y) / 60.0))


terrain = lm.TerrainMesh(height, area=(0, 0, 1024, 1024), tile=256, grid=8)
terrain.material("textures/pk02/pk02_sand01_C.png", lambda x, y, z, slope: z < WATER + 6,
                 normalmap="textures/pk02/pk02_sand01_N.png")
terrain.material("textures/blindabuser/ba_rock_new.png", lambda x, y, z, slope: slope > 34,
                 normalmap="textures/blindabuser/ba_rock_new_nm.png")
terrain.material("textures/blindabuser/ba_grass_new.png",
                 normalmap="textures/blindabuser/ba_grass_new_nm.png")
models = terrain.write(ROOT, "generated/" + NAME)

m = lm.Map.new(1024)
m.fill((0, 0, 0), (1024, 1024, BASE), tex=STONE)
m.set_material((0, 0, BASE), (1024, 1024, WATER), lm.MAT_WATER)
m.add_models(models)
m.add_entity("playerstart", (512, 512, height(512, 512) + 4), [0])
m.vars.update({"atmo": 1, "skylight": 0x505868, "sunlight": 0xE0D0A0,
               "sunlightpitch": 40.0, "sunlightyaw": 300.0})

mapdir = os.path.join(ROOT, "games", "platformer", "maps")
os.makedirs(mapdir, exist_ok=True)
m.save(os.path.join(mapdir, NAME + ".ogz"))

with open(os.path.join(HERE, "..", "..", "games", "platformer", "maps", "side-art.cfg")) as f:
    art = f.read().replace("mapmodelreset\n", "mapmodelreset\n" + lm.mapmodel_cfg(models), 1)
with open(os.path.join(mapdir, NAME + "-art.cfg"), "w") as f:
    f.write(art)
print("wrote %d tiles and %s" % (len(models), os.path.join(mapdir, NAME + ".ogz")))

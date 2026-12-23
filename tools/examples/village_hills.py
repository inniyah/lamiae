#!/usr/bin/env python3
"""A village on the smooth hills of hills_mesh.py: houses of cubes on
flattened ground, joined by dirt paths, and a villager for each house who
walks to the middle of the village and back home.

    python3 tools/examples/village_hills.py ROOT [mapname]

writes, under ROOT (the repository, or your home folder for the engine):
  media/models/generated/<mapname>/tile_X_Y/   the terrain, one OBJ model per tile
  games/platformer/maps/<mapname>.ogz          the map: lake, houses, terrain tiles
  games/platformer/maps/<mapname>-art.cfg      textures and the tile models
  games/platformer/maps/<mapname>.wpt          the paths, for the villagers to walk

then, in the platformer game: /map <mapname> (villagehills by default), and
/profile_chase to walk around with the camera behind.

The houses are ordinary cubes, so they can be changed in the editor; the
terrain under each one is flattened a little below its floor.
"""

import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import lamiaemap as lm

ROOT = sys.argv[1] if len(sys.argv) > 1 else "."
NAME = sys.argv[2] if len(sys.argv) > 2 else "villagehills"
BASE, WATER = 96, 144
START = (512, 512)
SQUARE = (START[0] + 56, START[1] + 40)  # the village square, a little way from where the player starts
# slots: side-art.cfg has 4 stone, 3 wooden wall, 6 floor; this script adds 7 and 8
STONE, WOOD, FLOOR, ROOF, BRICK = 4, 3, 6, 7, 8
EXTRA_TEXTURES = """
setshader bumpworld
texture 0 "textures/blindabuser/ba_rooftile.png" // 7
texture n "textures/blindabuser/ba_rooftile_nm.png"

setshader bumpworld
texture 0 "textures/blindabuser/ba_brickwall.png" // 8
texture n "textures/blindabuser/ba_brickwall_nm.png"
"""


def height(x, y):
    return (160 + 40 * math.sin(x / 95.0) * math.cos(y / 120.0)
            + 18 * math.sin((x + 2 * y) / 60.0))


def steepness(x, y, r=24):
    """How much the ground rises and falls around (x, y)."""
    hs = [height(x + dx, y + dy) for dx in (-r, 0, r) for dy in (-r, 0, r)]
    return max(hs) - min(hs)


# places for houses: above the shore, not too steep, apart from each other and the start
spots = []
for gy in range(96, 1024 - 96, 24):
    for gx in range(96, 1024 - 96, 24):
        h = height(gx, gy)
        if h < WATER + 16 or math.hypot(gx - START[0], gy - START[1]) < 96:
            continue
        spots.append((steepness(gx, gy), gx, gy))
spots.sort()
houses = []
sizes = [(64, 48), (48, 64), (56, 32), (32, 56), (80, 48), (48, 48)]
for _, gx, gy in spots:
    if len(houses) == len(sizes):
        break
    if all(math.hypot(gx - hx, gy - hy) > 150 for hx, hy, _, _ in houses):
        w, d = sizes[len(houses)]
        houses.append((gx, gy, w, d))

terrain = lm.TerrainMesh(height, area=(0, 0, 1024, 1024), tile=256, grid=8)
plan = []
for i, (cx, cy, w, d) in enumerate(houses):
    x0, y0 = int(cx - w // 2) // 8 * 8, int(cy - d // 2) // 8 * 8
    z = int(round(height(cx, cy) / 8.0)) * 8
    # the door faces the start, along whichever axis points more towards it
    dx, dy = START[0] - cx, START[1] - cy
    door = ("+x" if dx > 0 else "-x") if abs(dx) > abs(dy) else ("+y" if dy > 0 else "-y")
    outside = {"+x": (x0 + w + 16, y0 + d // 2), "-x": (x0 - 16, y0 + d // 2),
               "+y": (x0 + w // 2, y0 + d + 16), "-y": (x0 + w // 2, y0 - 16)}[door]
    terrain.flatten((x0 - 16, y0 - 16), (x0 + w + 16, y0 + d + 16), z - 2, margin=32)
    plan.append((x0, y0, z, w, d, door, WOOD if i % 2 else BRICK, outside))
# paths from the start to each door, around the water (after flattening, which changes the ground);
# the same paths are the villagers' waypoints
waypoints = lm.Waypoints()


def blocked(x, y, z):
    """Water, and the houses with a little room around their walls."""
    return z < WATER + 4 or any(x0 - 12 <= x <= x0 + w + 12 and y0 - 12 <= y <= y0 + d + 12
                                for x0, y0, _, w, d, _, _, _ in plan)


# the square: flat ground, and the start of every path
terrain.flatten((SQUARE[0] - 40, SQUARE[1] - 40), (SQUARE[0] + 40, SQUARE[1] + 40),
                height(*SQUARE), margin=32)
reached, ways = [], [[START, SQUARE]]
terrain.path(ways[0], width=14)
for house in plan:
    way = terrain.route(SQUARE, house[7], avoid=blocked)
    if way:  # a house no gentle way reaches gets no path, and nobody lives there
        terrain.path(way, width=14)  # cut level into the hillsides, so nobody slides off
        ways.append(way)
        reached.append(house)
for way in ways:  # once every path is cut, at the ground's final height
    waypoints.add_path(way, terrain.height)

terrain.material("textures/pk02/pk02_sand01_C.png", lambda x, y, z, slope: z < WATER + 6,
                 normalmap="textures/pk02/pk02_sand01_N.png")
terrain.material("textures/blindabuser/ba_dirtstones.png",
                 lambda x, y, z, slope: terrain.near_path(x, y) or terrain.on_flat(x, y),
                 normalmap="textures/blindabuser/ba_dirtstones_nm.png")
terrain.material("textures/blindabuser/ba_rock_new.png", lambda x, y, z, slope: slope > 34,
                 normalmap="textures/blindabuser/ba_rock_new_nm.png")
terrain.material("textures/blindabuser/ba_grass_new.png",
                 normalmap="textures/blindabuser/ba_grass_new_nm.png")
models = terrain.write(ROOT, "generated/" + NAME)

m = lm.Map.new(1024)
m.fill((0, 0, 0), (1024, 1024, BASE), tex=STONE)
m.set_material((0, 0, BASE), (1024, 1024, WATER), lm.MAT_WATER)
for x0, y0, z, w, d, door, wall, _ in plan:
    m.house((x0, y0, z), (w, d), wall=wall, floor=FLOOR, roof=ROOF, base=STONE, door=door)
m.optimize()
m.add_models(models)
m.add_entity("playerstart", (START[0], START[1], terrain.height(*START) + 4), [0])
# places for the villagers' rounds (games/platformer/scripts/villager.cfg): 1 is
# the middle of the village, 10 and up the door of each house, where its villager lives
m.add_entity("location", (SQUARE[0], SQUARE[1], terrain.height(*SQUARE) + 1), [1, 32])
for i, (x0, y0, z, w, d, door, wall, (ox, oy)) in enumerate(reached):
    m.add_entity("location", (ox, oy, terrain.height(ox, oy) + 1), [10 + i, 16])
    m.add_entity("critter", (ox, oy, terrain.height(ox, oy) + 1), [0], name="villager")
m.vars.update({"atmo": 1, "skylight": 0x505868, "sunlight": 0xE0D0A0,
               "sunlightpitch": 40.0, "sunlightyaw": 300.0})

mapdir = os.path.join(ROOT, "games", "platformer", "maps")
os.makedirs(mapdir, exist_ok=True)
m.save(os.path.join(mapdir, NAME + ".ogz"))
waypoints.save(os.path.join(mapdir, NAME + ".wpt"))

with open(os.path.join(HERE, "..", "..", "games", "platformer", "maps", "side-art.cfg")) as f:
    art = f.read().replace("mapmodelreset\n", "mapmodelreset\n" + lm.mapmodel_cfg(models), 1)
with open(os.path.join(mapdir, NAME + "-art.cfg"), "w") as f:
    f.write(art + EXTRA_TEXTURES)
print("wrote %d houses, %d villagers, %d tiles, %d waypoints and %s" % (
    len(plan), len(reached), len(models), len(waypoints.points), os.path.join(mapdir, NAME + ".ogz")))
for x0, y0, z, w, d, door, _, _ in plan:
    print("  house at (%d, %d), floor %d, %dx%d, door %s" % (x0, y0, z, w, d, door))

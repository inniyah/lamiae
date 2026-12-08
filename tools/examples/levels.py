#!/usr/bin/env python3
"""Terrain by levels, Populous style: hills with no steps.

    python3 tools/examples/levels.py games/platformer/maps/levels.ogz [step]
    cp games/platformer/maps/side-art.cfg games/platformer/maps/levels-art.cfg

then, in the platformer game: /map levels. Heights go in whole levels of
step units (8 by default, 16 for steeper ground), and touching corners
differ by one level at most, so every slope is a clean ramp between two
levels that the engine draws exactly. Texture numbers are the slots of the
platformer's side-art.cfg (2 sand, 4 stone).
"""

import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import lamiaemap as lm

SAND, STONE = 2, 4
SIZE = 16
STEP = int(sys.argv[2]) if len(sys.argv) > 2 else 8
BASE = 96


def height(x, y):
    return (160 + 40 * math.sin(x / 95.0) * math.cos(y / 120.0)
            + 18 * math.sin((x + 2 * y) / 60.0))


levels = lm.levels_from(height, (0, 0, BASE), (1024 // SIZE, 1024 // SIZE), step=STEP, size=SIZE)
lm.limit_slopes(levels)  # where the function is too steep, peaks come down

m = lm.Map.new(1024)
m.fill((0, 0, 0), (1024, 1024, BASE), tex=STONE)
m.level_terrain((0, 0, BASE), levels, step=STEP, size=SIZE, tex=(STONE, SAND))
m.set_material((0, 0, BASE), (1024, 1024, 144), lm.MAT_WATER)  # a lake in the low ground
m.optimize()

m.add_entity("playerstart", (512, 512, BASE + levels[512 // SIZE][512 // SIZE] * STEP + 4), [0])
m.vars.update({"atmo": 1, "skylight": 0x505868, "sunlight": 0xE0D0A0,
               "sunlightpitch": 40.0, "sunlightyaw": 300.0})
m.save(sys.argv[1] if len(sys.argv) > 1 else "levels.ogz")

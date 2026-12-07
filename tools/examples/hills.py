#!/usr/bin/env python3
"""Generate rolling hills with a lake, from a height function.

    python3 tools/examples/hills.py games/platformer/maps/hills.ogz
    cp games/platformer/maps/side-art.cfg games/platformer/maps/hills-art.cfg

then, in the platformer game: /map hills. Texture numbers are the slots of
the platformer's side-art.cfg (2 sand, 4 stone).

Try it with the engine open and /mapwatch 1: change the function, run the
script again, and the hills change in front of you.
"""

import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import lamiaemap as lm

SAND, STONE = 2, 4


def height(x, y):
    return (160 + 40 * math.sin(x / 95.0) * math.cos(y / 120.0)
            + 18 * math.sin((x + 2 * y) / 60.0))


m = lm.Map.new(1024)
m.fill((0, 0, 0), (1024, 1024, 96), tex=STONE)
m.heightfield((0, 0, 96), (1024, 1024, 256), height, tex=(STONE, SAND), size=16)
m.set_material((0, 0, 96), (1024, 1024, 144), lm.MAT_WATER)  # a lake in the low ground
m.optimize()

m.add_entity("playerstart", (512, 512, height(512, 512) + 4), [0])
m.vars.update({"atmo": 1, "skylight": 0x505868, "sunlight": 0xE0D0A0,
               "sunlightpitch": 40.0, "sunlightyaw": 300.0})
m.save(sys.argv[1] if len(sys.argv) > 1 else "hills.ogz")

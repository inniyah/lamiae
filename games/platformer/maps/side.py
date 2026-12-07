#!/usr/bin/env python3
"""Build the side-scrolling demo level with tools/lamiaemap.py.

    python3 games/platformer/maps/side.py games/platformer/maps/side.ogz

The level runs along X. The playable strip is Y in [448, 576); behind it
(lower Y) stands a backdrop wall, and in front (higher Y) is open air for
the camera. The texture numbers are the slots of side-art.cfg.

The map comes out without merged faces; loading it in the engine and
running /remip and /savemap side merges them, for faster rendering.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "tools"))
import lamiaemap as lm

WS = 1024
GROUND, WOOD, WALL, TILES, METAL = 2, 3, 4, 5, 6
S0, S1 = 448, 576  # the playable strip


def strip(x0, z0, x1, z1, tex):
    """A block across the playable strip."""
    m.fill((x0, S0, z0), (x1, S1, z1), tex=tex)


m = lm.Map.new(WS)

# ground, with two trenches holding water
m.fill((0, 0, 0), (WS, WS, 128), tex=GROUND)
for x0, x1 in ((320, 384), (576, 672)):
    m.carve((x0, 0, 96), (x1, WS, 128))
    m.set_material((x0, 0, 96), (x1, WS, 112), lm.MAT_WATER)

# backdrop wall behind the strip, and walls at both ends
m.fill((0, 352, 128), (WS, S0, 448), tex=WALL)
strip(0, 128, 32, 448, WALL)
strip(WS - 32, 128, WS, 448, WALL)

# a staircase
for i, x in enumerate((160, 192, 224)):
    strip(x, 128, x + 32, 144 + 16 * i, WOOD)

# floating platforms over the first trench; the last one needs the double jump
strip(288, 160, 336, 176, TILES)
strip(368, 176, 416, 192, TILES)
strip(432, 208, 480, 224, TILES)

# a block to jump over, stepping stones over the second trench
strip(528, 128, 560, 144, METAL)
strip(592, 128, 624, 144, TILES)
strip(640, 128, 672, 144, TILES)

# a pillar, then a high ledge that needs the double jump
strip(736, 128, 768, 160, WOOD)
strip(800, 176, 928, 192, TILES)

m.optimize()

# entities; names are the definitions of the game package
m.add_entity("playerstart", (96, 512, 128), [270])
m.add_entity("critter", (128, 512, 128), [0], name="guide")
# checkpoints: yaw, tag, radius; touching one makes it the place to come back to
for tag, x in enumerate((100, 400, 704), 1):
    m.add_entity("checkpoint", (x, 512, 140), [270, tag, 16])
# coins: yaw, quantity
for x, y, z, q in ((312, 512, 176, 1), (392, 512, 192, 1), (456, 512, 224, 1),
                   (656, 512, 144, 1), (900, 512, 192, 3)):
    m.add_entity("item", (x, y, z), [0, q], name="coin")

# lighting
m.vars.update({"atmo": 1, "skylight": 0x505868, "sunlight": 0xE0D0A0,
               "sunlightpitch": 40.0, "sunlightyaw": 300.0})

m.save(sys.argv[1] if len(sys.argv) > 1 else "side.ogz")

#!/usr/bin/env python3
"""Edit an existing map: put a small stone tower and an apple next to where
the player starts in the RPG's village.

    python3 tools/examples/village_tower.py games/default/maps/village.ogz out.ogz

Finds the player start, looks down for the ground, and builds there. If the
tower would cut through terrain shaped in the editor, lamiaemap says where.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import lamiaemap as lm

src, dst = sys.argv[1], sys.argv[2]
m = lm.Map.load(src)

x, y, z = m.entities_of("playerstart")[0].pos
x, y = int(x) // 16 * 16 + 32, int(y) // 16 * 16 + 32  # a little in front, on the 16 grid
ground = int(z)
while ground > 0 and not m.cube_at(x, y, ground - 1)[4].is_solid:
    ground -= 1

stone = m.cube_at(x, y, ground - 1)[4].tex[5]  # whatever the ground is made of
m.fill((x, y, ground), (x + 32, y + 32, ground + 96), tex=stone)
m.add_entity("item", (x + 16, y + 16, ground + 96), [0, 1], name="apple")

print("tower at (%d, %d, %d), %d entities, saving %s" % (x, y, ground, len(m.entities), dst))
m.save(dst)

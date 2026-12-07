#!/usr/bin/env python3
"""Checks for lamiaemap.

    python3 tools/test_lamiaemap.py [maps...]

Every map given (by default the ones in games/) must come back byte for byte
the same after loading and saving. Then a few edits are checked on a new
world.
"""

import glob
import gzip
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lamiaemap as lm


def roundtrip(path):
    with open(path, "rb") as f:
        original = gzip.decompress(f.read())
    m = lm.Map.from_bytes(original)
    again = m.to_bytes()
    if again != original:
        n = next((i for i, (a, b) in enumerate(zip(original, again)) if a != b), min(len(original), len(again)))
        raise AssertionError("%s: differs from byte %d (sizes %d and %d)" % (path, n, len(original), len(again)))
    leaves = sum(1 for _ in m.leaves())
    return "%s %s v%d, %d units, %d entities, %d leaves" % (path, m.magic.decode(), m.version, m.worldsize, len(m.entities), leaves)


def edits():
    m = lm.Map.new(1024)
    m.fill((0, 0, 0), (1024, 1024, 128), tex=(2, 3))
    m.carve((320, 0, 96), (384, 1024, 128))
    m.set_material((320, 0, 96), (384, 1024, 112), lm.MAT_WATER)
    m.set_texture((0, 0, 112), (1024, 1024, 128), 5, faces=["+z"])

    x, y, z, size, c = m.cube_at(10, 10, 10)
    assert c.is_solid and c.tex == [2, 2, 2, 2, 2, 3], c
    assert m.cube_at(350, 500, 100)[4].material == lm.MAT_WATER
    assert m.cube_at(350, 500, 100)[4].is_empty
    assert m.cube_at(350, 500, 120)[4].material == lm.MAT_AIR
    assert m.cube_at(10, 10, 120)[4].tex[5] == 5
    assert m.cube_at(10, 10, 200)[4].is_empty

    m.add_entity("playerstart", (96, 512, 128), [270])
    m.add_entity("item", (300, 512, 128), [0, 3], name="coin")
    m.vars["sunlight"] = 0xE0D0A0
    m.vars["sunlightpitch"] = 40.0

    before = sum(1 for _ in m.leaves())
    m.carve((0, 0, 0), (1024, 1024, 1024))
    m.optimize()
    assert sum(1 for _ in m.leaves()) == 8, "optimize should leave the 8 top cubes"
    assert before > 8

    m.fill((0, 0, 0), (1024, 1024, 128), tex=2)
    back = lm.Map.from_bytes(m.to_bytes())
    assert back.entities_of("item")[0].name == "coin"
    assert back.entities_of("item")[0].attrs == [0, 3]
    assert back.vars == {"sunlight": 0xE0D0A0, "sunlightpitch": 40.0}
    assert back.cube_at(5, 5, 5)[4].is_solid
    return "edits: ok"


def main(paths):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if not paths:
        paths = sorted(glob.glob(os.path.join(root, "games", "*", "maps", "*.ogz")))
    failed = 0
    for p in paths:
        try:
            print("ok  " + roundtrip(p))
        except (lm.MapError, AssertionError) as e:
            failed += 1
            print("BAD %s: %s" % (p, e))
    print(edits())
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

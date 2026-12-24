#!/usr/bin/env python3
"""Checks for lamiaemap.

    python3 tools/test_lamiaemap.py [maps...]

Every map given (by default the ones in games/) must come back byte for byte
the same after loading and saving. Then a few edits are checked on a new
world.
"""

import glob
import gzip
import math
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
    assert m.cube_at(350, 500, 100)[4].material == lm.MAT_WATER, "carving keeps the water"
    m.carve((0, 0, 0), (1024, 1024, 1024), material=lm.MAT_AIR)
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


def slopes():
    m = lm.Map.new(1024)
    m.fill((0, 0, 0), (1024, 1024, 128), tex=2)
    # 48 up over 96 along +x: the first cube's corners at 0 and 4 eighths
    m.ramp((160, 448, 128), (256, 576, 176), "+x", tex=3)
    c = m.cube_at(170, 500, 130)[4]
    assert c.is_deformed and c.edges == bytes([0x80] * 8 + [0x00, 0x40, 0x00, 0x40]), c.edges
    assert m.cube_at(250, 500, 130)[4].is_solid      # under the top end
    assert m.cube_at(170, 500, 170)[4].is_empty      # above the bottom end
    assert m.cube_at(250, 500, 172)[4].is_deformed   # the surface near the top

    # a flat height on the grid gives whole cubes, nothing deformed
    m.heightfield((512, 0, 128), (1024, 512, 256), lambda x, y: 192, tex=4)
    assert m.cube_at(600, 100, 180)[4].is_solid and m.cube_at(600, 100, 200)[4].is_empty

    m.shape((0, 0, 128), 16, [8, 8, 0, 0], tex=5)
    assert m.cube_at(4, 4, 130)[4].edges[8:] == bytes([0x80, 0x80, 0x00, 0x00])

    try:
        m.carve((168, 448, 128), (176, 576, 136))     # half of a deformed cube
        raise AssertionError("cutting a deformed cube should fail")
    except lm.MapError:
        pass

    back = lm.Map.from_bytes(m.to_bytes())
    assert back.cube_at(170, 500, 130)[4].edges == c.edges
    return "slopes: ok"


def levels():
    lv = [[0, 0, 0], [0, 1, 3], [0, 0, 0]]
    try:
        lm.Map.new(1024).level_terrain((0, 0, 64), lv)
        raise AssertionError("a jump of two levels should be refused")
    except lm.MapError:
        pass
    lm.limit_slopes(lv)
    assert lv == [[0, 0, 0], [0, 1, 1], [0, 0, 0]], lv

    m = lm.Map.new(1024)
    # a mound: level 1 around, level 2 in the middle, on cubes of 16 and levels of 8
    lv = [[1, 1, 1], [1, 2, 1], [1, 1, 1]]
    m.level_terrain((0, 0, 64), lv, step=8, size=16, tex=3)
    c = m.cube_at(1, 1, 65)[4]
    # corners (0,0)=1 (1,0)=1 (0,1)=1 (1,1)=2 levels of 8: 4, 4, 4, 8 eighths
    assert c.is_deformed and c.edges[8:] == bytes([0x40, 0x40, 0x40, 0x80]), c.edges
    assert m.cube_at(1, 1, 90)[4].is_empty
    try:
        m.level_terrain((0, 0, 64), lv, step=6, size=16)
        raise AssertionError("a step that is not eighths of the cube should be refused")
    except lm.MapError:
        pass
    return "levels: ok"


def mesh():
    import tempfile
    import zlib
    t = lm.TerrainMesh(lambda x, y: 100 + x / 8.0, area=(0, 0, 64, 32), tile=32, grid=8,
                       blend=0, weights=5)
    t.material("textures/a.png", lambda x, y, z, slope: z < 102, spec=20)
    t.material("textures/b.png", normalmap="textures/b_nm.png")
    with tempfile.TemporaryDirectory() as root:
        models = t.write(root, "gen/m")
        assert models == [("gen/m/tile_0_0", 0, 0), ("gen/m/tile_32_0", 32, 0)], models
        d = os.path.join(root, "media", "models", "gen", "m", "tile_0_0")
        cfg = open(os.path.join(d, "obj.cfg")).read()
        # textures relative to the model's folder: media/models/gen/m/tile_0_0 -> media;
        # a material without a normal map gets a flat one, as the engine needs all or none
        for line in ['objlayer terrain 0 "../../../../textures/a.png" "../flat_n.png" 20',
                     'objlayer terrain 1 "../../../../textures/b.png" "../../../../textures/b_nm.png" 0',
                     "objlayermap terrain weights.png ", "objtricollide collide"]:
            assert line in cfg, (line, cfg)
        assert os.path.exists(os.path.join(root, "media", "models", "gen", "m", "flat_n.png"))
        obj = open(os.path.join(d, "tris.obj")).read().split("\n")
        groups = [l for l in obj if l.startswith("g ")]
        assert groups == ["g terrain", "g collide"], groups
        faces = [l for l in obj if l.startswith("f ")]
        # 4x4 cells of two triangles, once drawn and once to collide with
        assert len(faces) == 2 * 4 * 4 * 2, len(faces)
        # weights: 5x5 pixels, a pixel every 8 units; z < 102 for x < 16 takes a (red)
        png = open(os.path.join(d, "weights.png"), "rb").read()
        assert png[:8] == b"\x89PNG\r\n\x1a\n" and png[16:24] == bytes([0, 0, 0, 5, 0, 0, 0, 5])
        raw = zlib.decompress(png[png.index(b"IDAT") + 4:])
        row = raw[1:1 + 5 * 4]
        assert [row[i * 4] for i in range(5)] == [255, 255, 0, 0, 0], list(row)
        assert [row[i * 4 + 1] for i in range(5)] == [0, 0, 255, 255, 255], list(row)
        # texcoords of x = 8 (vt 8/64, read as 1 - v) land on the middle of pixel 1
        k, _, ou, ov = [float(v) for v in cfg.split("objlayermap terrain weights.png ")[1].split()[:4]]
        assert abs((8 / 64.0) * k + ou - 1.5 / 5) < 1e-6
        assert abs((1 + 16 / 64.0) * k + ov - 2.5 / 5) < 1e-6
    t2 = lm.TerrainMesh(lambda x, y: 0, area=(0, 0, 64, 64), tile=32, blend=16, weights=9)
    t2.material("a", lambda x, y, z, slope: x < 32)
    t2.material("b")
    _, cols, rows, w = t2.weightmap()
    assert (cols, rows) == (17, 17)
    mid = w[0][8]
    assert abs(mid[0] - 1) < 1e-9 and abs(mid[-1]) < 1e-9 and 0.2 < mid[8] < 0.8, mid
    assert all(abs(w[0][r][c] + w[1][r][c] - 1) < 1e-9 for r in range(rows) for c in range(cols))
    try:
        for i in range(5):
            t2.material("x%d" % i)
        raise AssertionError("more than four materials should be refused")
    except lm.MapError:
        pass
    m = lm.Map.new(1024)
    ents = m.add_models(models, first=3)
    assert [e.attrs[0] for e in ents] == [3, 4] and ents[1].pos[0] == 32
    assert lm.mapmodel_cfg(models, 3) == 'mmodel "gen/m/tile_0_0" // 3\nmmodel "gen/m/tile_32_0" // 4\n'
    return "mesh: ok"


def village():
    t = lm.TerrainMesh(lambda x, y: 100 + x / 4.0, area=(0, 0, 256, 256), tile=128)
    t.flatten((64, 64), (128, 128), 120, margin=16)
    assert t.height(96, 96) == 120 and t.height(64, 128) == 120
    assert t.height(200, 96) == 150 and abs(t.height(152, 96) - 138) < 1e-9  # beyond the margin
    assert t.on_flat(100, 100) and not t.on_flat(140, 100) and t.on_flat(140, 100, extra=16)
    # around a wall: avoid x in 96..160 unless y > 200
    way = t.route((32, 32), (224, 32), avoid=lambda x, y, z: 96 <= x <= 160 and y <= 200)
    assert way[0] == (32, 32) and way[-1] == (224, 32)
    assert max(y for _, y in way) > 200, way
    t.path(way, width=10)
    assert t.near_path(32, 34) and not t.near_path(128, 32)
    assert t.route((32, 32), (224, 32), avoid=lambda x, y, z: 96 <= x <= 160) is None

    m = lm.Map.new(1024)
    m.house((64, 64, 128), (64, 48), wall=3, floor=6, roof=7, base=4, door="-y")
    assert m.cube_at(66, 80, 140)[4].tex[0] == 3                     # a wall
    assert m.cube_at(90, 90, 140)[4].is_empty                        # inside
    assert m.cube_at(96, 66, 130)[4].is_empty                        # the door, mid -y wall
    assert m.cube_at(66, 66, 156)[4].tex[0] == 3                     # above the door: wall
    assert not m.cube_at(70, 66, 130)[4].is_empty                    # beside it
    assert m.cube_at(96, 110, 140)[4].is_empty                       # window in +y wall
    assert m.cube_at(90, 90, 124)[4].tex[5] == 6                     # floor
    assert m.cube_at(96, 86, 190)[4].tex[5] == 7                     # roof near the ridge
    assert m.cube_at(96, 88, 200)[4].is_empty                        # above the ridge
    assert len(m.entities_of("light")) == 1 and m.entities_of("light")[0].attrs[5] == 0
    m.house((256, 64, 128), (48, 48), lightgroup=3)
    assert m.entities_of("light")[1].attrs[5] == 3                  # light_3 decides
    for bad in [dict(lo=(60, 64, 128), size=(64, 48)), dict(lo=(64, 64, 128), size=(56, 40)),
                dict(lo=(64, 64, 128), size=(64, 48), door="up")]:
        try:
            m.house(**bad)
            raise AssertionError("should be refused: %r" % bad)
        except lm.MapError:
            pass
    return "village: ok"


def sculpt():
    m = lm.Map.new(1024)
    m.fill((0, 0, 0), (1024, 1024, 64))
    m.fill((0, 0, 64), (32, 32, 96))
    m.shape((32, 0, 64), 16, [8, 0, 8, 0])            # a slope from 80 down to 64
    m.set_material((64, 0, 64), (128, 64, 80), lm.MAT_WATER)
    assert m.ground(10, 10) == 96 and m.ground(500, 500) == 64
    assert abs(m.ground(40, 8) - 72) < 1e-9             # half way down the slope
    m.fill((0, 0, 200), (32, 32, 208))                 # a floating platform
    assert m.ground(10, 10) == 208 and m.ground(10, 10, top=150) == 96  # top: start below it
    m.carve((0, 0, 200), (32, 32, 208))
    assert m.water_level() == 80 and m.water_level((200, 200, 0), (300, 300, 1024)) is None
    g = lm.HeightGrid([[0, 0, 0, 0], [0, 8, 8, 0], [0, 8, 8, 0], [0, 0, 0, 0]], (0, 0), 8)
    assert g(8, 8) == 8 and g(0, 0) == 0                # through the samples
    assert 0 < g(4, 4) < 8 and abs(g(12, 12) - g(12, 12.0)) < 1e-12
    gm = lm.HeightGrid.from_map(m, area=(0, 0, 64, 64), step=8, smooth=0)
    assert gm.rows[0][0] == 96 and gm.rows[0][7] == 64 and gm.highest() == 96
    soft = lm.HeightGrid.from_map(m, area=(0, 0, 64, 64), smooth=16).rows[0]
    assert soft[0] == 96 and soft[3] < 96 and soft[6] > 64, soft    # the edge rounded off
    return "sculpt: ok"


def walking():
    import gzip
    import struct
    # a path along a hillside: level across it, back to the slope beyond
    t = lm.TerrainMesh(lambda x, y: y * 0.7, area=(0, 0, 256, 256))
    t.path([(0, 128), (256, 128)], width=12, grade=16)
    assert t.height(100, 122) == t.height(100, 134) == t.height(100, 128)
    assert abs(t.height(100, 200) - 140) < 1e-9
    # routes climb no more steeply than maxslope: up a 45 degree slope they zigzag or fail
    steep = lm.TerrainMesh(lambda x, y: float(x), area=(0, 0, 256, 256))
    assert steep.route((16, 128), (240, 128), maxslope=26) is None
    assert steep.route((16, 128), (240, 128), maxslope=None) is not None
    # waypoints: points shared where paths meet, links both ways, the engine's file
    wp = lm.Waypoints()
    a = wp.add_path([(0, 0), (64, 0)], lambda x, y: 10.0)
    b = wp.add_path([(64, 0), (64, 48)], lambda x, y: 10.0)
    assert len(a) == 5 and a[-1] == b[0] and len(wp.points) == 5 + 3
    assert a[1] in wp.links[a[0]] and a[0] in wp.links[a[1]]
    assert wp.points[a[2]] == (32.0, 0.0, 11.0)
    data = gzip.decompress(wp.to_bytes())
    assert data[:4] == b"OWPT" and struct.unpack_from("<H", data, 4)[0] == 8
    x, y, z, n = struct.unpack_from("<fffB", data, 6)
    assert (x, y, z, n) == (0.0, 0.0, 11.0, 1) and struct.unpack_from("<H", data, 19)[0] == 2  # counts from 1
    return "walking: ok"


def props():
    import itertools
    flat = lambda x, y: 50.0
    p = lm.Props(seed=3)
    n = p.scatter(flat, ["tree"], spacing=32, area=(0, 0, 256, 256), room=40)
    assert n == len(p.placed) > 0
    for a, b in itertools.combinations(p.placed, 2):
        assert math.hypot(a[1] - b[1], a[2] - b[2]) >= 40       # room kept
    k = p.scatter(flat, ["grass", "tree"], spacing=8, area=(0, 0, 256, 256), room=4,
                  where=lambda x, y, z, slope: x < 128)
    assert p.models == ["tree", "grass"] and all(x < 128 for _, x, _, _, _, _ in p.placed[n:])
    for g in p.placed[n:]:                                       # nothing on top of the trees
        assert all(math.hypot(g[1] - t[1], g[2] - t[2]) >= 40 for t in p.placed[:n])
    q = lm.Props(seed=3)
    q.scatter(flat, ["tree"], spacing=32, area=(0, 0, 256, 256), room=40)
    assert q.placed == p.placed[:n]                              # the same seed, the same places
    assert all(z == 49.0 and 80 <= sc <= 120 for _, _, _, z, _, sc in p.placed)  # sunk 1
    m = lm.Map.new(1024)
    ents = m.add_props(p, first=5)
    assert ents[0].attrs[0] == 5 and ents[-1].attrs[0] in (5, 6) and ents[0].attrs[4] == p.placed[0][5]
    assert p.mapmodel_cfg(5) == 'mmodel "tree" // 5\nmmodel "grass" // 6\n'
    return "props: ok"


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
    print(slopes())
    print(levels())
    print(mesh())
    print(village())
    print(sculpt())
    print(walking())
    print(props())
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

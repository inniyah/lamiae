#!/usr/bin/env python3
"""Generate a small side-scrolling test level as a Tesseract (TMAP) map.

    python3 side.py side.ogz

Lamiae loads TMAP maps directly; to store it in Lamiae's own format, start
the game with "newgame platformer" and run "savemap side" in the console.

The level runs along X. The playable strip is Y in [448, 576); behind it
(lower Y) stands a backdrop wall, and in front (higher Y) is open air for
the camera. Geometry is a list of axis-aligned boxes on a 16-unit grid.
"""
import gzip, struct, sys

WS = 1024
SKY, DEFAULT, GROUND, WOOD, WALL, TILES, METAL = 0, 1, 2, 3, 4, 5, 6

# (x0, y0, z0, x1, y1, z1, side texture, top texture)
S0, S1 = 448, 576
boxes = [
    # ground under everything, with two gaps cut out below
    (0, 0, 0, WS, WS, 96, GROUND, GROUND),
    # raised ground of the strip, with pits
    (0, 0, 96, 320, WS, 128, GROUND, GROUND),
    (384, 0, 96, 576, WS, 128, GROUND, GROUND),
    (672, 0, 96, WS, WS, 128, GROUND, GROUND),
    # backdrop wall behind the strip
    (0, 352, 128, WS, S0, 448, WALL, WALL),
    # end walls
    (0, S0, 128, 32, S1, 448, WALL, WALL),
    (WS - 32, S0, 128, WS, S1, 448, WALL, WALL),
    # a staircase
    (160, S0, 128, 192, S1, 144, WOOD, WOOD),
    (192, S0, 128, 224, S1, 160, WOOD, WOOD),
    (224, S0, 128, 256, S1, 176, WOOD, WOOD),
    # floating platforms over the first pit; the last one needs the double jump
    (288, S0, 160, 336, S1, 176, TILES, TILES),
    (368, S0, 176, 416, S1, 192, TILES, TILES),
    (432, S0, 208, 480, S1, 224, TILES, TILES),
    # a block to jump over
    (528, S0, 128, 560, S1, 144, METAL, METAL),
    # stepping stones over the second pit
    (592, S0, 128, 624, S1, 144, TILES, TILES),
    (640, S0, 128, 672, S1, 144, TILES, TILES),
    # a pillar, then a high ledge that needs the double jump
    (736, S0, 128, 768, S1, 160, WOOD, WOOD),
    (800, S0, 176, 928, S1, 192, TILES, TILES),
]
# water in the pits, up to just under the raised ground
water = [(320, 0, 96, 384, WS, 112), (576, 0, 96, 672, WS, 112)]

def inside(b, x0, y0, z0, s):
    return b[0] <= x0 and b[1] <= y0 and b[2] <= z0 and x0 + s <= b[3] and y0 + s <= b[4] and z0 + s <= b[5]

def overlaps(b, x0, y0, z0, s):
    return b[0] < x0 + s and x0 < b[3] and b[1] < y0 + s and y0 < b[4] and b[2] < z0 + s and z0 < b[5]

def leaf(f, kind, side, top, mat=0):
    f.write(bytes([kind | (0x40 if mat else 0)]))
    tex = [side, side, side, side, side, top]
    f.write(struct.pack('<6H', *tex))
    if mat: f.write(struct.pack('<H', mat))

MAT_WATER = 1 << 2  # MAT_WATER in shared/iengine.h

def cube(f, x, y, z, s):
    full = [b for b in boxes if inside(b, x, y, z, s)]
    part = [b for b in boxes if overlaps(b, x, y, z, s)]
    wfull = [w for w in water if inside(w, x, y, z, s)]
    wpart = [w for w in water if overlaps(w, x, y, z, s)]
    if full:
        leaf(f, 2, full[0][6], full[0][7])
    elif not part and (wfull or not wpart):
        leaf(f, 1, DEFAULT, DEFAULT, MAT_WATER if wfull else 0)
    elif s <= 16:
        # mixed at the smallest size we use: shouldn't happen on a 16 grid
        leaf(f, 2, part[0][6], part[0][7])
    else:
        f.write(bytes([0]))
        children(f, x, y, z, s // 2)

def children(f, x, y, z, s):
    for i in range(8):
        cube(f, x + (i & 1) * s, y + ((i >> 1) & 1) * s, z + ((i >> 2) & 1) * s, s)

PLAYERSTART, CHECKPOINT, CRITTER, ITEM = 3, 11, 18, 19   # entity types (src/rpggame/rpggame.h)
MAPGAMEVERSION = 2                       # entity names are stored after each entity

# lighting, stored in the map as world variables: (name, int or float)
VARS = [
    ('atmo', 1),
    ('skylight', 0x505868),
    ('sunlight', 0xE0D0A0),
    ('sunlightpitch', 40.0),
    ('sunlightyaw', 300.0),
]

def main(out):
    ents = [
        # x, y, z, attrs, type, name of the definition in the game package
        (96.0, 512.0, 128.0, (270, 0), PLAYERSTART, ''),
        (128.0, 512.0, 128.0, (0, 0), CRITTER, 'guide'),
        # checkpoints: yaw, tag, radius; touching one makes it the place to come back to
        (100.0, 512.0, 140.0, (270, 1, 16), CHECKPOINT, ''),
        (400.0, 512.0, 140.0, (270, 2, 16), CHECKPOINT, ''),
        (704.0, 512.0, 140.0, (270, 3, 16), CHECKPOINT, ''),
        (312.0, 512.0, 176.0, (0, 1), ITEM, 'coin'),
        (392.0, 512.0, 192.0, (0, 1), ITEM, 'coin'),
        (456.0, 512.0, 224.0, (0, 1), ITEM, 'coin'),
        (656.0, 512.0, 144.0, (0, 1), ITEM, 'coin'),
        (900.0, 512.0, 192.0, (0, 3), ITEM, 'coin'),
    ]
    with gzip.open(out, 'wb') as f:
        f.write(b'TMAP')
        f.write(struct.pack('<8i', 1, 4 * 9, WS, len(ents), 0, 0, len(VARS), 0))
        for name, value in VARS:
            kind = 1 if isinstance(value, float) else 0   # ID_FVAR or ID_VAR
            f.write(bytes([kind]) + struct.pack('<H', len(name)) + name.encode())
            f.write(struct.pack('<f' if kind else '<i', value))
        gametype = b'rpg'
        f.write(bytes([len(gametype)]) + gametype + b'\0')
        f.write(struct.pack('<HH', 64, 1))     # bytes of name per entity, game extras size
        f.write(bytes([MAPGAMEVERSION]))       # game extras: the version, as a one byte putint
        f.write(struct.pack('<H', 0))          # texture MRU
        for x, y, z, attrs, t, name in ents:
            attrs = list(attrs) + [0] * (5 - len(attrs))
            f.write(struct.pack('<3f', x, y, z))
            f.write(struct.pack('<5h', *attrs))
            f.write(bytes([t, 0]))
            f.write(name.encode().ljust(64, b'\0'))
        children(f, 0, 0, 0, WS // 2)

if __name__ == '__main__':
    main(sys.argv[1])

"""Read, edit and write Lamiae maps (.ogz) from Python.

    import lamiaemap as lm

    m = lm.Map.load("games/default/maps/village.ogz")
    print(m.worldsize, len(m.entities), m.vars.get("sunlight"))

    m.fill((0, 448, 128), (1024, 576, 144), tex=3)        # a solid box
    m.carve((320, 0, 96), (384, 1024, 128))                # an empty one
    m.set_material((320, 0, 96), (384, 1024, 112), lm.MAT_WATER)
    m.add_entity("item", (312, 512, 176), [0, 1], name="coin")
    m.save("games/default/maps/village2.ogz")

Two layers:

* A faithful one. Loading and saving a map gives back the same bytes:
  header, world variables, entities, texture slot settings, the octree with
  its precomputed surfaces, and the precalculated visibility (PVS) and
  texture blending kept as they were. Lamiae maps (MLAM version 4) and
  Tesseract maps (TMAP version 1) are supported, each saved in its own
  format; to turn a Tesseract map into a Lamiae one, load it in the engine
  and run /savemap.

* An editing one: fill, carve, set_material and set_texture work on boxes,
  splitting cubes as needed; ramp, heightfield and shape slope the tops of
  cubes as the editor does when pushing corners; level_terrain builds
  terrain by levels, Populous style, which has no steps at all; entities and world variables are plain Python
  objects. Editing geometry drops the precomputed surfaces and the PVS when
  saving, since they would no longer match; the engine rebuilds what it
  needs on load. Running /remip and /savemap in the engine afterwards merges
  faces again for faster rendering, and /pvs recomputes visibility.

  Cubes deformed in the editor (slopes, corners) are kept as they are, but
  an edit can't cut through one: edit it as a whole or leave it alone.

Texts (variable names and values, entity names) are read and written one
byte per character (latin-1), like the engine's own encoding, so that any
map comes back unchanged.

Coordinates are world units, as in the engine: the world is a cube of
worldsize units per side (a power of two between 1024 and 65536), and the
octree splits it in halves down to cubes of size 1. Boxes go from lo
(included) to hi (excluded); edits are cheapest when they line up with the
grid of the size you work at, as in the editor.
"""

import gzip
import math
import os
import struct
import zlib

__all__ = [
    "Map", "HeightGrid", "Waypoints", "Props", "Cube", "Entity", "MapError", "TerrainMesh", "levels_from", "limit_slopes",
    "mapmodel_cfg",
    "MAT_AIR", "MAT_WATER", "MAT_LAVA", "MAT_GLASS", "MAT_NOCLIP", "MAT_CLIP",
    "MAT_GAMECLIP", "MAT_DEATH", "MAT_NOGI", "MAT_ALPHA",
    "ENTITY_TYPES", "DEFAULT_SKY", "DEFAULT_GEOM",
]

# materials (src/shared/iengine.h); volume, clip and flag materials combine with |
MAT_AIR = 0
MAT_WATER = 1 << 2
MAT_LAVA = 2 << 2
MAT_GLASS = 3 << 2
MAT_NOCLIP = 1 << 5
MAT_CLIP = 2 << 5
MAT_GAMECLIP = 3 << 5
MAT_DEATH = 1 << 8
MAT_NOGI = 2 << 8
MAT_ALPHA = 4 << 8

# texture slots every map has (src/engine/world.h)
DEFAULT_SKY = 0
DEFAULT_GEOM = 1

# entity types of the engine and of the RPG module (src/rpggame/rpggame.h)
ENTITY_TYPES = {
    "empty": 0, "light": 1, "mapmodel": 2, "playerstart": 3, "envmap": 4,
    "particles": 5, "sound": 6, "spotlight": 7, "decal": 8,
    "teledest": 9, "jumppad": 10, "checkpoint": 11, "spawn": 12,
    "location": 13, "reserved": 14, "blip": 15, "camera": 16,
    "platformroute": 17, "critter": 18, "item": 19, "obstacle": 20,
    "container": 21, "platform": 22, "trigger": 23, "areatrigger": 24,
}
ENTITY_NAMES = {v: k for k, v in ENTITY_TYPES.items()}

# faces of a cube, in the engine's order
FACE_NAMES = ("-x", "+x", "-y", "+y", "-z", "+z")

LAMIAE_VERSION = 4
TESSERACT_VERSION = 1

_EMPTY, _SOLID, _NORMAL = 1, 2, 3
_CHILDREN = 0
_ID_VAR, _ID_FVAR, _ID_SVAR = 0, 1, 2
_VSLOT_SHPARAM, _VSLOT_SCALE, _VSLOT_ROTATION, _VSLOT_OFFSET, _VSLOT_SCROLL, \
    _VSLOT_LAYER, _VSLOT_ALPHA, _VSLOT_COLOR, _VSLOT_RESERVED, _VSLOT_REFRACT, \
    _VSLOT_DETAIL = range(11)
_RPG_NAME_SIZE = 64


class MapError(Exception):
    """The file is not a map this module can read, or an edit can't be made."""


class _Reader:
    def __init__(self, data):
        self.data = data
        self.pos = 0

    def take(self, n):
        if n < 0 or self.pos + n > len(self.data):
            raise MapError("the map ends too early (wanted %d bytes at offset %d)" % (n, self.pos))
        b = self.data[self.pos:self.pos + n]
        self.pos += n
        return b

    def unpack(self, fmt):
        size = struct.calcsize(fmt)
        vals = struct.unpack_from(fmt, self.take(size))
        return vals if len(vals) > 1 else vals[0]

    def byte(self):
        return self.take(1)[0]

    def array(self, code, n):
        """n values of one struct code, always as a list"""
        return list(struct.unpack_from("<%d%s" % (n, code), self.take(n * struct.calcsize(code)))) if n else []


class Cube:
    """One node of the octree.

    A node either has 8 children (children is a list, in the engine's order:
    x varies fastest, then y, then z) or is a leaf. A leaf is empty, solid,
    or deformed ("normal", with 12 bytes of edges: three per axis, each
    byte two 4-bit corner heights), and has 6 face textures (indices of
    texture slots, faces in FACE_NAMES order) and a material.
    merged and surfaces hold the engine's precomputed faces, kept verbatim.
    """

    __slots__ = ("children", "kind", "edges", "tex", "material", "merged", "surfaces", "rawflags")

    def __init__(self, kind=_EMPTY, tex=None, material=MAT_AIR):
        self.children = None
        self.kind = kind
        self.edges = None
        self.tex = list(tex) if tex is not None else [DEFAULT_GEOM] * 6
        self.material = material
        self.merged = None
        self.surfaces = None
        self.rawflags = None  # the flags byte as read, kept while it still matches

    @property
    def is_leaf(self):
        return self.children is None

    @property
    def is_empty(self):
        return self.children is None and self.kind == _EMPTY

    @property
    def is_solid(self):
        return self.children is None and self.kind == _SOLID

    @property
    def is_deformed(self):
        return self.children is None and self.kind == _NORMAL

    def copy_leaf(self):
        c = Cube(self.kind, self.tex, self.material)
        c.edges = self.edges
        return c

    def __repr__(self):
        if self.children is not None:
            return "Cube(children)"
        kind = {_EMPTY: "empty", _SOLID: "solid", _NORMAL: "deformed"}[self.kind]
        return "Cube(%s, tex=%s, material=%d)" % (kind, self.tex, self.material)


class Entity:
    """A map entity: type, position, integer attributes and the game's extra
    bytes (for the RPG, the name of the definition it spawns)."""

    __slots__ = ("type", "pos", "attrs", "extra", "reserved")

    def __init__(self, type, pos, attrs=(), extra=b"", reserved=0):
        self.type = ENTITY_TYPES[type] if isinstance(type, str) else int(type)
        self.pos = tuple(float(v) for v in pos)
        self.attrs = [int(a) for a in attrs]
        self.extra = bytes(extra)
        self.reserved = reserved  # only Tesseract maps store it

    @property
    def type_name(self):
        return ENTITY_NAMES.get(self.type, str(self.type))

    @property
    def name(self):
        """The RPG definition the entity spawns ("guide", "coin"...)."""
        return self.extra.split(b"\0", 1)[0].decode("latin-1")

    @name.setter
    def name(self, value):
        raw = value.encode("latin-1")
        if len(raw) >= _RPG_NAME_SIZE:
            raise MapError("entity name %r is longer than %d bytes" % (value, _RPG_NAME_SIZE - 1))
        size = max(len(self.extra), _RPG_NAME_SIZE)
        self.extra = raw.ljust(size, b"\0")

    def __repr__(self):
        extra = ", name=%r" % self.name if self.name else ""
        return "Entity(%s, %s, %s%s)" % (self.type_name, self.pos, self.attrs, extra)


class Map:
    """A whole map. Build one with Map.load() or Map.new()."""

    def __init__(self):
        self.magic = b"MLAM"
        self.version = LAMIAE_VERSION
        self.worldsize = 1024
        self.vars = {}          # world variables: int, float or str values
        self.gametype = "rpg"
        self.extra_entity_size = _RPG_NAME_SIZE
        self.gamedata = bytes([2])  # the RPG's map data: its entity format version
        self.texmru = []        # the editor's recently used textures
        self.entities = []
        self.vslots = []        # texture slot settings, verbatim
        self.numvslots = 0
        self.root = [Cube() for _ in range(8)]
        self.numpvs = 0
        self.pvs = b""
        self.blendmap = 0
        self.blenddata = b""
        self.geometry_changed = False

    # ---------------------------------------------------------- loading

    @classmethod
    def new(cls, worldsize=1024, gametype="rpg"):
        """An empty world of the given size, all air."""
        if worldsize < 1 << 10 or worldsize > 1 << 16 or worldsize & (worldsize - 1):
            raise MapError("worldsize must be a power of two between 1024 and 65536")
        m = cls()
        m.worldsize = worldsize
        m.gametype = gametype
        if gametype != "rpg":
            m.extra_entity_size = 0
            m.gamedata = b""
        m.geometry_changed = True
        return m

    @classmethod
    def load(cls, path):
        with open(path, "rb") as f:
            return cls.from_bytes(gzip.decompress(f.read()))

    @classmethod
    def from_bytes(cls, data):
        r = _Reader(data)
        m = cls()
        m.magic = r.take(4)
        if m.magic == b"MLAM":
            m.version = r.unpack("<i")
            if m.version != LAMIAE_VERSION:
                raise MapError("Lamiae map version %d is not supported (only %d); "
                               "load and save it in the engine first" % (m.version, LAMIAE_VERSION))
        elif m.magic == b"TMAP":
            m.version = r.unpack("<i")
            if m.version != TESSERACT_VERSION:
                raise MapError("Tesseract map version %d is not supported (only %d)" % (m.version, TESSERACT_VERSION))
        elif m.magic == b"OCTA":
            raise MapError("old Cube 2 (OCTA) maps are not supported; load and save it in the engine first")
        else:
            raise MapError("not a map: unknown header %r" % m.magic)

        headersize, m.worldsize, numents, m.numpvs, m.blendmap, numvars, m.numvslots = r.unpack("<7i")
        if headersize != 36:
            raise MapError("unexpected header size %d" % headersize)
        if m.worldsize < 1 << 10 or m.worldsize > 1 << 16 or m.worldsize & (m.worldsize - 1):
            raise MapError("bad world size %d" % m.worldsize)
        if numents < 0 or numvars < 0 or m.numpvs < 0 or not 0 <= m.numvslots <= 0x10000:
            raise MapError("bad counts in the header")

        for _ in range(numvars):
            kind = r.byte()
            name = r.take(r.unpack("<H")).decode("latin-1")
            if kind == _ID_VAR:
                m.vars[name] = r.unpack("<i")
            elif kind == _ID_FVAR:
                m.vars[name] = r.unpack("<f")
            elif kind == _ID_SVAR:
                m.vars[name] = r.take(r.unpack("<H")).decode("latin-1")
            else:
                raise MapError("unknown kind %d of world variable %s" % (kind, name))

        n = r.byte()
        m.gametype = r.take(n + 1)[:n].decode("latin-1")
        m.extra_entity_size = r.unpack("<H")
        m.gamedata = r.take(r.unpack("<H"))
        m.texmru = r.array("H", r.unpack("<H"))

        tess = m.magic == b"TMAP"
        for _ in range(numents):
            pos = r.unpack("<3f")
            if tess:
                attrs = r.array("h", 5)
                etype, reserved = r.byte(), r.byte()
            else:
                attrs = r.array("i", r.byte())
                etype, reserved = r.byte(), 0
            extra = r.take(m.extra_entity_size)
            m.entities.append(Entity(etype, pos, attrs, extra, reserved))

        m.vslots = m._read_vslots(r)
        m.root = m._read_children(r, m.worldsize >> 1)

        if m.numpvs > 0:
            start = r.pos
            m._skip_pvs(r)
            m.pvs = data[start:r.pos]
        if m.blendmap:
            m.blenddata = data[r.pos:]
            r.pos = len(data)
        if r.pos != len(data):
            raise MapError("%d unexpected bytes at the end of the map" % (len(data) - r.pos))
        return m

    def _read_vslots(self, r):
        entries = []
        left = self.numvslots
        while left > 0:
            changed = r.unpack("<i")
            if changed < 0:
                skip = min(-changed, left)
                entries.append(("skip", -changed))
                left -= skip
                continue
            start = r.pos - 4
            r.take(4)  # previous slot of the chain
            if changed & (1 << _VSLOT_SHPARAM):
                for _ in range(r.unpack("<H")):
                    r.take(r.unpack("<H"))
                    r.take(16)
            sizes = ((_VSLOT_SCALE, 4), (_VSLOT_ROTATION, 4), (_VSLOT_OFFSET, 8), (_VSLOT_SCROLL, 8),
                     (_VSLOT_LAYER, 4), (_VSLOT_ALPHA, 8), (_VSLOT_COLOR, 12), (_VSLOT_REFRACT, 16),
                     (_VSLOT_DETAIL, 4))
            for bit, size in sizes:
                if changed & (1 << bit):
                    r.take(size)
            entries.append(("slot", bytes(r.data[start:r.pos])))
            left -= 1
        return entries

    def _read_children(self, r, size):
        return [self._read_cube(r, size) for _ in range(8)]

    def _read_cube(self, r, size):
        octsav = r.byte()
        kind = octsav & 7
        c = Cube()
        c.rawflags = octsav
        if kind == _CHILDREN:
            if size <= 1:
                raise MapError("the octree goes deeper than cubes of size 1")
            c.children = self._read_children(r, size >> 1)
            return c
        if kind not in (_EMPTY, _SOLID, _NORMAL):
            raise MapError("unknown cube kind %d" % kind)
        c.kind = kind
        if kind == _NORMAL:
            c.edges = r.take(12)
        c.tex = r.array("H", 6)
        if octsav & 0x40:
            c.material = r.unpack("<H")
        if octsav & 0x80:
            c.merged = r.byte()
        if octsav & 0x20:
            start = r.pos
            surfmask = r.byte()
            r.byte()  # total vertices
            for j in range(6):
                if not surfmask & (1 << j):
                    continue
                vertmask, numverts = r.byte(), r.byte()
                layerverts = numverts & 15
                if not layerverts:
                    continue
                hasxyz, hasnorm = bool(vertmask & 0x04), bool(vertmask & 0x80)
                if layerverts == 4 and hasxyz and vertmask & 0x01:
                    r.take(8)
                    hasxyz = False
                if hasnorm and vertmask & 0x08:
                    r.take(2)
                    hasnorm = False
                r.take(layerverts * ((4 if hasxyz else 0) + (2 if hasnorm else 0)))
            c.surfaces = bytes(r.data[start:r.pos])
        return c

    def _skip_pvs(self, r):
        totallen = r.unpack("<I")
        if totallen & 0x80000000:
            numwaterplanes = r.unpack("<I")
            for _ in range(numwaterplanes):
                if r.unpack("<i") < 0:
                    break
        r.take(2 * self.numpvs)
        r.take(totallen & 0x7FFFFFFF)

        # as the engine does: view cells split the world, so no deeper than it
        def viewcells(depth):
            leafmask = r.byte()
            if leafmask != 0xFF and depth <= 0:
                raise MapError("the visibility data goes deeper than the world")
            for i in range(8):
                if leafmask & (1 << i):
                    r.take(4)
                else:
                    viewcells(depth - 1)
        viewcells(self.worldsize.bit_length() - 1)

    # ---------------------------------------------------------- saving

    def save(self, path):
        data = self.to_bytes()
        with open(path, "wb") as f:
            f.write(gzip.compress(data, mtime=0))

    def to_bytes(self):
        out = bytearray()
        put = out.extend
        tess = self.magic == b"TMAP"
        if self.geometry_changed:
            self._drop_surfaces(self.root)
            numpvs, pvs = 0, b""
        else:
            numpvs, pvs = self.numpvs, self.pvs

        put(self.magic)
        put(struct.pack("<8i", self.version, 36, self.worldsize, len(self.entities),
                        numpvs, self.blendmap, len(self.vars), self.numvslots))

        for name, value in self.vars.items():
            raw = name.encode("latin-1")
            if isinstance(value, bool) or isinstance(value, int):
                put(bytes([_ID_VAR]) + struct.pack("<H", len(raw)) + raw + struct.pack("<i", int(value)))
            elif isinstance(value, float):
                put(bytes([_ID_FVAR]) + struct.pack("<H", len(raw)) + raw + struct.pack("<f", value))
            else:
                sraw = str(value).encode("latin-1")
                put(bytes([_ID_SVAR]) + struct.pack("<H", len(raw)) + raw + struct.pack("<H", len(sraw)) + sraw)

        gt = self.gametype.encode("latin-1")
        put(bytes([len(gt)]) + gt + b"\0")
        put(struct.pack("<H", self.extra_entity_size))
        put(struct.pack("<H", len(self.gamedata)) + bytes(self.gamedata))
        put(struct.pack("<H", len(self.texmru)) + struct.pack("<%dH" % len(self.texmru), *self.texmru))

        for e in self.entities:
            put(struct.pack("<3f", *e.pos))
            if tess:
                attrs = (list(e.attrs) + [0] * 5)[:5]
                put(struct.pack("<5h", *attrs) + bytes([e.type, e.reserved]))
            else:
                put(bytes([len(e.attrs)]) + struct.pack("<%di" % len(e.attrs), *e.attrs) + bytes([e.type]))
            extra = e.extra[:self.extra_entity_size].ljust(self.extra_entity_size, b"\0")
            put(extra)

        for kind, value in self.vslots:
            put(struct.pack("<i", -value) if kind == "skip" else value)

        self._write_children(out, self.root)
        put(pvs)
        if self.blendmap:
            put(self.blenddata)
        return bytes(out)

    def _write_children(self, out, cubes):
        for c in cubes:
            if c.children is not None:
                out.append(c.rawflags if c.rawflags is not None and c.rawflags & 7 == _CHILDREN else _CHILDREN)
                self._write_children(out, c.children)
                continue
            flags = c.kind
            if c.material != MAT_AIR:
                flags |= 0x40
            if c.merged is not None:
                flags |= 0x80
            if c.surfaces is not None:
                flags |= 0x20
            # bits the engine doesn't use survive as long as the rest still matches
            if c.rawflags is not None and c.rawflags & ~0x18 == flags:
                flags = c.rawflags
            out.append(flags)
            if c.kind == _NORMAL:
                out.extend(c.edges)
            out.extend(struct.pack("<6H", *c.tex))
            if flags & 0x40:
                out.extend(struct.pack("<H", c.material))
            if flags & 0x80:
                out.append(c.merged)
            if flags & 0x20:
                out.extend(c.surfaces)

    def _drop_surfaces(self, cubes):
        for c in cubes:
            if c.children is not None:
                self._drop_surfaces(c.children)
            else:
                c.merged = None
                c.surfaces = None

    # ---------------------------------------------------------- reading the world

    def leaves(self):
        """Every leaf cube as (x, y, z, size, cube)."""
        stack = [(self.root, 0, 0, 0, self.worldsize >> 1)]
        while stack:
            cubes, ox, oy, oz, size = stack.pop()
            for i, c in enumerate(cubes):
                x, y, z = ox + (i & 1) * size, oy + ((i >> 1) & 1) * size, oz + ((i >> 2) & 1) * size
                if c.children is not None:
                    stack.append((c.children, x, y, z, size >> 1))
                else:
                    yield x, y, z, size, c

    def cube_at(self, x, y, z):
        """The leaf containing the point, as (x, y, z, size, cube); None outside the world."""
        if not (0 <= x < self.worldsize and 0 <= y < self.worldsize and 0 <= z < self.worldsize):
            return None
        cubes, ox, oy, oz, size = self.root, 0, 0, 0, self.worldsize >> 1
        while True:
            i = (int(x >= ox + size)) | (int(y >= oy + size) << 1) | (int(z >= oz + size) << 2)
            ox, oy, oz = ox + (i & 1) * size, oy + ((i >> 1) & 1) * size, oz + ((i >> 2) & 1) * size
            c = cubes[i]
            if c.children is None:
                return ox, oy, oz, size, c
            cubes, size = c.children, size >> 1

    def ground(self, x, y, top=None):
        """The height of the first surface met going down at (x, y) from top
        (the top of the world by default): the top of a solid cube, or of a
        deformed one between its corners, as the editor's heightmap mode
        shapes them. 0 if there is nothing."""
        z = float(self.worldsize if top is None else top) - 0.5
        while z >= 0:
            found = self.cube_at(x, y, z)
            if found is None:
                return 0.0
            cx, cy, cz, size, c = found
            if c.is_solid:
                return float(cz + size)
            if c.is_deformed:
                # the z edges: corner (x, y) is edge 8 + y * 2 + x, top in the high nibble
                tops = [(c.edges[8 + i] >> 4) * size / 8.0 for i in range(4)]
                bottoms = [(c.edges[8 + i] & 15) * size / 8.0 for i in range(4)]
                u, v = (x - cx) / float(size), (y - cy) / float(size)
                t = (tops[0] * (1 - u) + tops[1] * u) * (1 - v) + (tops[2] * (1 - u) + tops[3] * u) * v
                b = (bottoms[0] * (1 - u) + bottoms[1] * u) * (1 - v) + (bottoms[2] * (1 - u) + bottoms[3] * u) * v
                if t > b:
                    return cz + t
            z = cz - 0.5
        return 0.0

    def water_level(self, lo=None, hi=None):
        """The top of the highest water in the box (the whole world by
        default), or None if there is none."""
        lo = lo or (0, 0, 0)
        hi = hi or (self.worldsize,) * 3
        best = None
        for x, y, z, size, c in self.leaves():
            if (c.material & 0x1C) == MAT_WATER \
                    and x < hi[0] and x + size > lo[0] and y < hi[1] and y + size > lo[1] \
                    and z < hi[2] and z + size > lo[2]:
                best = max(best or 0, z + size)
        return best

    # ---------------------------------------------------------- editing the world

    def fill(self, lo, hi, tex=DEFAULT_GEOM, material=None):
        """Make the box solid. tex is one slot for every face, (sides, top),
        (sides, top, bottom) or six slots in FACE_NAMES order."""
        texs = _expand_tex(tex)

        def apply(c):
            c.kind, c.edges, c.tex = _SOLID, None, list(texs)
            if material is not None:
                c.material = material
        self._edit(lo, hi, apply, sets_material=material is not None)

    def carve(self, lo, hi, material=None):
        """Make the box empty. Materials stay (water stays water, as when
        deleting cubes in the editor) unless one is given: MAT_AIR clears them."""
        def apply(c):
            c.kind, c.edges = _EMPTY, None
            if material is not None:
                c.material = material
        self._edit(lo, hi, apply, sets_material=material is not None)

    def set_material(self, lo, hi, material):
        """Set the material of the box (MAT_WATER, MAT_DEATH, MAT_CLIP...).
        A deformed cube the box only partly covers gets it too: a cube has
        one material, and changing it doesn't change the shape."""
        def apply(c):
            c.material = material
        self._edit(lo, hi, apply, partial=apply, sets_material=True)

    def set_texture(self, lo, hi, tex, faces=None):
        """Change face textures in the box: faces is a list of face indices
        or names ("+z" is the top); every face when left out."""
        if faces is None:
            faces = range(6)
        idx = [FACE_NAMES.index(f) if isinstance(f, str) else int(f) for f in faces]

        def apply(c):
            for i in idx:
                c.tex[i] = tex
        self._edit(lo, hi, apply, keep_shape=True)

    def heightfield(self, lo, hi, height, tex=DEFAULT_GEOM, size=16, minsize=None):
        """Shape terrain in the box: below height(x, y) solid, above it empty.

        The box is cut in cubes of the given size. A cube the surface crosses
        gets its four top corners on the surface, rounded to eighths of the
        cube (the engine's resolution), as when pushing corners in the
        editor. height takes world x and y and returns world z.

        A cube can only slope between its floor and its ceiling: where the
        surface goes through either, the slope is cut at the cube's edge and
        the cube above or below takes the rest, which leaves a small step
        along the line where the surface crosses the layers of cubes. That is
        a limit of the engine's geometry (a cube has eight corners), and
        terrain shaped in the editor has it too. Giving minsize (smaller than
        size) splits those cubes in 8 down to that size: the steps get
        smaller and more numerous, and the map grows a lot.
        """
        if minsize is None:
            minsize = size
        lo = [int(v) for v in lo]
        hi = [int(v) for v in hi]
        for v in (size, minsize):
            if v < 1 or v & (v - 1):
                raise MapError("size and minsize must be powers of two")
        texs = _expand_tex(tex)
        self.geometry_changed = True
        cache = {}

        def h(x, y):
            v = cache.get((x, y))
            if v is None:
                v = cache[(x, y)] = height(x, y)
            return v

        def cell(x, y, z, s):
            corners = [h(x + dx, y + dy) for dy in (0, s) for dx in (0, s)]
            box = ((x, y, z), (x + s, y + s, z + s))
            if min(corners) >= z + s:
                self.fill(*box, tex=texs)
            elif max(corners) <= z:
                self.carve(*box)
            elif min(corners) >= z and max(corners) <= z + s or s <= minsize:
                eighths = [max(0, min(8, int(round((c - z) * 8.0 / s)))) for c in corners]
                self.shape(box[0], s, eighths, tex=texs)
            else:
                half = s >> 1
                for dz in (0, half):
                    for dy in (0, half):
                        for dx in (0, half):
                            cell(x + dx, y + dy, z + dz, half)

        for x in range(lo[0], hi[0], size):
            for y in range(lo[1], hi[1], size):
                for z in range(lo[2], hi[2], size):
                    cell(x, y, z, size)

    def level_terrain(self, lo, levels, step=8, size=16, tex=DEFAULT_GEOM, top=None):
        """Terrain made of levels, as in Populous: exact, with no steps.

        levels is a grid of whole numbers, levels[i][j] being the height of
        the corner at x = lo[0] + i * size, y = lo[1] + j * size, in levels
        of step units above lo[2]. Corners that touch (diagonals included)
        may differ by one level at most; limit_slopes() makes a grid so.
        Every cell then slopes within a single layer of cubes, so each ramp
        is exactly what the engine can draw. step must divide size, in
        eighths of it: with cubes of 16, steps of 2, 4, 8 or 16. Everything
        above the terrain, up to top (lo[2] + 32 levels by default), is
        emptied.
        """
        if size < 1 or size & (size - 1):
            raise MapError("size must be a power of two")
        if step <= 0 or size % step or (step * 8) % size:
            raise MapError("step must divide size into eighths: with cubes of %d, one of %s"
                           % (size, ", ".join(str(size * k // 8) for k in (1, 2, 4, 8) if size * k % 8 == 0)))
        nx, ny = len(levels) - 1, len(levels[0]) - 1
        for i in range(nx + 1):
            for j in range(ny + 1):
                for di in (-1, 0, 1):
                    for dj in (-1, 0, 1):
                        a, b = i + di, j + dj
                        if 0 <= a <= nx and 0 <= b <= ny and abs(levels[a][b] - levels[i][j]) > 1:
                            raise MapError("corners (%d, %d) and (%d, %d) differ by more than one level; "
                                           "use limit_slopes()" % (i, j, a, b))
        texs = _expand_tex(tex)
        x0, y0, z0 = (int(v) for v in lo)
        if top is None:
            top = z0 + 32 * step
        if (z0 % size) or (x0 % size) or (y0 % size):
            raise MapError("lo must lie on the grid of size %d" % size)
        self.geometry_changed = True
        for i in range(nx):
            for j in range(ny):
                x, y = x0 + i * size, y0 + j * size
                corners = [levels[i][j], levels[i + 1][j], levels[i][j + 1], levels[i + 1][j + 1]]
                heights = [z0 + k * step for k in corners]
                layer = z0 + (min(heights) - z0) // size * size
                if layer > z0:
                    self.fill((x, y, z0), (x + size, y + size, layer), tex=texs)
                eighths = [(h - layer) * 8 // size for h in heights]
                self.shape((x, y, layer), size, eighths, tex=texs)
                if layer + size < top:
                    self.carve((x, y, layer + size), (x + size, y + size, top))

    def ramp(self, lo, hi, rising="+x", tex=DEFAULT_GEOM, size=16):
        """A solid ramp filling the box, its top going from lo's z to hi's z
        in the direction given ("+x", "-x", "+y" or "-y")."""
        axis = {"x": 0, "y": 1}[rising[1]]
        a, b = lo[axis], hi[axis]
        z0, z1 = lo[2], hi[2]
        if rising[0] == "-":
            z0, z1 = z1, z0

        def height(x, y):
            t = (((x, y)[axis]) - a) / float(b - a)
            return z0 + (z1 - z0) * min(1.0, max(0.0, t))
        self.heightfield(lo, hi, height, tex=tex, size=size)

    def shape(self, pos, size, corners, tex=None):
        """Make the cube of the given size at pos solid with its four top
        corners at the given heights, in eighths of the cube (0 to 8), in the
        order (x, y), (x + 1, y), (x, y + 1), (x + 1, y + 1). All 8 is a
        full cube, all 0 an empty one."""
        corners = [max(0, min(8, int(h))) for h in corners]
        if len(corners) != 4:
            raise MapError("shape takes four corner heights")
        texs = _expand_tex(tex) if tex is not None else None
        hi = tuple(int(v) + size for v in pos)
        if all(h == 8 for h in corners):
            return self.fill(pos, hi, tex=texs if texs else DEFAULT_GEOM)
        if all(h == 0 for h in corners):
            return self.carve(pos, hi)
        # x and y edges span the whole cube; z edges (the last four) rise
        # from the bottom (low nibble 0) to each corner (high nibble)
        edges = bytes([0x80] * 8 + [h << 4 for h in corners])

        def apply(c):
            c.kind, c.edges = _NORMAL, edges
            if texs:
                c.tex = list(texs)
        self._edit(pos, hi, apply)

    def optimize(self):
        """Merge groups of 8 identical empty or solid cubes back into one."""
        def merge(cubes):
            for c in cubes:
                if c.children is not None:
                    merge(c.children)
                    first = c.children[0]
                    if all(k.children is None and k.kind in (_EMPTY, _SOLID) and k.kind == first.kind
                           and k.tex == first.tex and k.material == first.material for k in c.children):
                        c.children = None
                        c.kind, c.tex, c.material, c.edges = first.kind, list(first.tex), first.material, None
                        c.merged = c.surfaces = None
                        self.geometry_changed = True
        merge(self.root)

    def _edit(self, lo, hi, apply, keep_shape=False, partial=None, sets_material=False):
        lo = [int(v) for v in lo]
        hi = [int(v) for v in hi]
        if any(h <= l for l, h in zip(lo, hi)):
            return
        lo = [max(0, v) for v in lo]
        hi = [min(self.worldsize, v) for v in hi]
        self.geometry_changed = True

        def visit(cubes, ox, oy, oz, size):
            for i, c in enumerate(cubes):
                x, y, z = ox + (i & 1) * size, oy + ((i >> 1) & 1) * size, oz + ((i >> 2) & 1) * size
                if x >= hi[0] or y >= hi[1] or z >= hi[2] or x + size <= lo[0] or y + size <= lo[1] or z + size <= lo[2]:
                    continue
                inside = x >= lo[0] and y >= lo[1] and z >= lo[2] and \
                    x + size <= hi[0] and y + size <= hi[1] and z + size <= hi[2]
                if inside and (c.children is None or not (keep_shape or (not sets_material and _mixed_materials(c)))):
                    if c.children is not None:
                        # the whole node becomes one leaf, like its first leaf
                        first = c
                        while first.children is not None:
                            first = first.children[0]
                        c.children = None
                        c.kind, c.tex, c.material, c.edges = first.kind, list(first.tex), first.material, first.edges
                    c.merged = c.surfaces = None
                    apply(c)
                    continue
                if c.children is None:
                    if c.kind == _NORMAL and partial:
                        c.rawflags = None
                        partial(c)
                        continue
                    if c.kind == _NORMAL:
                        raise MapError("the box cuts through the deformed cube of size %d at (%d, %d, %d); "
                                       "edit it as a whole" % (size, x, y, z))
                    if size <= 1:
                        continue
                    c.children = [c.copy_leaf() for _ in range(8)]
                    c.merged = c.surfaces = None
                visit(c.children, x, y, z, size >> 1)

        visit(self.root, 0, 0, 0, self.worldsize >> 1)

    # ---------------------------------------------------------- entities

    def add_entity(self, type, pos, attrs=(), name=None):
        """Add an entity; type is a number or a name from ENTITY_TYPES. name is
        the RPG definition it spawns (a critter, an item...)."""
        e = Entity(type, pos, attrs, b"\0" * self.extra_entity_size)
        if name is not None:
            if self.extra_entity_size < _RPG_NAME_SIZE:
                raise MapError("this map's entities have no room for names")
            e.name = name
        self.entities.append(e)
        return e

    def house(self, lo, size, height=40, wall=3, floor=6, roof=1, base=4,
              door="-y", windows=True, thickness=8, overhang=8, light=True, lightgroup=0):
        """A house of cubes: lo is the (x, y, z) corner of its floor, size its
        (width along x, depth along y). Walls height units high and thickness
        thick, with a door in the wall facing door ("-x", "+x", "-y", "+y"),
        a window in each other wall, a gable roof of 45 degrees along the
        longer side, a stone base under the floor and a light inside. Slots
        as in fill(). Everything should be on a grid of 8, and the shorter
        side a multiple of 16: the roof's slopes are only exact then. On a
        TerrainMesh, flatten the ground a little below z (2 units) so that it
        doesn't show through the floor. With a lightgroup N, the engine asks
        the script alias light_N for the light's radius and colour every
        frame, so scripts can switch it on and off (daynight.lua does so at
        dusk and dawn)."""
        x0, y0, z = (int(v) for v in lo)
        w, d = (int(v) for v in size)
        x1, y1, top, t, o = x0 + w, y0 + d, z + int(height), int(thickness), int(overhang)
        if any(v % 8 for v in (x0, y0, z, w, d, height, thickness, overhang)):
            raise MapError("a house goes on a grid of 8")
        if min(w, d) % 16:
            raise MapError("the shorter side of a house is a multiple of 16, for its ridge to be on the grid")
        if min(w, d) < 2 * t + 16 or height < 24 + o:
            raise MapError("the house is too small for its walls, door and roof")
        self.fill((x0, y0, z - 32), (x1, y1, z), tex=(base, floor))
        self.fill((x0, y0, z), (x1, y1, top), tex=wall)
        self.carve((x0 + t, y0 + t, z), (x1 - t, y1 - t, top))
        sides = {"-x": (0, x0, x0 + t), "+x": (0, x1 - t, x1), "-y": (1, y0, y0 + t), "+y": (1, y1 - t, y1)}
        if door not in sides:
            raise MapError("door faces -x, +x, -y or +y")
        for name, (axis, a, b) in sides.items():
            if name == door:
                width, z0, z1 = 16, z, z + 24
            elif windows:
                width, z0, z1 = 16, z + 8, z + 24
            else:
                continue
            mid = ((y0 + y1) if axis == 0 else (x0 + x1)) // 2
            mid -= mid % 8
            if axis == 0:
                self.carve((a, mid - width // 2, z0), (b, mid + width // 2, z1))
            else:
                self.carve((mid - width // 2, a, z0), (mid + width // 2, b, z1))
        # the roof: two slopes meeting at the ridge, overhanging the walls
        if w >= d:
            half = d // 2
            ridge = y0 + half
            self.ramp((x0 - o, y0 - o, top - o), (x1 + o, ridge, top + half), "+y", tex=(wall, roof), size=8)
            self.ramp((x0 - o, ridge, top - o), (x1 + o, y1 + o, top + half), "-y", tex=(wall, roof), size=8)
        else:
            half = w // 2
            ridge = x0 + half
            self.ramp((x0 - o, y0 - o, top - o), (ridge, y1 + o, top + half), "+x", tex=(wall, roof), size=8)
            self.ramp((ridge, y0 - o, top - o), (x1 + o, y1 + o, top + half), "-x", tex=(wall, roof), size=8)
        if light:
            self.add_entity("light", ((x0 + x1) / 2.0, (y0 + y1) / 2.0, top - o - 4),
                            [max(w, d), 255, 210, 160, 0, int(lightgroup)])

    def add_models(self, models, first=0, z=0):
        """Place map models: models is a list of (name, x, y), as returned
        by TerrainMesh.write(), and the model of each is number first + its
        position in the list in the map's -art.cfg (see mapmodel_cfg())."""
        return [self.add_entity("mapmodel", (x, y, z), [first + i, 0, 0, 0, 0])
                for i, (name, x, y) in enumerate(models)]

    def add_props(self, props, first=0):
        """Place what a Props scattered: its models are numbers first and on
        in the map's -art.cfg (props.mapmodel_cfg(first))."""
        return [self.add_entity("mapmodel", (x, y, z), [first + k, yaw, 0, 0, scale])
                for k, x, y, z, yaw, scale in props.placed]

    def entities_of(self, type):
        t = ENTITY_TYPES[type] if isinstance(type, str) else type
        return [e for e in self.entities if e.type == t]


class Props:
    """Map models dotted over the ground: trees, bushes, grass, stones.

        props = lm.Props(seed=1)
        props.scatter(terrain.height, ["vini/tree", "vini/pinetree"], spacing=40,
                      where=lambda x, y, z, slope: slope < 25 and not terrain.near_path(x, y, 12),
                      area=(0, 0, 1024, 1024), room=24)
        props.scatter(terrain.height, ["wind/trees/grass1"], spacing=16, chance=0.3, ...)
        m.add_props(props, first=len(other_models))
        art += props.mapmodel_cfg(first=len(other_models))

    scatter() tries a point in each spacing x spacing cell of the area, moved
    at random within it, and keeps it if chance allows, where(x, y, z, slope)
    is true and nothing placed before is within room of it (the larger room
    of the two): trees first, then what goes between them. Each gets one of
    the models, a random turn and a size from scale (percent). The same seed
    places the same things.
    """

    def __init__(self, seed=0):
        import random
        self.random = random.Random(seed)
        self.models = []   # names, in the order of their mmodel lines
        self.placed = []   # (model index, x, y, z, yaw, scale percent)
        self._rooms = {}   # cell of 32 -> [(x, y, room)]
        self._maxroom = 0.0

    def _model(self, name):
        if name not in self.models:
            self.models.append(name)
        return self.models.index(name)

    def _free(self, x, y, room):
        cx, cy = int(x // 32), int(y // 32)
        reach = int(max(room, self._maxroom) // 32) + 1
        for dx in range(-reach, reach + 1):
            for dy in range(-reach, reach + 1):
                for px, py, pr in self._rooms.get((cx + dx, cy + dy), ()):
                    if math.hypot(px - x, py - y) < max(room, pr):
                        return False
        return True

    def scatter(self, height, models, spacing, where=None, area=(0, 0, 1024, 1024), chance=1.0,
                room=None, scale=(80, 120), sink=1.0):
        """Place things over the area; height(x, y) is the ground, as
        TerrainMesh.height. sink puts them that far into the ground, so they
        don't float where it slopes. Returns how many were placed."""
        if not models:
            raise MapError("scatter needs at least one model")
        room = spacing * 0.5 if room is None else room
        x0, y0, x1, y1 = area
        count = 0
        rnd = self.random
        y = y0
        while y < y1:
            x = x0
            while x < x1:
                px, py = x + rnd.random() * spacing, y + rnd.random() * spacing
                keep = rnd.random() < chance
                pick, yaw, size = rnd.choice(models), rnd.randrange(360), rnd.uniform(*scale)
                if keep and px < x1 and py < y1:
                    z = height(px, py)
                    e = 1.0
                    dx = (height(px + e, py) - height(px - e, py)) / (2 * e)
                    dy = (height(px, py + e) - height(px, py - e)) / (2 * e)
                    slope = math.degrees(math.atan(math.hypot(dx, dy)))
                    if (where is None or where(px, py, z, slope)) and self._free(px, py, room):
                        self.placed.append((self._model(pick), px, py, z - sink, yaw, int(round(size))))
                        self._rooms.setdefault((int(px // 32), int(py // 32)), []).append((px, py, room))
                        self._maxroom = max(self._maxroom, room)
                        count += 1
                x += spacing
            y += spacing
        return count

    def mapmodel_cfg(self, first=0):
        return mapmodel_cfg([(name, 0, 0) for name in self.models], first)


class TerrainMesh:
    """Smooth terrain as a mesh: tiles of OBJ models that the engine draws
    and collides with by their triangles, placed in the map as map models.

        t = lm.TerrainMesh(height, area=(0, 0, 1024, 1024))
        t.material("textures/pk02/pk02_sand01_C.png", lambda x, y, z, slope: z < 150)
        t.material("textures/blindabuser/ba_rock_new.png", lambda x, y, z, slope: slope > 25)
        t.material("textures/blindabuser/ba_grass_new.png")       # everything else
        models = t.write("/path/to/lamiae", "generated/mymap")
        m.add_models(models)            # and mapmodel_cfg(models) in the -art.cfg

    height takes world x and y and returns world z. The area is cut in tiles
    of tile units, so the engine can skip those out of view, with a vertex
    every grid units. Up to four materials: at each point the first one
    whose test passes (x, y, z and the slope in degrees) is used, and a
    material without a test takes the rest. The engine blends them over
    blend units where they meet, from a weight map of weights x weights
    pixels per tile. Textures are paths under media/, as in a map's
    -art.cfg; a material may also have a normal map and some shine.

    flatten() levels places to build on, and path() marks paths that a
    material can follow (near_path() in its test); route() finds a way for
    one around water or steep ground.

    Unlike cubes, the mesh is not part of the map's geometry: the editor can't
    reshape it and texture blending of the editor doesn't apply. It costs a
    little more to draw than cubes (a few tenths of a millisecond a frame,
    measured with tools/bench_terrain.sh).
    """

    MAXMATERIALS = 4

    def __init__(self, height, area=(0, 0, 1024, 1024), tile=256, grid=8, texscale=64.0,
                 blend=12.0, weights=64):
        self.base = height
        self.pads = []
        self.paths = []
        self.grades = []
        self._gradecells = None
        self.area = tuple(int(v) for v in area)
        self.tile = int(tile)
        self.grid = int(grid)
        self.texscale = float(texscale)
        self.blend = float(blend)
        self.weights = int(weights)
        self.materials = []
        if self.tile % self.grid:
            raise MapError("tile must be a whole number of grid steps")
        if self.weights < 2:
            raise MapError("the weight map needs at least 2 pixels a side")

    def material(self, texture, when=None, normalmap=None, spec=0):
        """Add a material; spec is its shine in percent (0, the default, is
        matte, which suits most ground)."""
        if len(self.materials) >= self.MAXMATERIALS:
            raise MapError("a terrain mesh blends %d materials at most" % self.MAXMATERIALS)
        self.materials.append((texture, when, normalmap, spec))
        return self

    def flatten(self, lo, hi, z, margin=24):
        """Make the ground flat at height z over the rectangle from lo (x, y)
        to hi, going back to the height function over margin units around
        it: a place to build on."""
        self.pads.append((float(lo[0]), float(lo[1]), float(hi[0]), float(hi[1]), float(z), float(margin)))
        return self

    def path(self, points, width=12, grade=16):
        """A path through the given (x, y) points, width units wide, for
        materials to follow with near_path(). With grade, the ground across
        it is level, at the height of its middle, going back to the slope
        over grade units on each side: a way cut into a hillside, which
        characters can walk along without sliding off. grade=0 leaves the
        ground as it is."""
        self.paths.append(([(float(x), float(y)) for x, y in points], float(width)))
        if grade:
            self.grades.append(([(float(x), float(y)) for x, y in points], float(width), float(grade)))
            self._gradecells = None
        return self

    def _graded(self, x, y, z):
        if self._gradecells is None:
            # segments by cells of 64 units, so a point only looks at those near it
            self._gradecells = {}
            for gi, (points, width, grade) in enumerate(self.grades):
                reach = width / 2.0 + grade
                for si, ((ax, ay), (bx, by)) in enumerate(zip(points, points[1:])):
                    for cx in range(int((min(ax, bx) - reach) // 64), int((max(ax, bx) + reach) // 64) + 1):
                        for cy in range(int((min(ay, by) - reach) // 64), int((max(ay, by) + reach) // 64) + 1):
                            self._gradecells.setdefault((cx, cy), []).append((gi, si))
        # only the nearest path counts: where paths meet or pass close by,
        # one levelling the ground of another would leave steps between them
        best = None
        for gi, si in self._gradecells.get((int(x // 64), int(y // 64)), ()):
            points, width, grade = self.grades[gi]
            (ax, ay), (bx, by) = points[si], points[si + 1]
            dx, dy = bx - ax, by - ay
            l2 = dx * dx + dy * dy
            t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / l2)) if l2 else 0.0
            px, py = ax + t * dx, ay + t * dy
            d = math.hypot(x - px, y - py) - width / 2.0 - 2
            if d < grade and (best is None or d < best[0]):
                best = (d, px, py, grade)
        if best:
            d, px, py, grade = best
            mid = self._unpathed(px, py)
            k = 0.0 if d <= 0 else d / grade
            k = k * k * (3 - 2 * k)
            z = mid + (z - mid) * k
        return z

    def route(self, start, end, avoid=None, step=16, climb=4.0, maxslope=26):
        """Points for path() from start to end (x, y) over the ground, on a
        grid of step units: going around where avoid(x, y, z) is true (water,
        say), never climbing more steeply than maxslope degrees (the engine's
        characters slide down slopes over 30; path() with grade levels the
        ground across the way, for a path along a hillside) and preferring gentle slopes (each unit
        climbed or descended costs as much as climb units walked). None if
        there is no way."""
        maxrise = math.tan(math.radians(maxslope)) if maxslope is not None else None
        import heapq
        x0, y0, x1, y1 = self.area
        cols, rows = (x1 - x0) // step + 1, (y1 - y0) // step + 1

        def node(p):
            return (min(cols - 1, max(0, int(round((p[0] - x0) / float(step))))),
                    min(rows - 1, max(0, int(round((p[1] - y0) / float(step))))))

        zs = {}

        def z(c, r):
            if (c, r) not in zs:  # the ground a path's middle follows: flattened, not cut by other paths
                zs[(c, r)] = self._unpathed(x0 + c * step, y0 + r * step)
            return zs[(c, r)]

        a, b = node(start), node(end)
        best, came, todo = {a: 0.0}, {}, [(0.0, a)]
        while todo:
            cost, n = heapq.heappop(todo)
            if n == b:
                break
            if cost > best[n]:
                continue
            c, r = n
            for dc in (-1, 0, 1):
                for dr in (-1, 0, 1):
                    m = (c + dc, r + dr)
                    if m == n or not (0 <= m[0] < cols and 0 <= m[1] < rows):
                        continue
                    mz = z(*m)
                    if avoid and m != b and avoid(x0 + m[0] * step, y0 + m[1] * step, mz):
                        continue
                    run = step * math.hypot(dc, dr)
                    if maxrise is not None and abs(mz - z(c, r)) > maxrise * run:
                        continue
                    new = cost + run + climb * abs(mz - z(c, r))
                    if new < best.get(m, float("inf")):
                        best[m], came[m] = new, n
                        heapq.heappush(todo, (new, m))
        if b not in best:
            return None
        cells = [b]
        while cells[-1] != a:
            cells.append(came[cells[-1]])
        pts = [(x0 + c * step, y0 + r * step) for c, r in reversed(cells)]
        pts = [tuple(start)] + pts[1:-1] + [tuple(end)]
        for _ in range(2):  # round the corners of the grid
            out = [pts[0]]
            for (ax, ay), (bx, by) in zip(pts, pts[1:]):
                out += [(0.75 * ax + 0.25 * bx, 0.75 * ay + 0.25 * by),
                        (0.25 * ax + 0.75 * bx, 0.25 * ay + 0.75 * by)]
            pts = out[:1] + out[2:-1] + [pts[-1]] if len(out) > 3 else pts
        return pts

    def height(self, x, y):
        """The ground's height, flattened and graded where asked."""
        z = self._unpathed(x, y)
        return self._graded(x, y, z) if self.grades else z

    def _unpathed(self, x, y):
        z = self.base(x, y)
        for x0, y0, x1, y1, pz, margin in self.pads:
            d = math.hypot(max(x0 - x, 0.0, x - x1), max(y0 - y, 0.0, y - y1))
            if d < margin:
                t = d / margin if margin > 0 else 1.0
                t = t * t * (3 - 2 * t)
                z = pz + (z - pz) * t
        return z

    def on_flat(self, x, y, extra=0):
        """Whether (x, y) is on a flattened place, or within extra units of one."""
        return any(x0 - extra <= x <= x1 + extra and y0 - extra <= y <= y1 + extra
                   for x0, y0, x1, y1, _, _ in self.pads)

    def near_path(self, x, y, extra=0):
        """Whether (x, y) is on a path, or within extra units of one."""
        for points, width in self.paths:
            for (ax, ay), (bx, by) in zip(points, points[1:]):
                dx, dy = bx - ax, by - ay
                l2 = dx * dx + dy * dy
                t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / l2)) if l2 else 0.0
                if math.hypot(x - ax - t * dx, y - ay - t * dy) <= width / 2.0 + extra:
                    return True
        return False

    def normal(self, x, y, e=1.0):
        dx = (self.height(x + e, y) - self.height(x - e, y)) / (2 * e)
        dy = (self.height(x, y + e) - self.height(x, y - e)) / (2 * e)
        l = math.sqrt(dx * dx + dy * dy + 1.0)
        return (-dx / l, -dy / l, 1.0 / l)

    def pick(self, x, y):
        """The material at a point, before blending."""
        z = self.height(x, y)
        slope = math.degrees(math.acos(min(1.0, self.normal(x, y)[2])))
        for k, (_, when, _, _) in enumerate(self.materials):
            if when is None or when(x, y, z, slope):
                return k
        return len(self.materials) - 1

    def weightmap(self):
        """Blended weights of each material on a grid over the whole area, so
        that tiles meet without seams: (spacing, columns, rows, w) with
        w[k][row][column] for material k."""
        x0, y0, x1, y1 = self.area
        step = self.tile / float(self.weights - 1)
        cols = -(-(x1 - x0) // self.tile) * (self.weights - 1) + 1
        rows = -(-(y1 - y0) // self.tile) * (self.weights - 1) + 1
        n = len(self.materials)
        w = [[[0.0] * cols for _ in range(rows)] for _ in range(n)]
        for r in range(rows):
            for c in range(cols):
                w[self.pick(x0 + c * step, y0 + r * step)][r][c] = 1.0
        radius = int(round(self.blend / (4.0 * step)))  # two box passes: about blend wide
        if radius > 0:
            for k in range(n):
                for _ in range(2):
                    w[k] = [_boxblur(row, radius) for row in w[k]]
                    w[k] = [list(col) for col in zip(*[_boxblur(list(col), radius) for col in zip(*w[k])])]
        return step, cols, rows, w

    def write(self, root, name):
        """Write the tiles under root/media/models/name/ and return them as a
        list of (model name, x, y) for Map.add_models() and mapmodel_cfg()."""
        if not self.materials:
            raise MapError("a terrain mesh needs at least one material")
        x0, y0, x1, y1 = self.area
        weights = self.weightmap()
        base = os.path.join(root, "media", "models", name.strip("/"))
        flat = None
        if any(m[2] for m in self.materials) and not all(m[2] for m in self.materials):
            flat = "flat_n.png"  # for the materials without one, as the engine needs all or none
            os.makedirs(base, exist_ok=True)
            write_png(os.path.join(base, flat), 1, 1, [bytes([128, 128, 255, 255])])
        models = []
        for ty in range(y0, y1, self.tile):
            for tx in range(x0, x1, self.tile):
                model = "%s/tile_%d_%d" % (name.strip("/"), tx, ty)
                d = os.path.join(root, "media", "models", model)
                os.makedirs(d, exist_ok=True)
                self._write_tile(d, model, tx, ty, min(self.tile, x1 - tx), min(self.tile, y1 - ty),
                                 weights, flat)
                models.append((model, tx, ty))
        return models

    def _write_tile(self, d, model, ox, oy, w, h, weights, flat):
        # the engine reads OBJ's (x, y, z) as its (z, -x, y): write (-y, z, x)
        def objvec(x, y, z):
            return "%.4f %.4f %.4f" % (-y, z, x)

        nx, ny = w // self.grid, h // self.grid
        s = self.texscale
        lines = ["# terrain tile at (%d, %d), written by lamiaemap.TerrainMesh" % (ox, oy)]
        for j in range(ny + 1):
            for i in range(nx + 1):
                x, y = ox + i * self.grid, oy + j * self.grid
                lines.append("v " + objvec(x - ox, y - oy, self.height(x, y)))
                # the engine reads vt (u, v) as (u, 1 - v): this gives (x, y + 1) / texscale
                lines.append("vt %.4f %.4f" % (x / s, -y / s))
                lines.append("vn " + objvec(*self.normal(x, y)))
        faces = []
        for j in range(ny):
            for i in range(nx):
                a = j * (nx + 1) + i + 1  # OBJ counts from 1
                b, c, dd = a + 1, a + nx + 1, a + nx + 2
                faces += [(a, c, b), (b, c, dd)]
        facelines = ["f %d/%d/%d %d/%d/%d %d/%d/%d" % (p, p, p, q, q, q, r, r, r) for p, q, r in faces]
        lines += ["g terrain"] + facelines
        lines += ["g collide"] + facelines  # the same triangles once more, only to collide with

        # this tile's part of the weight map, a pixel on each grid point of it
        step, _, _, wm = weights
        n = self.weights
        c0 = int(round((ox - self.area[0]) / step))
        r0 = int(round((oy - self.area[1]) / step))
        pixels = []
        for r in range(n):
            row = bytearray()
            for c in range(n):
                vals = [wm[k][r0 + r][c0 + c] for k in range(len(self.materials))]
                total = sum(vals) or 1.0
                vals = [int(round(255 * v / total)) for v in vals] + [0] * (4 - len(vals))
                row += bytes(vals)
            pixels.append(bytes(row))
        write_png(os.path.join(d, "weights.png"), n, n, pixels)
        # pixel (column, row) at texture coordinates (x / s, y / s + 1)
        k = s / (step * n)
        layermap = (k, k, (0.5 - ox / step) / n, (0.5 - (oy + s) / step) / n)

        up = "../" * (model.count("/") + 2)  # from media/models/<model>/ back to media/
        cfg = ["objload tris.obj"]
        for i, (texture, _, normalmap, spec) in enumerate(self.materials):
            nm = up + normalmap if normalmap else ("../" + flat if flat else "")
            cfg.append('objlayer terrain %d "%s%s" "%s" %d' % (i, up, texture, nm, spec))
        cfg.append('objlayermap terrain weights.png %.8g %.8g %.8g %.8g' % layermap)
        cfg.append("objtricollide collide")

        with open(os.path.join(d, "tris.obj"), "w") as f:
            f.write("\n".join(lines) + "\n")
        with open(os.path.join(d, "obj.cfg"), "w") as f:
            f.write("\n".join(cfg) + "\n")


class Waypoints:
    """Where characters can walk, for the engine's route finding: the map's
    waypoints file (<map>.wpt, next to the .ogz), which the engine otherwise
    makes from where the player walks with /dropwaypoints 1.

        wp = lm.Waypoints()
        wp.add_path(points, terrain.height)       # (x, y) points, every 16 units
        wp.save("games/platformer/maps/mymap.wpt")

    Points closer than merge units are one, so paths that meet or cross join
    there, and links go both ways.
    """

    def __init__(self, merge=8):
        self.merge = float(merge)
        self.points = []
        self.links = []

    def add(self, pos):
        """The index of the point at pos (x, y, z), added unless one is near."""
        for i, p in enumerate(self.points):
            if math.dist(p, pos) <= self.merge:
                return i
        self.points.append(tuple(float(v) for v in pos))
        self.links.append([])
        return len(self.points) - 1

    def link(self, a, b):
        if a != b:
            if b not in self.links[a]:
                self.links[a].append(b)
            if a not in self.links[b]:
                self.links[b].append(a)

    def add_path(self, points, height, spacing=16, lift=1):
        """Points along a line through the given (x, y) points, every spacing
        units, at height(x, y) + lift (on the ground: where the feet are),
        each linked to the next. Returns their indices."""
        out, carry = [], 0.0
        pts = [(float(x), float(y)) for x, y in points]
        def put(x, y):
            i = self.add((x, y, height(x, y) + lift))
            if out and out[-1] != i:
                self.link(out[-1], i)
            if not out or out[-1] != i:
                out.append(i)
        put(*pts[0])
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            length = math.hypot(bx - ax, by - ay)
            t = spacing - carry
            while t <= length:
                put(ax + (bx - ax) * t / length, ay + (by - ay) * t / length)
                t += spacing
            carry = length - (t - spacing)
        put(*pts[-1])
        return out

    def to_bytes(self):
        if len(self.points) > 65535 or any(len(l) > 255 for l in self.links):
            raise MapError("too many waypoints or links for the engine")
        out = [b"OWPT", struct.pack("<H", len(self.points))]
        for p, links in zip(self.points, self.links):
            out.append(struct.pack("<fffB", p[0], p[1], p[2], len(links)))
            out.append(struct.pack("<%dH" % len(links), *[l + 1 for l in links]))  # the file counts from 1
        return gzip.compress(b"".join(out))

    def save(self, path):
        with open(path, "wb") as f:
            f.write(self.to_bytes())


def _mixed_materials(c):
    """Whether the leaves under a node have different materials, which
    making it one leaf would lose (water, say, spread over the whole node)."""
    first, stack = None, [c]
    while stack:
        n = stack.pop()
        if n.children is not None:
            stack.extend(n.children)
        elif first is None:
            first = n.material
        elif n.material != first:
            return True
    return False


class HeightGrid:
    """Heights sampled on a grid, read back smoothly between samples: a
    height function for TerrainMesh from a map shaped by hand.

        h = lm.HeightGrid.from_map(m, area=(0, 0, 1024, 1024), smooth=16)
        t = lm.TerrainMesh(h, area=(0, 0, 1024, 1024))
    """

    def __init__(self, heights, origin=(0, 0), step=8):
        self.rows = [list(map(float, r)) for r in heights]  # rows[j][i] at origin + (i, j) * step
        self.origin = (float(origin[0]), float(origin[1]))
        self.step = float(step)

    @classmethod
    def from_map(cls, m, area=None, step=8, smooth=16, top=None):
        """The ground of the map (Map.ground) every step units over area,
        smoothed over about smooth units to round off the cubes' facets."""
        x0, y0, x1, y1 = area or (0, 0, m.worldsize, m.worldsize)
        cols, rows = int((x1 - x0) // step) + 1, int((y1 - y0) // step) + 1
        e = 1e-3  # sample just inside the cube whose corner this is
        grid = [[m.ground(min(x0 + i * step + e, x1 - e), min(y0 + j * step + e, y1 - e), top)
                 for i in range(cols)] for j in range(rows)]
        g = cls(grid, (x0, y0), step)
        return g.smoothed(smooth) if smooth else g

    def smoothed(self, width):
        """A copy blurred over about width units."""
        radius = max(1, int(round(width / (4.0 * self.step)))) if width > 0 else 0
        rows = [list(r) for r in self.rows]
        if radius > 0:
            for _ in range(2):
                rows = [_boxblur(r, radius) for r in rows]
                rows = [list(c) for c in zip(*[_boxblur(list(c), radius) for c in zip(*rows)])]
        return HeightGrid(rows, self.origin, self.step)

    def lowest(self):
        return min(min(r) for r in self.rows)

    def highest(self):
        return max(max(r) for r in self.rows)

    def __call__(self, x, y):
        # Catmull-Rom between samples: smooth slopes, through the samples themselves
        fx, fy = (x - self.origin[0]) / self.step, (y - self.origin[1]) / self.step
        i, j = int(math.floor(fx)), int(math.floor(fy))
        u, v = fx - i, fy - j
        rows, ncols = self.rows, len(self.rows[0])
        nrows = len(rows)

        def w(t):
            t2, t3 = t * t, t * t * t
            return (-0.5 * t3 + t2 - 0.5 * t, 1.5 * t3 - 2.5 * t2 + 1, -1.5 * t3 + 2 * t2 + 0.5 * t, 0.5 * t3 - 0.5 * t2)

        wu, wv = w(u), w(v)
        z = 0.0
        for b in range(4):
            r = rows[min(max(j + b - 1, 0), nrows - 1)]
            line = 0.0
            for a in range(4):
                line += wu[a] * r[min(max(i + a - 1, 0), ncols - 1)]
            z += wv[b] * line
        return z


def _boxblur(vals, radius):
    """Average over 2 * radius + 1 neighbours, repeating the ends."""
    n = len(vals)
    out = [0.0] * n
    width = 2 * radius + 1
    acc = sum(vals[min(max(i, 0), n - 1)] for i in range(-radius, radius + 1))
    for i in range(n):
        out[i] = acc / width
        acc += vals[min(i + radius + 1, n - 1)] - vals[max(i - radius, 0)]
    return out


def write_png(path, width, height, rows):
    """Write an RGBA PNG from rows of width * 4 bytes, top row first."""
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
    raw = b"".join(b"\0" + bytes(r) for r in rows)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")
        f.write(chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)))
        f.write(chunk(b"IDAT", zlib.compress(raw, 9)))
        f.write(chunk(b"IEND", b""))


def mapmodel_cfg(models, first=0):
    """The mmodel lines for a map's -art.cfg, after its mapmodelreset, so
    that model number first + i is models[i]."""
    return "".join('mmodel "%s" // %d\n' % (name, first + i) for i, (name, _, _) in enumerate(models))


def levels_from(height, lo, cells, step=8, size=16):
    """Sample height(x, y) (world units) at the corners of a grid of cells
    and turn it into whole levels of step units above lo[2], for
    level_terrain(). cells is (number of cells along x, along y)."""
    x0, y0, z0 = lo
    return [[int(round((height(x0 + i * size, y0 + j * size) - z0) / float(step)))
             for j in range(cells[1] + 1)] for i in range(cells[0] + 1)]


def limit_slopes(levels, lower=True):
    """Make touching corners (diagonals included) differ by one level at
    most, in place, as Populous does when you raise land. With lower, peaks
    come down to their neighbours; otherwise valleys come up."""
    nx, ny = len(levels), len(levels[0])
    changed = True
    while changed:
        changed = False
        for i in range(nx):
            for j in range(ny):
                near = [levels[a][b] for a in (i - 1, i, i + 1) for b in (j - 1, j, j + 1)
                        if 0 <= a < nx and 0 <= b < ny and (a, b) != (i, j)]
                v = levels[i][j]
                v2 = min(v, min(near) + 1) if lower else max(v, max(near) - 1)
                if v2 != v:
                    levels[i][j] = v2
                    changed = True
    return levels


def _expand_tex(tex):
    if isinstance(tex, int):
        return [tex] * 6
    tex = list(tex)
    if len(tex) == 2:
        side, top = tex
        return [side, side, side, side, side, top]
    if len(tex) == 3:
        side, top, bottom = tex
        return [side, side, side, side, bottom, top]
    if len(tex) == 6:
        return tex
    raise MapError("tex must be one slot, (sides, top), (sides, top, bottom) or six slots")

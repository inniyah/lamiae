# Tools

## lamiaemap.py: maps from Python

Read, edit and write Lamiae maps (`.ogz`) from Python 3, with no other
dependencies. Useful for generating levels, editing many maps at once, or
converting from other formats.

```python
import math, sys; sys.path.insert(0, "tools")
import lamiaemap as lm

m = lm.Map.new(1024)                                     # or lm.Map.load("x.ogz")
m.fill((0, 0, 0), (1024, 1024, 128), tex=2)              # solid box, slot 2 everywhere
m.fill((160, 448, 128), (192, 576, 144), tex=(3, 5))     # sides slot 3, top slot 5
m.carve((320, 0, 96), (384, 1024, 128))                  # empty box
m.set_material((320, 0, 96), (384, 1024, 112), lm.MAT_WATER)
m.set_texture((0, 0, 112), (1024, 1024, 128), 4, faces=["+z"])
m.ramp((160, 448, 128), (256, 576, 176), "+x", tex=3)    # top rises from z 128 to 176
m.heightfield((0, 0, 96), (1024, 1024, 256),             # terrain from a function
              lambda x, y: 160 + 40 * math.sin(x / 95.0), tex=(4, 2))
m.shape((0, 0, 128), 16, [8, 8, 0, 0])                   # one cube, top corners in eighths
lv = lm.levels_from(height, (0, 0, 96), (64, 64), step=8) # terrain by levels, no steps:
lm.limit_slopes(lv)                                      # neighbours one level apart at most
m.level_terrain((0, 0, 96), lv, step=8, tex=(4, 2))
m.optimize()                                             # merge identical cubes

m.add_entity("playerstart", (96, 512, 128), [270])
m.add_entity("item", (312, 512, 176), [0, 1], name="coin")
m.vars["sunlight"] = 0xE0D0A0

for e in m.entities_of("critter"):
    print(e.name, e.pos, e.attrs)
x, y, z, size, cube = m.cube_at(100, 100, 100)

m.save("games/mygame/maps/mymap.ogz")
```

What to know:

* **Faithful.** Loading and saving gives back the same bytes, for Lamiae
  (MLAM 4) and Tesseract (TMAP 1) maps, each saved in its own format. Old
  Cube 2 maps (OCTA) are refused: load and save them in the engine first.
  A damaged map raises `MapError` rather than anything else.
* **Coordinates** are world units. Boxes go from `lo` (included) to `hi`
  (excluded). Edits split cubes as needed; they stay cheap when they follow
  the grid you work at (16, 32...), as in the editor.
* **Textures** are slot numbers, the order of `texture` lines in the map's
  `-art.cfg`. Faces are `-x +x -y +y -z +z`; `+z` is the top.
* **Slopes** work like pushing corners in the editor: `ramp`, `heightfield`
  and `shape` set the four top corners of cubes, in eighths of the cube
  (for cubes of 16, steps of 2 units).
* **Terrain has small steps** where a slope crosses from one layer of cubes
  to the next: a cube has eight corners and can't be "sloped, then flat",
  so the slope is cut at its edge. Terrain shaped in the editor has the
  same. `heightfield(..., minsize=4)` splits those cubes to make the steps
  smaller, at the price of many more cubes. A ramp is exact when it crosses
  each layer at a cube's edge: the one above rises 16 units every 32, so
  with cubes of 16 it does.
* **Terrain by levels** has no steps: `level_terrain` takes whole heights
  in levels of `step` units, and with touching corners at most one level
  apart (`limit_slopes` makes them so, lowering peaks) every slope stays
  within one layer of cubes, as in Populous. A level of 8 on cubes of 16
  gives slopes of up to 27 degrees; a level of 16, 45 degrees.
* **Deformed cubes** (slopes and corners, from here or from the editor) are
  kept, but an edit can't cut through one; `MapError` says which and where.
* **After geometry edits** the saved map leaves out merged faces and the
  precalculated visibility, which would no longer match; the engine works
  without them. In the engine, `/remip` and `/savemap` merge faces again
  (faster rendering) and `/pvs` recomputes visibility. Editing only
  entities or variables keeps everything.
* **Entities**: `type` is a number or a name from `ENTITY_TYPES` (engine and
  RPG types); `name` is the RPG definition the entity spawns.

**Smooth terrain as a mesh.** `TerrainMesh` turns a height function into
tiles of OBJ models with no steps at all, which the player walks on through
their triangles:

```python
t = lm.TerrainMesh(height, area=(0, 0, 1024, 1024), tile=256, grid=8)
t.material("textures/pk02/pk02_sand01_C.png", lambda x, y, z, slope: z < 150,
           normalmap="textures/pk02/pk02_sand01_N.png")
t.material("textures/blindabuser/ba_rock_new.png", lambda x, y, z, slope: slope > 34)
t.material("textures/blindabuser/ba_grass_new.png")         # everything else
models = t.write(".", "generated/mymap")                     # media/models/generated/mymap/...
m.add_models(models)                                         # one mapmodel entity per tile
art = "mapmodelreset\n" + lm.mapmodel_cfg(models)             # for the map's -art.cfg
```

Up to four materials. At each point the first one whose test passes (world
x, y, z and the slope in degrees) is used, and the engine blends them over
`blend` units (12 by default) where they meet. Each tile gets a small weight
map (`weights.png`, `weights=64` pixels a side) whose red, green, blue and
alpha say how much of each material goes where. Materials are matte unless
given `spec=` (percent). Model textures show their own colours as they are,
so a texture that looks right on cubes may look too bright here. The mesh
is not part of the map's cubes: in the editor it is a map model (you can
move or delete the tiles, not reshape them) and the editor's texture
blending doesn't apply to it. The minimap does show it. It costs a few
tenths of a millisecond a frame more than cubes.

Any OBJ model can blend textures the same way, with these lines in its
`obj.cfg`:

```
objlayer <mesh> <n> <texture> [<normal map>] [<shine %>]   // n from 0 to 3
objlayermap <mesh> <weights.png> <su> <sv> <ou> <ov>        // weights at texcoords * s + o
```

If one layer has a normal map, all need one.

**Building on it.** Cubes and the mesh live together: the engine draws
both and the player collides with both, so a hill may run through a wall.
To put a house of cubes on the hills, flatten the ground under it a little
below its floor (so the grass doesn't show through), then build:

```python
t.flatten((384, 256), (480, 320), 174, margin=32)       # flat at 174, back to the hills over 32
way = t.route((512, 512), (432, 336), avoid=lambda x, y, z: z < 148)  # around the water
t.path(way, width=14)
t.material("textures/blindabuser/ba_dirtstones.png",     # before the others: paths and yards
           lambda x, y, z, slope: t.near_path(x, y) or t.on_flat(x, y))
...
m.house((400, 264, 176), (64, 48), wall=3, floor=6, roof=7, base=4, door="+y")
```

`house` makes walls with a door and windows, a 45 degree roof along the
longer side, a stone base and a light inside, all of cubes the editor can
change afterwards. With `lightgroup=N` the light asks the script alias
`light_N` for its radius and colour, so `daynight.lua` (in
`config/rpg/utilities`) can turn it on at dusk: `daynight_lights(N, radius,
colour, on, off)`. It needs a grid of 8 and a shorter side that is a
multiple of 16. `t.height(x, y)` gives the ground with its flattening, for
placing things on it.

**People walking.** The engine's characters find their way along the map's
waypoints, `<map>.wpt` next to the `.ogz`. `Waypoints` writes them from
paths:

```python
way = t.route(square, door, avoid=water_or_houses)   # climbs 26 degrees at most
t.path(way, width=14)                                # cut level into the hillside
wp = lm.Waypoints()
wp.add_path(way, t.height)                           # after every path is cut
wp.save("games/platformer/maps/mymap.wpt")
```

`path()` levels the ground across a path (`grade`, 16 units to each side
by default): the engine's characters slide down anything steeper than 30
degrees, sideways too, so a path along a hillside needs it. Where paths
meet, the nearest one decides. A character is sent round places with
`r_action_patrol self "10 1" 4000 1` (location entities by tag, waiting
4 s at each); see `games/platformer/scripts/villager.cfg`.

**Trees, bushes, grass and stones.** `Props` scatters map models over the
ground by rules, keeping them clear of each other; place the big things
first:

```python
props = lm.Props(seed=7)
props.scatter(t.height, ["vini/tree", "wind/trees/green1"], spacing=30, room=22,
              where=lambda x, y, z, slope: slope < 28 and not t.near_path(x, y, extra=10))
props.scatter(t.height, ["wind/trees/grass1"], spacing=22, chance=0.45, room=6)
m.add_props(props, first=len(models))        # after the terrain tiles
art += props.mapmodel_cfg(first=len(models))
```

Trees in media/models collide only at their trunk, and grass, shrubs and
mushrooms not at all.

**Shaping by hand, smooth in the end.** The editor's heightmap mode shapes
ground of cubes by hand: E for edit mode, select an area, H, and the mouse
wheel raises and lowers it (hold 9 and turn the wheel for another brush).
Its cubes have the same facets as `heightfield`, so turn the result into a
mesh: save it (`/savemap sculpt`) and run

```sh
python3 tools/examples/sculpt_to_mesh.py games/platformer/maps/sculpt.ogz
```

which writes `sculptmesh` next to it: the same ground, rounded off and
smooth, with grass, rock and sand, its water, entities and settings, and
without the cubes of the ground. The shaped map stays as it was, to change
and convert again. In your own scripts, `m.ground(x, y)` is the height of
the surface at a point, `HeightGrid.from_map(m, smooth=16)` a height
function for `TerrainMesh` from it, and `m.water_level()` the top of the
water.

**Seeing changes at once.** In the engine, `/mapwatch 1` reloads the current
map whenever its file changes, keeping where you stand and look (and edit
mode); `/reloadmap` does it once. Run your script, look at the result,
change the script, run it again. The game starts the map afresh on each
reload, so new entities appear (and map scripts run their "load" again).

Examples:

* `games/platformer/maps/side.py` builds the platformer demo level.
* `examples/village_tower.py` edits an existing map: a tower and an apple
  next to where the player starts in the village.
* `examples/hills.py` makes rolling hills with a lake from a height
  function; `examples/levels.py` makes the same hills by levels, without
  steps; `examples/hills_mesh.py` makes them as a smooth mesh (see below),
  with grass on the flat, rock on the slopes and sand by the water.
* `examples/village_hills.py` puts six houses on those hills, on
  flattened ground, with dirt paths from a square that go around the lakes
  and the houses, a villager for each house that walks to the square
  and back, and groves, pines, bushes, grass and stones around. Try it
  with `/profile_chase`.
* `examples/sculpt_to_mesh.py` turns ground shaped in the editor into a
  smooth mesh (see above).
* `bench_terrain.sh` builds the three and prints the frame rate of each at
  the same spot.

`test_lamiaemap.py` checks that every map in `games/` (or the ones given)
comes back byte for byte, and tries the edits.

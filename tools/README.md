# Tools

## lamiaemap.py: maps from Python

Read, edit and write Lamiae maps (`.ogz`) from Python 3, with no other
dependencies. Useful for generating levels, editing many maps at once, or
converting from other formats.

```python
import sys; sys.path.insert(0, "tools")
import lamiaemap as lm

m = lm.Map.new(1024)                                     # or lm.Map.load("x.ogz")
m.fill((0, 0, 0), (1024, 1024, 128), tex=2)              # solid box, slot 2 everywhere
m.fill((160, 448, 128), (192, 576, 144), tex=(3, 5))     # sides slot 3, top slot 5
m.carve((320, 0, 96), (384, 1024, 128))                  # empty box
m.set_material((320, 0, 96), (384, 1024, 112), lm.MAT_WATER)
m.set_texture((0, 0, 112), (1024, 1024, 128), 4, faces=["+z"])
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
* **Deformed cubes** (slopes and corners shaped in the editor) are kept, but
  an edit can't cut through one; `MapError` says which and where.
* **After geometry edits** the saved map leaves out merged faces and the
  precalculated visibility, which would no longer match; the engine works
  without them. In the engine, `/remip` and `/savemap` merge faces again
  (faster rendering) and `/pvs` recomputes visibility. Editing only
  entities or variables keeps everything.
* **Entities**: `type` is a number or a name from `ENTITY_TYPES` (engine and
  RPG types); `name` is the RPG definition the entity spawns.

Examples:

* `games/platformer/maps/side.py` builds the platformer demo level.
* `examples/village_tower.py` edits an existing map: a tower and an apple
  next to where the player starts in the village.

`test_lamiaemap.py` checks that every map in `games/` (or the ones given)
comes back byte for byte, and tries the edits.

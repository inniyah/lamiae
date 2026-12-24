-- The village on the hills (tools/examples/village_hills.py): a day of ten
-- minutes goes by, from eight in the morning. See daynight.lua in
-- config/rpg/utilities; luacall daynight_set 19 jumps to the evening.

local e = engine

e.r_mapscript_signal("load", handler(function()
	daynight_start(600000, 8)
end))

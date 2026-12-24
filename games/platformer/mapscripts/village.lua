-- The village on the hills (tools/examples/village_hills.py): a day of ten
-- minutes goes by, from eight in the morning, and the lights of the houses
-- (light group 1) are on from half past six in the evening until half past
-- six in the morning. See daynight.lua in config/rpg/utilities;
-- luacall daynight_set 19 jumps to the evening.

local e = engine

e.r_mapscript_signal("load", handler(function()
	daynight_lights(1, 96, 0xFFC070, 18.5, 6.5)
	daynight_start(600000, 8)
end))

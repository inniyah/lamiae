-- Rules of the demo level, written in Lua on top of the game rules
-- (src/rpggame/rpgrules.cpp): collect every coin before the clock runs out.
-- Falling into the water costs a life and sends you back to the last
-- checkpoint you touched; with no lives or no time left the game is lost.
-- The rules are this level's: away from it (in the village, say) its clock
-- stops, the water doesn't count and the hud doesn't show them.
--
-- Every CubeScript command is reachable through the engine table, so the
-- game rules and the RPG commands (r_*) are called like Lua functions.
-- handler(f) turns a Lua function into the CubeScript code that runs it,
-- which is what the RPG expects for a signal.

local e = engine

e.r_mapscript_signal("load", handler(function()
	e.r_counter_new("coins", 0, 0, 7)
	e.r_counter_new("lives", 3, 0, 3)
	e.r_clock_new("time", 120000, -1)
	e.r_objective_new("coins", "Collect the 7 coins")
	e.r_objective_new("time", "Before the clock runs out")
	e.r_objective_new("lives", "Without losing every life")

	-- while the game is on, check every 200 ms whether the player fell in;
	-- saved games keep the timer as text, so it calls a named function
	e.r_timer("water", 200, "luacall side_water", "")
end))

-- leaving the level stops its clock, which also hides the rules (hud_rules.cfg)
e.r_mapscript_signal("leave", handler(function()
	if e.r_clock_exists("time") ~= 0 then e.r_clock_pause("time", 1) end
end))

e.r_mapscript_signal("enter", handler(function()
	if e.r_clock_exists("time") ~= 0 then e.r_clock_pause("time", 0) end
end))

function side_water()
	if e.r_gamestate() ~= 0 then return false end -- stops the timer
	if e.r_clock_paused("time") ~= 0 then return true end -- not on this level
	local z = tonumber(e.at(e.r_get_pos("player"), 2))
	if z < 125 then
		e.r_counter_add("lives", -1)
		if e.r_counter_get("lives") > 0 then
			e.hudline("Splash! Back to the last checkpoint.")
			e.r_checkpoint_return()
		end
	end
	return true
end

e.r_mapscript_signal("counter_coins_max", handler(function()
	for _, name in ipairs({ "coins", "time", "lives" }) do e.r_objective_set(name, 1) end
	e.r_win()
end))

e.r_mapscript_signal("clock_time_done", handler(function()
	e.r_objective_set("time", 2)
	e.r_lose()
end))

e.r_mapscript_signal("counter_lives_min", handler(function()
	e.r_objective_set("lives", 2)
	e.r_lose()
end))

e.r_mapscript_signal("win", handler(function()
	e.hudline("\f0You got every coin with " .. e.r_clock_text("time") .. " to spare!")
end))

e.r_mapscript_signal("lose", handler(function()
	e.hudline("\f3Game over. Type /newgame platformer to try again.")
end))

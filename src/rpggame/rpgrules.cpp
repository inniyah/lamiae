#include "rpggame.h"

// Game rules: the vocabulary a game package uses to say what the player is
// after and how a game is won or lost, without writing it from scratch.
//
//  counters    named whole numbers (coins, points, lives) with optional
//              limits; changing one sends "counter_<name>_changed", and
//              reaching a limit "counter_<name>_max" or "counter_<name>_min"
//  clocks      named times that count up or down and can be paused; a clock
//              counting down sends "clock_<name>_done" when it reaches zero
//  objectives  a text and a state (0 pending, 1 done, 2 failed), in the
//              order they were added; changing the state sends
//              "objective_<name>_done" or "objective_<name>_failed"
//  win/lose    r_win and r_lose end the game: they stop every clock and
//              send "win" or "lose"; the package decides what follows
//
// Each kind has its own names, so a counter, a clock and an objective may
// share one. Signals go to every map, every entity on them and running
// cutscenes, as r_signal does without a receiver. Everything here is saved
// with the game. Rules are the game's, not a map's: a level whose rules
// should rest while the player is elsewhere pauses its clocks on "leave"
// and looks at r_clock_paused, or at r_mapname, the map the player is on.

namespace rules
{
	using rpgio::readstring;
	using rpgio::writestring;
	using game::queryhashpool;

	enum { OBJ_PENDING = 0, OBJ_DONE, OBJ_FAILED };

	struct counter
	{
		int value, min, max;
		bool hasmin, hasmax;
		counter() : value(0), min(0), max(0), hasmin(false), hasmax(false) {}
	};

	struct gameclock
	{
		int ms, dir; // dir: -1 counts down, 1 counts up
		bool paused;
		gameclock() : ms(0), dir(-1), paused(false) {}
	};

	struct objective
	{
		const char *name;
		char *text;
		int state;
		objective() : name(NULL), text(NULL), state(OBJ_PENDING) {}
		~objective() { delete[] text; }
	};

	enum { STATE_PLAYING = 0, STATE_WON, STATE_LOST };

	static hashtable<const char *, counter> counters;
	static hashtable<const char *, gameclock> clocks;
	static vector<objective *> objectives;
	static int gamestate = STATE_PLAYING;

	static void broadcast(const char *kind, const char *name = NULL, const char *suffix = NULL)
	{
		defformatstring(sig, "%s%s%s%s%s", kind, name ? "_" : "", name ? name : "", suffix ? "_" : "", suffix ? suffix : "");
		if(DEBUG_SCRIPT) DEBUGF("rules: sending signal %s", sig);
		enumerate(game::mapdata, mapinfo, map,
			map.getsignal(sig, true, NULL);
		)
		camera::getsignal(sig);
	}

	void clear()
	{
		counters.clear();
		clocks.clear();
		objectives.deletecontents();
		gamestate = STATE_PLAYING;
	}

	void update()
	{
		if(!curtime || gamestate != STATE_PLAYING) return;

		vector<const char *> done;
		enumeratekt(clocks, const char *, name, gameclock, c,
			if(c.paused) continue;
			if(c.dir < 0)
			{
				if(c.ms <= 0) continue;
				c.ms = max(0, c.ms - curtime);
				if(!c.ms) done.add(name);
			}
			else c.ms += curtime;
		)
		// signals can run scripts that change the clocks, so send them after
		loopv(done) broadcast("clock", done[i], "done");
	}

	///counters

	static counter *getcounter(const char *cmd, const char *name)
	{
		counter *c = counters.access(name);
		if(!c) ERRORF("%s: no counter named \"%s\"", cmd, name);
		return c;
	}

	static void setcounter(const char *name, counter &c, int value)
	{
		if(c.hasmin) value = max(value, c.min);
		if(c.hasmax) value = min(value, c.max);
		if(value == c.value) return;

		c.value = value;
		broadcast("counter", name, "changed");
		// look the counter up again: a script may have removed or reset it
		counter *now = counters.access(name);
		if(!now || now->value != value) return;
		if(now->hasmax && value == now->max) broadcast("counter", name, "max");
		else if(now->hasmin && value == now->min) broadcast("counter", name, "min");
	}

	ICOMMAND(r_counter_new, "siiiN", (const char *name, int *value, int *mn, int *mx, int *numargs),
		if(!*name) { ERRORF("r_counter_new: requires a name"); return; }
		counter &c = counters[queryhashpool(name)];
		c = counter();
		c.hasmin = *numargs >= 3;
		c.hasmax = *numargs >= 4;
		c.min = *mn;
		c.max = c.hasmin && c.hasmax ? max(*mx, *mn) : *mx;
		c.value = *value;
		if(c.hasmin) c.value = max(c.value, c.min);
		if(c.hasmax) c.value = min(c.value, c.max);
	)

	ICOMMAND(r_counter_get, "s", (const char *name),
		counter *c = getcounter("r_counter_get", name);
		intret(c ? c->value : 0);
	)

	ICOMMAND(r_counter_exists, "s", (const char *name), intret(counters.access(name) ? 1 : 0));

	ICOMMAND(r_counter_set, "si", (const char *name, int *value),
		counter *c = getcounter("r_counter_set", name);
		if(c) setcounter(queryhashpool(name), *c, *value);
	)

	ICOMMAND(r_counter_add, "si", (const char *name, int *delta),
		counter *c = getcounter("r_counter_add", name);
		if(c) setcounter(queryhashpool(name), *c, c->value + *delta);
	)

	ICOMMAND(r_counter_max, "s", (const char *name),
		counter *c = getcounter("r_counter_max", name);
		intret(c && c->hasmax ? c->max : 0);
	)

	ICOMMAND(r_counter_remove, "s", (const char *name), counters.remove(name));

	///clocks

	static gameclock *getclock(const char *cmd, const char *name)
	{
		gameclock *c = clocks.access(name);
		if(!c) ERRORF("%s: no clock named \"%s\"", cmd, name);
		return c;
	}

	// dir: -1 counts down from ms to zero, anything else counts up from ms
	ICOMMAND(r_clock_new, "sii", (const char *name, int *ms, int *dir),
		if(!*name) { ERRORF("r_clock_new: requires a name"); return; }
		gameclock &c = clocks[queryhashpool(name)];
		c = gameclock();
		c.ms = max(0, *ms);
		c.dir = *dir < 0 ? -1 : 1;
	)

	ICOMMAND(r_clock_get, "s", (const char *name),
		gameclock *c = getclock("r_clock_get", name);
		intret(c ? c->ms : 0);
	)

	ICOMMAND(r_clock_set, "si", (const char *name, int *ms),
		gameclock *c = getclock("r_clock_set", name);
		if(c) c->ms = max(0, *ms);
	)

	ICOMMAND(r_clock_pause, "si", (const char *name, int *on),
		gameclock *c = getclock("r_clock_pause", name);
		if(c) c->paused = *on != 0;
	)

	ICOMMAND(r_clock_paused, "s", (const char *name),
		gameclock *c = getclock("r_clock_paused", name);
		intret(c && c->paused ? 1 : 0);
	)

	// minutes and seconds, rounded up while counting down so that 0:00 means done
	ICOMMAND(r_clock_text, "s", (const char *name),
		gameclock *c = getclock("r_clock_text", name);
		int ms = c ? c->ms : 0;
		int s = c && c->dir < 0 ? (ms + 999) / 1000 : ms / 1000;
		defformatstring(text, "%d:%02d", s / 60, s % 60);
		result(text);
	)

	ICOMMAND(r_clock_exists, "s", (const char *name), intret(clocks.access(name) ? 1 : 0));
	ICOMMAND(r_clock_remove, "s", (const char *name), clocks.remove(name));

	///objectives

	static objective *findobjective(const char *name)
	{
		loopv(objectives) if(!strcmp(objectives[i]->name, name)) return objectives[i];
		return NULL;
	}

	static objective *getobjective(const char *cmd, const char *name)
	{
		objective *o = findobjective(name);
		if(!o) ERRORF("%s: no objective named \"%s\"", cmd, name);
		return o;
	}

	ICOMMAND(r_objective_new, "ss", (const char *name, const char *text),
		if(!*name) { ERRORF("r_objective_new: requires a name"); return; }
		objective *o = findobjective(name);
		if(!o)
		{
			o = objectives.add(new objective());
			o->name = queryhashpool(name);
		}
		delete[] o->text;
		o->text = newstring(text);
		o->state = OBJ_PENDING;
	)

	ICOMMAND(r_objective_set, "si", (const char *name, int *state),
		objective *o = getobjective("r_objective_set", name);
		if(!o) return;
		int s = clamp(*state, int(OBJ_PENDING), int(OBJ_FAILED));
		if(s == o->state) return;
		o->state = s;
		if(s == OBJ_DONE) broadcast("objective", o->name, "done");
		else if(s == OBJ_FAILED) broadcast("objective", o->name, "failed");
	)

	ICOMMAND(r_objective_get, "s", (const char *name),
		objective *o = getobjective("r_objective_get", name);
		intret(o ? o->state : OBJ_PENDING);
	)

	ICOMMAND(r_objective_text, "s", (const char *name),
		objective *o = getobjective("r_objective_text", name);
		result(o && o->text ? o->text : "");
	)

	// the names of every objective, in the order they were added
	ICOMMAND(r_objectives, "", (),
		vector<char> buf;
		loopv(objectives)
		{
			if(i) buf.add(' ');
			const char *q = escapestring(objectives[i]->name);
			buf.put(q, strlen(q));
		}
		buf.add('\0');
		result(buf.getbuf());
	)

	ICOMMAND(r_objective_remove, "s", (const char *name),
		loopv(objectives) if(!strcmp(objectives[i]->name, name)) { delete objectives.remove(i); break; }
	)

	///end of the game

	static void endgame(int state, const char *sig)
	{
		if(gamestate != STATE_PLAYING) return;
		gamestate = state;
		broadcast(sig);
	}

	ICOMMAND(r_win, "", (), endgame(STATE_WON, "win"));
	ICOMMAND(r_lose, "", (), endgame(STATE_LOST, "lose"));
	// r_mapname: the name of the map the player is on
	ICOMMAND(r_mapname, "", (), result(game::curmap ? game::curmap->name : ""));

	ICOMMAND(r_gamestate, "", (), intret(gamestate));
	// let the clocks run again after a win or a loss, for packages that carry on
	ICOMMAND(r_gamestate_reset, "", (), gamestate = STATE_PLAYING);

	///saving

	void write(stream *f)
	{
		f->putlil<int>(counters.length());
		enumeratekt(counters, const char *, name, counter, c,
			writestring(f, name);
			f->putlil<int>(c.value);
			f->putlil<int>(c.min);
			f->putlil<int>(c.max);
			f->putchar((c.hasmin ? 1 : 0) | (c.hasmax ? 2 : 0));
		)

		f->putlil<int>(clocks.length());
		enumeratekt(clocks, const char *, name, gameclock, c,
			writestring(f, name);
			f->putlil<int>(c.ms);
			f->putchar(c.dir < 0 ? 0 : 1);
			f->putchar(c.paused ? 1 : 0);
		)

		f->putlil<int>(objectives.length());
		loopv(objectives)
		{
			writestring(f, objectives[i]->name);
			writestring(f, objectives[i]->text);
			f->putchar(objectives[i]->state);
		}

		f->putchar(gamestate);
	}

	bool read(stream *f)
	{
		clear();

		int n = f->getlil<int>();
		if(n < 0 || n > 0x10000) return false;
		loopi(n)
		{
			const char *name = readstring(f);
			if(!name) return false;
			counter &c = counters[queryhashpool(name)];
			delete[] name;
			c.value = f->getlil<int>();
			c.min = f->getlil<int>();
			c.max = f->getlil<int>();
			int flags = f->getchar();
			c.hasmin = (flags & 1) != 0;
			c.hasmax = (flags & 2) != 0;
		}

		n = f->getlil<int>();
		if(n < 0 || n > 0x10000) return false;
		loopi(n)
		{
			const char *name = readstring(f);
			if(!name) return false;
			gameclock &c = clocks[queryhashpool(name)];
			delete[] name;
			c.ms = max(0, f->getlil<int>());
			c.dir = f->getchar() ? 1 : -1;
			c.paused = f->getchar() != 0;
		}

		n = f->getlil<int>();
		if(n < 0 || n > 0x10000) return false;
		loopi(n)
		{
			const char *name = readstring(f);
			if(!name) return false;
			objective *o = objectives.add(new objective());
			o->name = queryhashpool(name);
			delete[] name;
			o->text = (char *) readstring(f);
			o->state = clamp(f->getchar(), int(OBJ_PENDING), int(OBJ_FAILED));
		}

		gamestate = clamp(f->getchar(), int(STATE_PLAYING), int(STATE_LOST));
		return true;
	}
}

// Lua scripting, living alongside CubeScript.
//
// CubeScript stays the language of the console, settings, binds, menus and
// shaders; Lua is meant for game logic. The two talk both ways:
//
// From Lua, the table "engine" reaches every CubeScript identifier:
//     engine.fov             reads a variable
//     engine.fov = 90        sets it, with the usual limits and checks
//     engine.echo("hi")      calls a command or an alias with arguments,
//                            returning its result (number, string or nil)
//     engine.run("fov 90")   runs CubeScript code and returns its result
//     engine.get("name")     the value of an alias, as a string
//     engine.myalias = "x"   defines an alias (for any name that is not a
//                            variable)
//
// From CubeScript:
//     lua "code"             runs Lua code; its first result is returned
//     luafile path           runs a Lua file, found like any other file
//     luacall name args...   calls a global Lua function; arguments that
//                            are whole numbers arrive as numbers
//
// Lua's file, operating system and module libraries are left out: game
// packages and maps carry scripts, and those must not reach the rest of the
// computer. Files are read through luafile, which goes through the engine's
// own search paths. print() goes to the console.

#include "engine.h"

extern "C" {
#include <lua.h>
#include <lualib.h>
#include <lauxlib.h>
}

static lua_State *lstate = NULL;

static const int MAXLUAARGS = 24; // CubeScript passes at most 25 arguments

static void pushtagval(lua_State *L, const tagval &v)
{
    switch(v.type)
    {
        case VAL_INT: lua_pushinteger(L, v.i); break;
        case VAL_FLOAT: lua_pushnumber(L, v.f); break;
        case VAL_STR: case VAL_CSTR: case VAL_MACRO: lua_pushstring(L, v.getstr()); break;
        default: lua_pushnil(L); break;
    }
}

// turns the Lua value at idx into a CubeScript argument; strings are copied
// because CubeScript frees its arguments after a call
static bool totagval(lua_State *L, int idx, tagval &v)
{
    switch(lua_type(L, idx))
    {
        case LUA_TNUMBER:
            if(lua_isinteger(L, idx))
            {
                lua_Integer i = lua_tointeger(L, idx);
                if(i >= INT_MIN && i <= INT_MAX) { v.setint(int(i)); return true; }
            }
            v.setfloat(float(lua_tonumber(L, idx)));
            return true;
        case LUA_TBOOLEAN: v.setint(lua_toboolean(L, idx) ? 1 : 0); return true;
        case LUA_TSTRING: v.setstr(newstring(lua_tostring(L, idx))); return true;
        case LUA_TNIL: case LUA_TNONE: v.setstr(newstring("")); return true;
        default: return false;
    }
}

// calls the identifier in upvalue 1 with the Lua arguments
static int callident(lua_State *L)
{
    ident *id = (ident *) lua_touserdata(L, lua_upvalueindex(1));
    int n = lua_gettop(L);
    if(n > MAXLUAARGS) return luaL_error(L, "%s: too many arguments (%d, at most %d)", id->name, n, MAXLUAARGS);

    tagval args[MAXLUAARGS];
    loopi(n) if(!totagval(L, i + 1, args[i]))
    {
        loopj(i) args[j].cleanup();
        return luaL_error(L, "%s: argument %d is a %s, which CubeScript cannot take", id->name, i + 1, luaL_typename(L, i + 1));
    }

    tagval result;
    executeret(id, args, n, false, result); // frees the arguments
    pushtagval(L, result);
    result.cleanup();
    return 1;
}

// engine.name
static int engine_index(lua_State *L)
{
    const char *name = luaL_checkstring(L, 2);
    ident *id = getident(name);
    if(!id) { lua_pushnil(L); return 1; }
    switch(id->type)
    {
        case ID_VAR: lua_pushinteger(L, *id->storage.i); break;
        case ID_FVAR: lua_pushnumber(L, *id->storage.f); break;
        case ID_SVAR: lua_pushstring(L, *id->storage.s); break;
        case ID_COMMAND: case ID_ALIAS:
            lua_pushlightuserdata(L, id);
            lua_pushcclosure(L, callident, 1);
            break;
        default: lua_pushnil(L); break;
    }
    return 1;
}

// engine.name = value
static int engine_newindex(lua_State *L)
{
    const char *name = luaL_checkstring(L, 2);
    ident *id = getident(name);
    if(id) switch(id->type)
    {
        case ID_VAR: setvarchecked(id, int(luaL_checknumber(L, 3))); return 0;
        case ID_FVAR: setfvarchecked(id, float(luaL_checknumber(L, 3))); return 0;
        case ID_SVAR: setsvarchecked(id, luaL_checkstring(L, 3)); return 0;
        case ID_COMMAND: return luaL_error(L, "%s is a command, not a variable", name);
        default: break;
    }
    tagval v;
    if(!totagval(L, 3, v)) return luaL_error(L, "%s: a %s cannot be stored in CubeScript", name, luaL_typename(L, 3));
    alias(name, v);
    return 0;
}

static int engine_run(lua_State *L)
{
    const char *code = luaL_checkstring(L, 1);
    tagval result;
    executeret(code, result);
    pushtagval(L, result);
    result.cleanup();
    return 1;
}

static int engine_get(lua_State *L)
{
    const char *name = luaL_checkstring(L, 1);
    ident *id = getident(name);
    if(!id) { lua_pushnil(L); return 1; }
    switch(id->type)
    {
        case ID_VAR: lua_pushinteger(L, *id->storage.i); break;
        case ID_FVAR: lua_pushnumber(L, *id->storage.f); break;
        case ID_SVAR: lua_pushstring(L, *id->storage.s); break;
        case ID_ALIAS: lua_pushstring(L, getalias(name)); break;
        default: lua_pushnil(L); break;
    }
    return 1;
}

static int luaprint(lua_State *L)
{
    int n = lua_gettop(L); // before the buffer, which may take a stack slot
    luaL_Buffer b;
    luaL_buffinit(L, &b);
    for(int i = 1; i <= n; i++)
    {
        if(i > 1) luaL_addchar(&b, '\t');
        luaL_tolstring(L, i, NULL);
        luaL_addvalue(&b);
    }
    luaL_pushresult(&b);
    conoutf("%s", lua_tostring(L, -1));
    return 0;
}

static int traceback(lua_State *L)
{
    const char *msg = lua_tostring(L, 1);
    luaL_traceback(L, L, msg ? msg : "(error object is not a string)", 1);
    return 1;
}

// helpers for game packages, written in Lua itself
static const char *prelude =
    "local handlers = {}\n"
    "-- runs a function registered by handler(); CubeScript calls it as\n"
    "-- \"luacall __handler <id>\"\n"
    "function __handler(id, ...) local f = handlers[tonumber(id)] if f then return f(...) end end\n"
    "-- registers a Lua function and returns the CubeScript code that calls it;\n"
    "-- the numbers follow the order of registration, so register at load time\n"
    "function handler(f) handlers[#handlers + 1] = f return 'luacall __handler ' .. #handlers end\n";

static void initlua()
{
    lstate = luaL_newstate();
    lua_State *L = lstate;
    if(!L) fatal("could not create the Lua state");

    static const luaL_Reg libs[] =
    {
        { LUA_GNAME, luaopen_base },
        { LUA_COLIBNAME, luaopen_coroutine },
        { LUA_TABLIBNAME, luaopen_table },
        { LUA_STRLIBNAME, luaopen_string },
        { LUA_MATHLIBNAME, luaopen_math },
        { LUA_UTF8LIBNAME, luaopen_utf8 },
        { NULL, NULL }
    };
    for(const luaL_Reg *lib = libs; lib->func; lib++)
    {
        luaL_requiref(L, lib->name, lib->func, 1);
        lua_pop(L, 1);
    }
    // these read files straight from disk, past the engine's search paths
    lua_pushnil(L); lua_setglobal(L, "dofile");
    lua_pushnil(L); lua_setglobal(L, "loadfile");
    lua_pushcfunction(L, luaprint); lua_setglobal(L, "print");

    lua_newtable(L);
    lua_pushcfunction(L, engine_run); lua_setfield(L, -2, "run");
    lua_pushcfunction(L, engine_get); lua_setfield(L, -2, "get");
    lua_newtable(L);
    lua_pushcfunction(L, engine_index); lua_setfield(L, -2, "__index");
    lua_pushcfunction(L, engine_newindex); lua_setfield(L, -2, "__newindex");
    lua_setmetatable(L, -2);
    lua_setglobal(L, "engine");

    if(luaL_dostring(L, prelude)) fatal("Lua prelude: %s", lua_tostring(L, -1));
}

static lua_State *getlua()
{
    if(!lstate) initlua();
    return lstate;
}

// hands the value on top of the stack back to CubeScript and pops it
static void returnvalue(lua_State *L)
{
    switch(lua_type(L, -1))
    {
        case LUA_TNUMBER:
            if(lua_isinteger(L, -1)) intret(int(lua_tointeger(L, -1)));
            else floatret(float(lua_tonumber(L, -1)));
            break;
        case LUA_TBOOLEAN: intret(lua_toboolean(L, -1) ? 1 : 0); break;
        case LUA_TSTRING: result(lua_tostring(L, -1)); break;
        default: break;
    }
    lua_pop(L, 1);
}

// runs the chunk or function just below its nargs arguments, keeping one result
static bool callprotected(lua_State *L, int nargs, const char *what)
{
    int base = lua_gettop(L) - nargs;
    lua_pushcfunction(L, traceback);
    lua_insert(L, base);
    int err = lua_pcall(L, nargs, 1, base);
    lua_remove(L, base);
    if(err)
    {
        conoutf(CON_ERROR, "Lua error in %s: %s", what, lua_tostring(L, -1));
        lua_pop(L, 1);
        return false;
    }
    return true;
}

static void runlua(const char *code, size_t len, const char *chunkname)
{
    lua_State *L = getlua();
    if(luaL_loadbuffer(L, code, len, chunkname))
    {
        conoutf(CON_ERROR, "Lua: %s", lua_tostring(L, -1));
        lua_pop(L, 1);
        return;
    }
    if(callprotected(L, 0, chunkname + 1)) returnvalue(L);
}

ICOMMAND(lua, "s", (char *code), runlua(code, strlen(code), "=lua"));

ICOMMAND(luafile, "s", (char *file),
{
    size_t len;
    char *buf = loadfile(path(file, true), &len, false);
    if(!buf) { conoutf(CON_ERROR, "could not read Lua file \"%s\"", file); return; }
    defformatstring(chunkname, "@%s", file);
    runlua(buf, len, chunkname);
    delete[] buf;
});

// CubeScript hands "V" commands every argument, the function name included
ICOMMAND(luacall, "V", (tagval *args, int numargs),
{
    if(numargs < 1) { conoutf(CON_ERROR, "luacall: requires the name of a Lua function"); return; }
    lua_State *L = getlua();
    const char *name = args[0].getstr();
    if(lua_getglobal(L, name) != LUA_TFUNCTION)
    {
        lua_pop(L, 1);
        conoutf(CON_ERROR, "luacall: no Lua function named \"%s\"", name);
        return;
    }
    // CubeScript passes most words as strings: hand Lua a number when the
    // whole word is one, so that comparisons such as x == 5 work
    for(int i = 1; i < numargs; i++)
    {
        if(args[i].type == VAL_STR || args[i].type == VAL_CSTR || args[i].type == VAL_MACRO)
        {
            const char *s = args[i].getstr();
            if(*s && lua_stringtonumber(L, s)) continue;
        }
        pushtagval(L, args[i]);
    }
    if(callprotected(L, numargs - 1, name)) returnvalue(L);
});

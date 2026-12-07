#include "rpggame.h"

void rpgcontainer::update()
{
	magelock = 0; // IT'S MAGIC!
}

const char *rpgcontainer::getmdl() const
{
	if(temp.mdloverride) return temp.mdloverride;
	if(mdl && mdl[0]) return mdl;
	return DEFAULTMODEL;
}

void rpgcontainer::render(int flags)
{
	vec4 col(colour, temp.alpha);
	rendermodel(getmdl(), ANIM_MAPMODEL|ANIM_LOOP, vec(o).sub(vec(0, 0, eyeheight)), yaw, pitch, roll, flags | MDL_CULL_DIST | MDL_CULL_OCCLUDED, NULL, NULL, 0, 0, getscale(), col);
}

void rpgcontainer::hit(rpgent *attacker, use_weapon *weapon, use_weapon *ammo, float mul, int flags, vec dir)
{
	loopv(weapon->effects)
	{
		seffects.add(new victimeffect(attacker, weapon->effects[i], weapon->chargeflags, mul));
	}

	if(ammo) loopv(ammo->effects)
	{
		seffects.add(new victimeffect(attacker, ammo->effects[i], weapon->chargeflags, mul));
	}

	getsignal("hit", false, attacker);
}

void rpgcontainer::init(const char *base)
{
	game::loadingrpgcontainer = this;
	rpgscript::config->setref(this, true);

	defformatstring(file, "%s/%s.cfg", game::datapath("containers"), base);
	rpgexecfile(file);

	game::loadingrpgcontainer = NULL;
	rpgscript::config->setnull(true);
}

bool rpgcontainer::validate()
{
	if(!script)
	{
		ERRORF("Container %p uses invalid script - trying fallback: null", this);
		script = DEFAULTSCR;

		if(!script) return false;
	}

	return true;
}

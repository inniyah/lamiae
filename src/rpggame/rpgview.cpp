#include "rpggame.h"

// Camera and movement profiles.
//
// The engine on its own gives a first or third person view where the mouse
// turns the player and the keys move relative to where the player looks.
// These profiles let a game package pick something else without new code:
// a camera that follows the player from a fixed angle (side, top-down,
// isometric, chase) and movement that goes where the keys point on screen,
// optionally locked to a vertical plane for side-scrolling platformers.
//
// Everything is plain variables, so packages, map scripts and the console
// can change them at any time; config/rpg/profiles.cfg has ready presets.

extern float jumpvel;

namespace view
{
	static void resetstate();

	// Camera profiles
	//   0: engine camera, first or third person (see thirdperson)
	//   1: follow camera, looking at the player from a fixed direction
	VARF(camprofile, 0, 0, 1, resetstate());
	FVARF(camyaw, -360, 0, 360, resetstate());
	FVAR(campitch, -90, -10, 90);
	FVAR(camdist, 0, 64, 4096);        // distance from the point it looks at
	FVAR(camheight, -1024, 0, 1024);   // that point is this far above the player's eyes
	VAR(camsmooth, 0, 100, 10000);     // milliseconds to cover most of the way to the player; 0 snaps
	VAR(camcollide, 0, 0, 1);          // pull the camera in front of walls
	FVAR(camturnspeed, 0, 0, 10);      // mouse turns the follow camera around the player; 0 keeps it fixed

	// Movement profiles
	//   0: free; the mouse turns the player and keys move relative to the view
	//   1: screen; keys move relative to the follow camera and the player turns to face where it goes
	//   2: plane; like 1, but only left and right, locked to the vertical plane facing the camera
	// 1 and 2 need the follow camera; with the engine camera they behave as 0.
	VARF(moveprofile, 0, 0, 2, resetstate());
	VAR(airjumps, 0, 0, 100);          // extra jumps allowed before landing again

	static bool planeset = false, camset = false;
	static float planeoffset = 0;
	static vec camfocus(0, 0, 0);
	static int jumpsused = 0;

	static void resetstate()
	{
		planeset = camset = false;
		jumpsused = 0;
	}

	void reset()
	{
		resetstate();
	}

	void defaults()
	{
		camprofile = 0;
		camyaw = 0;
		campitch = -10;
		camdist = 64;
		camheight = 0;
		camsmooth = 100;
		camcollide = 0;
		camturnspeed = 0;
		moveprofile = 0;
		airjumps = 0;
		resetstate();
	}

	// lock the plane to wherever the player is now
	ICOMMAND(moveplane, "", (), planeset = false);

	static bool active()
	{
		return !editmode && !camera::cutscene;
	}

	static int effectivemove()
	{
		return camprofile == 1 ? moveprofile : 0;
	}

	static vec planenormal()
	{
		return vec(camyaw * RAD, 0.0f);
	}

	bool mousemove(int &dx, int &dy, float &cursens)
	{
		if(!active() || camprofile != 1) return false;

		if(camturnspeed > 0)
		{
			camyaw += dx * cursens * camturnspeed;
			while(camyaw < -180) camyaw += 360;
			while(camyaw > 180) camyaw -= 360;
			if(effectivemove() == 2) planeset = false;
		}
		return true; // the mouse never turns the player under the follow camera
	}

	bool recomputecamera(physent *&camera1, physent &tempcamera, bool &detachedcamera)
	{
		rpgent *d = game::player1;
		if(!active() || camprofile != 1 || !d) return false;

		vec target = vec(d->o).add(vec(0, 0, camheight));
		if(!camset || camsmooth <= 0 || camfocus.dist(target) > max(camdist * 4, 256.0f))
		{
			camfocus = target;
			camset = true;
		}
		else
		{
			float t = 1 - expf(-float(curtime) / camsmooth);
			camfocus.add(vec(target).sub(camfocus).mul(t));
		}

		vec dir(camyaw * RAD, campitch * RAD);
		float dist = camdist;
		if(camcollide && dist > 0)
		{
			float hit = raycube(camfocus, vec(dir).neg(), dist, RAY_CLIPMAT|RAY_POLY);
			dist = clamp(hit - 2, 0.0f, dist);
		}

		tempcamera = *d;
		tempcamera.reset();
		tempcamera.type = ENT_CAMERA;
		tempcamera.o = vec(camfocus).sub(vec(dir).mul(dist));
		tempcamera.yaw = camyaw;
		tempcamera.pitch = campitch;
		tempcamera.roll = 0;

		camera1 = &tempcamera;
		detachedcamera = true;
		return true;
	}

	// Turn the key state into movement for the current profile. Runs before
	// the player is moved; the engine's key commands rebuild move and strafe
	// from k_up/k_down/k_left/k_right on every press and release, so
	// overwriting them here does not confuse the input handling.
	void premove(rpgent *d)
	{
		if(d != game::player1 || !active() || d->state == CS_DEAD) return;

		if(d->physstate >= PHYS_SLOPE || d->inwater) jumpsused = 0;
		else if(d->jumping && jumpsused < airjumps)
		{
			// in the air, jumping is only set by a fresh key press: the engine
			// clears it on every jump it makes and on release
			d->jumping = false;
			d->vel.z = max(d->vel.z, d->jumpvel * (::jumpvel / 200.0f));
			d->falling = vec(0, 0, 0);
			jumpsused++;
			game::physicstrigger(d, true, 1, 0);
		}

		int profile = effectivemove();
		if(!profile) return;

		int fwd = profile == 2 ? 0 : int(d->k_up) - int(d->k_down),
		    side = int(d->k_right) - int(d->k_left);

		vec forward(camyaw * RAD, 0.0f), right(-forward.y, forward.x, 0); // what strafing right does at this yaw
		vec want = vec(forward).mul(fwd).add(vec(right).mul(side));

		if(want.iszero())
		{
			d->move = d->strafe = 0;
			return;
		}

		float yaw, pitch;
		vectoyawpitch(want, yaw, pitch);
		d->yaw = yaw;
		d->pitch = 0;
		d->move = 1;
		d->strafe = 0;
	}

	// Keep the player on the plane after it moved.
	void postmove(rpgent *d)
	{
		if(d != game::player1 || !active() || effectivemove() != 2) return;

		vec n = planenormal();
		if(!planeset)
		{
			planeoffset = n.dot(d->o);
			planeset = true;
			return;
		}

		float off = n.dot(d->o) - planeoffset;
		if(fabs(off) > 1e-3f)
		{
			vec o = d->o, newpos = d->newpos;
			d->o.sub(vec(n).mul(off));
			d->newpos.sub(vec(n).mul(off));
			if(collide(d))
			{
				// physics pushed us off the plane into a spot we can't go back
				// from; stay put and try again next frame
				d->o = o;
				d->newpos = newpos;
			}
		}
		d->vel.sub(vec(n).mul(n.dot(d->vel)));
		d->falling.sub(vec(n).mul(n.dot(d->falling)));
	}
}

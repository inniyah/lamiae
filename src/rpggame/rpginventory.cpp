#include "rpggame.h"

// The inventory piece shared by characters and containers. A character
// passes its list of equipped items: an equipped item has been taken out of
// its stack (its quantity there went down by one) but still counts as
// carried, can still be dropped and still weighs.

item *inventory::add(item *it)
{
	vector<item *> &inv = stack(it->base);

	loopv(inv)
	{
		if(inv[i]->compare(it))
		{
			inv[i]->quantity += it->quantity;
			return inv[i];
		}
	}

	item *newit = inv.add(new item());
	it->transfer(*newit);
	return newit;
}

item *inventory::add(const char *base, int q)
{
	item it;
	it.init(base);
	it.quantity = q;

	item *ret = NULL;
	if(it.validate()) ret = add(&it);

	rpgscript::replacerefs(&it, ret);
	return ret;
}

int inventory::drop(item *it, int q, bool spawn)
{
	vector<item *> &inv = stack(it->base);
	int rem = 0;
	if(inv.find(it) == -1) return 0;

	rem = min(q, it->quantity);
	it->quantity -= rem;

	if(equipped) loopv(*equipped)
	{
		if(rem >= q) break;
		if((*equipped)[i]->it == it)
		{
			rem++;
			rpgscript::removeminorrefs((*equipped)[i]);
			delete equipped->remove(i--);
		}
	}

	if(rem && spawn)
	{
		rpgitem *drop = new rpgitem();
		it->transfer(*drop);
		game::curmap->objs.add(drop);

		drop->quantity = rem;
		drop->o = vec(owner->yaw * RAD, owner->pitch * RAD).mul(owner->radius * 2).add(owner->o);
		entinmap(drop);
	}

	return rem;
}

int inventory::drop(const char *base, int q, bool spawn)
{
	base = game::hashpool.find(base, NULL);
	if(!base) return 0;

	vector<item *> &inv = stack(base);
	int rem = 0;

	loopv(inv)
		rem += min(q - rem, inv[i]->quantity);

	if(equipped) loopv(*equipped)
	{
		if(rem >= q) break;
		if((*equipped)[i]->it->base == base)
		{
			(*equipped)[i]->it->quantity++;
			rem++;
			rpgscript::removeminorrefs((*equipped)[i]);
			delete equipped->remove(i--);
		}
	}

	q = rem;

	loopv(inv)
		rem -= drop(inv[i], min(inv[i]->quantity, rem), spawn);

	return q;
}

int inventory::count(const char *base)
{
	base = game::hashpool.find(base, NULL);
	if(!base) return 0;

	vector<item *> &inv = stack(base);

	int count = 0;
	loopv(inv) count += inv[i]->quantity;
	if(equipped) loopv(*equipped) if((*equipped)[i]->it->base == base) count++;

	return count;
}

int inventory::count(item *it)
{
	vector<item *> &inv = stack(it->base);

	int count = 0;
	if(inv.find(it) >= 0) count += it->quantity;
	if(equipped) loopv(*equipped) if((*equipped)[i]->it == it) count++;

	return count;
}

float inventory::weight()
{
	float ret = 0;

	enumerate(stacks, vector<item *>, stack,
		loopvj(stack) ret += stack[j]->quantity * stack[j]->weight;
	)
	if(equipped) loopv(*equipped)
		ret += (*equipped)[i]->it->weight;

	return ret;
}

void inventory::compact(const char *base)
{
	if(!base)
	{
		enumerate(stacks, vector<item *>, itemstack,
			if(itemstack.length()) compact(itemstack[0]->base);
		)

		return;
	}

	vector<item *> &stack = *stacks.access(base);
	loopvrev(stack)
	{
		if(stack[i]->nocompact) continue;

		if(!count(stack[i]))
		{
			rpgscript::removeminorrefs(stack[i]);
			delete stack.remove(i);
			continue;
		}

		// merges an item higher in the stack into one that is lower
		// this means that even if the nocompact flag is set, we can still safely merge it downwards
		loopj(i)
		{
			if(stack[i]->compare(stack[j]))
			{
				if(DEBUG_ENT)
					DEBUGF("Found duplicate item definition, merging %p into %p", stack[i], stack[j]);

				rpgscript::replacerefs(stack[i], stack[j]);
				item *it = stack.remove(i);
				stack[j]->quantity += it->quantity;

				if(equipped) loopvk(*equipped) if((*equipped)[k]->it == it)
					(*equipped)[k]->it = stack[j];

				delete it;

				break;
			}
		}
	}
}

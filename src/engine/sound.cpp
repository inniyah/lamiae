// sound.cpp: basic positional sound using SDL3_mixer

#include "engine.h"
#include <SDL3_mixer/SDL_mixer.h>

bool nosound = true;

// SDL3_mixer has no numbered channels: each of our channels plays on its own track,
// and music has a track of its own
static MIX_Mixer *mixer = NULL;
static vector<MIX_Track *> tracks;
static MIX_Track *musictrack = NULL;

MIX_Mixer *getmixer() { return mixer; } // for movie.cpp

static inline MIX_Track *gettrack(int n) { return tracks.inrange(n) ? tracks[n] : NULL; }
static void haltchannel(int n) { if(MIX_Track *t = gettrack(n)) MIX_StopTrack(t, 0); }

// volumes are kept in SDL2_mixer's 0..MIX_MAX_VOLUME range, so the sound code and configs keep their meaning
#define MIX_MAX_VOLUME 128

struct soundsample
{
    char *name;
    MIX_Audio *chunk;

    soundsample() : name(NULL), chunk(NULL) {}
    ~soundsample() { DELETEA(name); }

    void cleanup() { if(chunk) { MIX_DestroyAudio(chunk); chunk = NULL; } }
    bool load(const char *dir, bool msg = false);
};

struct soundslot
{
    soundsample *sample;
    int volume;
};

struct soundconfig
{
    int slots, numslots;
    int maxuses;

    bool hasslot(const soundslot *p, const vector<soundslot> &v) const
    {
        return p >= v.getbuf() + slots && p < v.getbuf() + slots+numslots && slots+numslots < v.length();
    }

    int chooseslot(int flags) const
    {
        if(flags&SND_NO_ALT || numslots <= 1) return slots;
        if(flags&SND_USE_ALT) return slots + 1 + rnd(numslots - 1);
        return slots + rnd(numslots);
    }
};

struct soundchannel
{
    int id;
    bool inuse;
    vec loc;
    soundslot *slot;
    extentity *ent;
    int radius, volume, pan, flags;
    bool dirty;

    soundchannel(int id) : id(id) { reset(); }

    bool hasloc() const { return loc.x >= -1e15f; }
    void clearloc() { loc = vec(-1e16f, -1e16f, -1e16f); }

    void reset()
    {
        inuse = false;
        clearloc();
        slot = NULL;
        ent = NULL;
        radius = 0;
        volume = -1;
        pan = -1;
        flags = 0;
        dirty = false;
    }
};
vector<soundchannel> channels;
int maxchannels = 0;

soundchannel &newchannel(int n, soundslot *slot, const vec *loc = NULL, extentity *ent = NULL, int flags = 0, int radius = 0)
{
    if(ent)
    {
        loc = &ent->o;
        ent->flags |= EF_SOUND;
    }
    while(!channels.inrange(n)) channels.add(channels.length());
    soundchannel &chan = channels[n];
    chan.reset();
    chan.inuse = true;
    if(loc) chan.loc = *loc;
    chan.slot = slot;
    chan.ent = ent;
    chan.flags = 0;
    chan.radius = radius;
    return chan;
}

void freechannel(int n)
{
    if(!channels.inrange(n) || !channels[n].inuse) return;
    soundchannel &chan = channels[n];
    chan.inuse = false;
    if(chan.ent) chan.ent->flags &= ~EF_SOUND;
}

void syncchannel(soundchannel &chan)
{
    if(!chan.dirty) return;
    MIX_Track *track = gettrack(chan.id);
    if(track)
    {
        // fades are applied on top of the gain in SDL3_mixer, so the gain can always be set
        MIX_SetTrackGain(track, chan.volume/float(MIX_MAX_VOLUME));
        // same curve as SDL2_mixer's Mix_SetPanning(255-pan, pan)
        MIX_StereoGains gains = { (255-chan.pan)/255.0f, chan.pan/255.0f };
        MIX_SetTrackStereo(track, &gains);
    }
    chan.dirty = false;
}

void stopchannels()
{
    loopv(channels)
    {
        soundchannel &chan = channels[i];
        if(!chan.inuse) continue;
        haltchannel(i);
        freechannel(i);
    }
}

void setmusicvol(int musicvol);
extern int musicvol;
static int curvol = 0;
VARFP(soundvol, 0, 255, 255,
{
    if(!soundvol) { stopchannels(); setmusicvol(0); }
    else if(!curvol) setmusicvol(musicvol);
    curvol = soundvol;
});
VARFP(musicvol, 0, 60, 255, setmusicvol(soundvol ? musicvol : 0));

char *musicfile = NULL, *musicdonecmd = NULL;

MIX_Audio *music = NULL;

void setmusicvol(int musicvol)
{
    if(nosound) return;
    if(music) MIX_SetTrackGain(musictrack, musicvol/255.0f);
}

static void freemusic()
{
    if(!music) return;
    MIX_StopTrack(musictrack, 0);
    MIX_SetTrackAudio(musictrack, NULL);
    MIX_DestroyAudio(music);
    music = NULL;
}

void stopmusic()
{
    if(nosound) return;
    DELETEA(musicfile);
    DELETEA(musicdonecmd);
    freemusic();
}

// with SDL3 the default ("") picks the best driver; it also honours the SDL_AUDIO_DRIVER environment variable
bool shouldinitaudio = true;
SVARF(audiodriver, "", { shouldinitaudio = true; initwarning("sound configuration", INIT_RESET, CHANGE_SOUND); });
VARF(sound, 0, 1, 1, { shouldinitaudio = true; initwarning("sound configuration", INIT_RESET, CHANGE_SOUND); });
VARF(soundchans, 1, 32, 128, initwarning("sound configuration", INIT_RESET, CHANGE_SOUND));
VARF(soundfreq, 0, 44100, 48000, initwarning("sound configuration", INIT_RESET, CHANGE_SOUND));
VARF(soundbufferlen, 128, 1024, 4096, initwarning("sound configuration", INIT_RESET, CHANGE_SOUND));

bool initaudio()
{
    // try the configured drivers in order (SDL3 takes a comma separated list), then SDL's default;
    // the SDL_AUDIO_DRIVER environment variable overrides both
    if(audiodriver[0])
    {
        vector<char*> drivers;
        explodelist(audiodriver, drivers);
        vector<char> list;
        loopv(drivers) { if(i) list.add(','); list.put(drivers[i], strlen(drivers[i])); }
        list.add('\0');
        drivers.deletearrays();
        SDL_SetHint(SDL_HINT_AUDIO_DRIVER, list.getbuf());
        if(SDL_InitSubSystem(SDL_INIT_AUDIO)) return true;
        SDL_ResetHint(SDL_HINT_AUDIO_DRIVER);
    }
    if(SDL_InitSubSystem(SDL_INIT_AUDIO)) return true;
    conoutf(CON_ERROR, "sound init failed: %s", SDL_GetError());
    return false;
}

static void closeaudio()
{
    if(!mixer) return;
    loopv(tracks) MIX_DestroyTrack(tracks[i]);
    tracks.setsize(0);
    if(musictrack) { MIX_DestroyTrack(musictrack); musictrack = NULL; }
    MIX_DestroyMixer(mixer);
    mixer = NULL;
    MIX_Quit();
}

void initsound()
{
    if(shouldinitaudio)
    {
        shouldinitaudio = false;
        if(SDL_WasInit(SDL_INIT_AUDIO)) SDL_QuitSubSystem(SDL_INIT_AUDIO);
        if(!sound || !initaudio())
        {
            nosound = true;
            return;
        }
    }

    if(!MIX_Init())
    {
        nosound = true;
        conoutf(CON_ERROR, "sound init failed (SDL_mixer): %s", SDL_GetError());
        return;
    }
    // the buffer length is a device setting in SDL3, given as a hint before opening it
    defformatstring(frames, "%d", soundbufferlen);
    SDL_SetHint(SDL_HINT_AUDIO_DEVICE_SAMPLE_FRAMES, frames);
    SDL_AudioSpec spec;
    spec.format = SDL_AUDIO_F32;
    spec.channels = 2;
    spec.freq = soundfreq;
    mixer = MIX_CreateMixerDevice(SDL_AUDIO_DEVICE_DEFAULT_PLAYBACK, soundfreq ? &spec : NULL);
    if(!mixer)
    {
        nosound = true;
        conoutf(CON_ERROR, "sound init failed (SDL_mixer): %s", SDL_GetError());
        MIX_Quit();
        return;
    }
    loopi(soundchans)
    {
        MIX_Track *t = MIX_CreateTrack(mixer);
        if(!t) break;
        tracks.add(t);
    }
    musictrack = MIX_CreateTrack(mixer);
    if(!musictrack || tracks.empty())
    {
        nosound = true;
        conoutf(CON_ERROR, "sound init failed (SDL_mixer): %s", SDL_GetError());
        closeaudio();
        return;
    }
    maxchannels = tracks.length();
    nosound = false;
}

void musicdone()
{
    freemusic();
    DELETEA(musicfile);
    if(!musicdonecmd) return;
    char *cmd = musicdonecmd;
    musicdonecmd = NULL;
    execute(cmd);
    delete[] cmd;
}

// loads the whole file into memory still compressed (MIX_LoadAudio_IO copies it), decoding as it plays
static MIX_Audio *loadaudio(const char *name, bool predecode)
{
    MIX_Audio *a = NULL;
    stream *z = openzipfile(name, "rb");
    if(z)
    {
        SDL_IOStream *rw = z->sdlio();
        if(rw) a = MIX_LoadAudio_IO(mixer, rw, predecode, true);
        delete z;
    }
    if(!a) a = MIX_LoadAudio(mixer, findfile(name, "rb"), predecode);
    return a;
}

MIX_Audio *loadmusic(const char *name)
{
    freemusic();
    music = loadaudio(name, false);
    return music;
}

static void playmusic(bool loop)
{
    MIX_SetTrackAudio(musictrack, music);
    MIX_SetTrackGain(musictrack, musicvol/255.0f);
    SDL_PropertiesID props = SDL_CreateProperties();
    SDL_SetNumberProperty(props, MIX_PROP_PLAY_LOOPS_NUMBER, loop ? -1 : 0);
    MIX_PlayTrack(musictrack, props);
    SDL_DestroyProperties(props);
}

const char *exts[] = { "", ".ogg", ".mid", ".flac", ".wav" };

VAR(dbgmusic, 0, 0, 1);

void startmusic(char *name, char *cmd)
{
    if(nosound || !musicvol || !soundvol) { if(dbgmusic) conoutf("aborting, sound disabled"); return;}
    stopmusic();

    const char *paths[] = { "media/", "", "media/music/" };
    string sn;

    if(*name)
    {
        loopi(sizeof(paths)/sizeof(paths[0]))
        {
            loopj(sizeof(exts)/sizeof(exts[0]))
            {
                formatstring(sn, "%s%s%s", paths[i], name, exts[j]);
                if(dbgmusic) conoutf("trying path: %s", sn);
                const char *file = path(sn);
                if(loadmusic(file))
                {
                    if(dbgmusic) conoutf("File found!");
                    DELETEA(musicfile);
                    DELETEA(musicdonecmd);
                    musicfile = newstring(file);
                    if(cmd[0]) musicdonecmd = newstring(cmd);
                    playmusic(!cmd[0]);
                    intret(1);
                    return;
                }
            }
        }
        conoutf(CON_ERROR, "could not play music: %s", name);
    }
    else if(dbgmusic) conoutf("no file name provided");

    intret(0);
}

COMMANDN(music, startmusic, "ss");

static MIX_Audio *loadwav(const char *name)
{
    return loadaudio(name, true); // sound effects are short and played often: decode them once
}

bool soundsample::load(const char *dir, bool msg)
{
    if(chunk) return true;
    if(!name[0]) return false;

    static const char * const exts[] = { "", ".wav", ".ogg" };
    string filename;
    loopi(sizeof(exts)/sizeof(exts[0]))
    {
        formatstring(filename, "media/sounds/%s%s%s", dir, name, exts[i]);
        if(msg && !i) renderprogress(0, filename);
        path(filename);
        chunk = loadwav(filename);
        if(chunk) return true;
    }

    conoutf(CON_ERROR, "failed to load sample: media/sounds/%s%s", dir, name);
    return false;
}

static struct soundtype
{
    hashnameset<soundsample> samples;
    vector<soundslot> slots;
    vector<soundconfig> configs;
    const char *dir;

    soundtype(const char *dir) : dir(dir) {}

    int findsound(const char *name, int vol)
    {
        loopv(configs)
        {
            soundconfig &s = configs[i];
            loopj(s.numslots)
            {
                soundslot &c = slots[s.slots+j];
                if(!strcmp(c.sample->name, name) && (!vol || c.volume==vol)) return i;
            }
        }
        return -1;
    }

    int addslot(const char *name, int vol)
    {
        soundsample *s = samples.access(name);
        if(!s)
        {
            char *n = newstring(name);
            s = &samples[n];
            s->name = n;
            s->chunk = NULL;
        }
        soundslot *oldslots = slots.getbuf();
        int oldlen = slots.length();
        soundslot &slot = slots.add();
        // soundslots.add() may relocate slot pointers
        if(slots.getbuf() != oldslots) loopv(channels)
        {
            soundchannel &chan = channels[i];
            if(chan.inuse && chan.slot >= oldslots && chan.slot < &oldslots[oldlen])
                chan.slot = &slots[chan.slot - oldslots];
        }
        slot.sample = s;
        slot.volume = vol ? vol : 100;
        return oldlen;
    }

    int addsound(const char *name, int vol, int maxuses = 0)
    {
        soundconfig &s = configs.add();
        s.slots = addslot(name, vol);
        s.numslots = 1;
        s.maxuses = maxuses;
        return configs.length()-1;
    }

    void addalt(const char *name, int vol)
    {
        if(configs.empty()) return;
        addslot(name, vol);
        configs.last().numslots++;
    }

    void clear()
    {
        slots.setsize(0);
        configs.setsize(0);
    }

    void reset()
    {
        loopv(channels)
        {
            soundchannel &chan = channels[i];
            if(chan.inuse && slots.inbuf(chan.slot))
            {
                haltchannel(i);
                freechannel(i);
            }
        }
        clear();
    }

    void cleanupsamples()
    {
        enumerate(samples, soundsample, s, s.cleanup());
    }

    void cleanup()
    {
        cleanupsamples();
        slots.setsize(0);
        configs.setsize(0);
        samples.clear();
    }

    void preloadsound(int n)
    {
        if(nosound || !configs.inrange(n)) return;
        soundconfig &config = configs[n];
        loopk(config.numslots) slots[config.slots+k].sample->load(dir, true);
    }

    bool playing(const soundchannel &chan, const soundconfig &config) const
    {
        return chan.inuse && config.hasslot(chan.slot, slots);
    }
} gamesounds("game/"), mapsounds("mapsound/");

void registersound(char *name, int *vol) { intret(gamesounds.addsound(name, *vol, 0)); }
COMMAND(registersound, "si");

void mapsound(char *name, int *vol, int *maxuses) { intret(mapsounds.addsound(name, *vol, *maxuses < 0 ? 0 : max(1, *maxuses))); }
COMMAND(mapsound, "sii");

void altsound(char *name, int *vol) { gamesounds.addalt(name, *vol); }
COMMAND(altsound, "si");

void altmapsound(char *name, int *vol) { mapsounds.addalt(name, *vol); }
COMMAND(altmapsound, "si");

ICOMMAND(numsounds, "", (), intret(gamesounds.configs.length()));
ICOMMAND(nummapsounds, "", (), intret(mapsounds.configs.length()));

void soundreset()
{
    gamesounds.reset();
}
COMMAND(soundreset, "");

void mapsoundreset()
{
    mapsounds.reset();
}
COMMAND(mapsoundreset, "");

void resetchannels()
{
    loopv(channels) if(channels[i].inuse) freechannel(i);
    channels.shrink(0);
}

void clear_sound()
{
    closemumble();
    if(nosound) return;
    stopmusic();

    gamesounds.cleanup();
    mapsounds.cleanup();
    closeaudio();
    resetchannels();
}

void stopmapsounds()
{
    loopv(channels) if(channels[i].inuse && channels[i].ent)
    {
        haltchannel(i);
        freechannel(i);
    }
}

void clearmapsounds()
{
    stopmapsounds();
    mapsounds.clear();
}

COMMANDN(mapsoundreset, clearmapsounds, "");

void stopmapsound(extentity *e)
{
    loopv(channels)
    {
        soundchannel &chan = channels[i];
        if(chan.inuse && chan.ent == e)
        {
            haltchannel(i);
            freechannel(i);
        }
    }
}

void checkmapsounds()
{
    const vector<extentity *> &ents = entities::getents();
    loopv(ents)
    {
        extentity &e = *ents[i];
        if(e.type!=ET_SOUND) continue;
        if(camera1->o.dist(e.o) < e.attr[1])
        {
            if(!(e.flags&EF_SOUND)) playsound(e.attr[0], NULL, &e, SND_MAP, -1);
        }
        else if(!(e.flags&EF_SOUND)) stopmapsound(&e);
    }
}

VAR(stereo, 0, 1, 1);

VAR(maxsoundradius, 1, 340, 0);

bool updatechannel(soundchannel &chan)
{
    if(!chan.slot) return false;
    float volf = 1.0f, panf = 0.5f;
    if(chan.hasloc())
    {
        vec v;
        float dist = chan.loc.dist(camera1->o, v);
        int rad = 0;
        if(chan.ent)
        {
            rad = chan.ent->attr[1];
            if(chan.ent->attr[2])
            {
                rad -= chan.ent->attr[2];
                dist -= chan.ent->attr[2];
            }
        }
        else if(chan.radius > 0) rad = chan.radius;
        if(rad > 0) volf -= clamp(dist/rad, 0.0f, 1.0f); // simple mono distance attenuation
        if(stereo && (v.x != 0 || v.y != 0) && dist>0)
        {
            v.rotate_around_z(-camera1->yaw*RAD);
            panf = 0.5f - 0.5f*v.x/v.magnitude2(); // range is from 0 (left) to 1 (right)
        }
    }
    int vol = clamp(int(volf*soundvol*chan.slot->volume*(MIX_MAX_VOLUME/float(255*255)) + 0.5f), 0, MIX_MAX_VOLUME);
    int pan = clamp(int(panf*255.9f), 0, 255);
    if(vol == chan.volume && pan == chan.pan) return false;
    chan.volume = vol;
    chan.pan = pan;
    chan.dirty = true;
    return true;
}

void reclaimchannels()
{
    loopv(channels)
    {
        soundchannel &chan = channels[i];
        if(chan.inuse && !(gettrack(i) && MIX_TrackPlaying(gettrack(i)))) freechannel(i);
    }
}

void syncchannels()
{
    loopv(channels)
    {
        soundchannel &chan = channels[i];
        if(chan.inuse && chan.hasloc() && updatechannel(chan)) syncchannel(chan);
    }
}

VARP(minimizedsounds, 0, 0, 1);

void updatesounds()
{
    updatemumble();
    if(nosound) return;
    if(minimized && !minimizedsounds) stopsounds();
    else
    {
        reclaimchannels();
        if(UI::mainmenu) stopmapsounds();
        else checkmapsounds();
        syncchannels();
    }
    if(music)
    {
        if(!MIX_TrackPlaying(musictrack)) musicdone();
        else if(MIX_TrackPaused(musictrack)) MIX_ResumeTrack(musictrack);
    }
}

VARP(maxsoundsatonce, 0, 7, 100);

VAR(dbgsound, 0, 0, 1);

void preloadsound(int n)
{
    gamesounds.preloadsound(n);
}

void preloadmapsound(int n)
{
    mapsounds.preloadsound(n);
}

void preloadmapsounds()
{
    const vector<extentity *> &ents = entities::getents();
    loopv(ents)
    {
        extentity &e = *ents[i];
        if(e.type==ET_SOUND) preloadsound(e.attr[0]);
    }
}

int playsound(int n, const vec *loc, extentity *ent, int flags, int loops, int fade, int chanid, int radius, int expire)
{
    if(nosound || !soundvol || (minimized && !minimizedsounds)) return -1;

    soundtype &sounds = ent || flags&SND_MAP ? mapsounds : gamesounds;
    if(!sounds.configs.inrange(n)) { conoutf(CON_WARN, "unregistered sound: %d", n); return -1; }
    soundconfig &config = sounds.configs[n];

    if(loc)
    {
        // cull sounds that are unlikely to be heard
        int maxrad = game::maxsoundradius(n);
        if(radius <= 0 || maxrad < radius) radius = maxrad;
        if(camera1->o.dist(*loc) > 1.5f*radius)
        {
            if(channels.inrange(chanid) && sounds.playing(channels[chanid], config))
            {
                haltchannel(chanid);
                freechannel(chanid);
            }
            return -1;
        }
    }

    if(chanid < 0)
    {
        if(config.maxuses)
        {
            int uses = 0;
            loopv(channels) if(sounds.playing(channels[i], config) && ++uses >= config.maxuses) return -1;
        }

        // avoid bursts of sounds with heavy packetloss and in sp
        static int soundsatonce = 0, lastsoundmillis = 0;
        if(totalmillis == lastsoundmillis) soundsatonce++; else soundsatonce = 1;
        lastsoundmillis = totalmillis;
        if(maxsoundsatonce && soundsatonce > maxsoundsatonce) return -1;
    }

    if(channels.inrange(chanid))
    {
        soundchannel &chan = channels[chanid];
        if(sounds.playing(chan, config))
        {
            if(loc) chan.loc = *loc;
            else if(chan.hasloc()) chan.clearloc();
            return chanid;
        }
    }
    if(fade < 0) return -1;

    soundslot &slot = sounds.slots[config.chooseslot(flags)];
    if(!slot.sample->chunk && !slot.sample->load(sounds.dir)) return -1;

    if(dbgsound) conoutf(CON_DEBUG, "sound: %s%s", sounds.dir, slot.sample->name);

    chanid = -1;
    loopv(channels) if(!channels[i].inuse) { chanid = i; break; }
    if(chanid < 0 && channels.length() < maxchannels) chanid = channels.length();
    if(chanid < 0) loopv(channels) if(!channels[i].volume) { haltchannel(i); freechannel(i); chanid = i; break; }
    if(chanid < 0) return -1;

    MIX_Track *track = gettrack(chanid);
    if(!track) return -1;
    soundchannel &chan = newchannel(chanid, &slot, loc, ent, flags, radius);
    updatechannel(chan);
    syncchannel(chan); // set gain and panning before it starts
    MIX_SetTrackAudio(track, slot.sample->chunk);
    SDL_PropertiesID props = SDL_CreateProperties();
    SDL_SetNumberProperty(props, MIX_PROP_PLAY_LOOPS_NUMBER, loops);
    if(fade > 0) SDL_SetNumberProperty(props, MIX_PROP_PLAY_FADE_IN_MILLISECONDS_NUMBER, fade);
    if(expire >= 0) SDL_SetNumberProperty(props, MIX_PROP_PLAY_MAX_MILLISECONDS_NUMBER, expire);
    bool playing = MIX_PlayTrack(track, props);
    SDL_DestroyProperties(props);
    if(!playing) { freechannel(chanid); return -1; }
    return chanid;
}

void stopsounds()
{
    loopv(channels) if(channels[i].inuse)
    {
        haltchannel(i);
        freechannel(i);
    }
}

bool stopsound(int n, int chanid, int fade)
{
    if(!gamesounds.configs.inrange(n) || !channels.inrange(chanid) || !gamesounds.playing(channels[chanid], gamesounds.configs[n])) return false;
    if(dbgsound) conoutf(CON_DEBUG, "stopsound: %s%s", gamesounds.dir, channels[chanid].slot->sample->name);
    MIX_Track *track = gettrack(chanid);
    if(!fade || !track || !MIX_StopTrack(track, MIX_TrackMSToFrames(track, fade)))
    {
        haltchannel(chanid);
        freechannel(chanid);
    }
    return true;
}

int playsoundname(const char *s, const vec *loc, int vol, int flags, int loops, int fade, int chanid, int radius, int expire)
{
    if(!vol) vol = 100;
    int id = gamesounds.findsound(s, vol);
    if(id < 0) id = gamesounds.addsound(s, vol);
    return playsound(id, loc, NULL, flags, loops, fade, chanid, radius, expire);
}

ICOMMAND(playsound, "i", (int *n), playsound(*n));

ICOMMAND(entsoundname, "i", (int *id),
    if(mapsounds.configs.inrange(*id))
    {
        defformatstring(s, "%s", mapsounds.slots[mapsounds.configs[*id].slots].sample->name);
        result(s);
    }
);

void writemapsounds(stream *f)
{
    loopv(mapsounds.configs)
    {
        soundconfig &c = mapsounds.configs[i];
        loopj(c.numslots)
        {
            soundslot &s = mapsounds.slots[c.slots + j];
            if(!j) f->printf("mapsound %s %d %d // %d\n", escapestring(s.sample->name), s.volume, c.maxuses, i);
            else f->printf("altmapsound %s %d\n", escapestring(s.sample->name), s.volume);
        }
    }
}

void resetsound()
{
    clearchanges(CHANGE_SOUND);
    bool hadmusic = music != NULL;
    if(!nosound)
    {
        gamesounds.cleanupsamples();
        mapsounds.cleanupsamples();
        freemusic();
        closeaudio();
    }
    initsound();
    resetchannels();
    if(nosound)
    {
        DELETEA(musicfile);
        DELETEA(musicdonecmd);
        gamesounds.cleanupsamples();
        mapsounds.cleanupsamples();
        return;
    }
    if(hadmusic && musicfile && loadmusic(musicfile)) playmusic(!musicdonecmd);
    else
    {
        DELETEA(musicfile);
        DELETEA(musicdonecmd);
    }
}

COMMAND(resetsound, "");

#ifdef WIN32

#include <wchar.h>

#else

#include <unistd.h>

#ifdef _POSIX_SHARED_MEMORY_OBJECTS
#include <sys/types.h>
#include <sys/stat.h>
#include <sys/mman.h>
#include <fcntl.h>
#include <wchar.h>
#endif

#endif

#if defined(WIN32) || defined(_POSIX_SHARED_MEMORY_OBJECTS)
struct MumbleInfo
{
    int version, timestamp;
    vec pos, front, top;
    wchar_t name[256];
};
#endif

#ifdef WIN32
static HANDLE mumblelink = NULL;
static MumbleInfo *mumbleinfo = NULL;
#define VALID_MUMBLELINK (mumblelink && mumbleinfo)
#elif defined(_POSIX_SHARED_MEMORY_OBJECTS)
static int mumblelink = -1;
static MumbleInfo *mumbleinfo = (MumbleInfo *)-1;
#define VALID_MUMBLELINK (mumblelink >= 0 && mumbleinfo != (MumbleInfo *)-1)
#endif

#ifdef VALID_MUMBLELINK
VARFP(mumble, 0, 1, 1, { if(mumble) initmumble(); else closemumble(); });
#else
VARFP(mumble, 0, 0, 1, { if(mumble) initmumble(); else closemumble(); });
#endif

void initmumble()
{
    if(!mumble) return;
#ifdef VALID_MUMBLELINK
    if(VALID_MUMBLELINK) return;

    #ifdef WIN32
        mumblelink = OpenFileMapping(FILE_MAP_ALL_ACCESS, FALSE, "MumbleLink");
        if(mumblelink)
        {
            mumbleinfo = (MumbleInfo *)MapViewOfFile(mumblelink, FILE_MAP_ALL_ACCESS, 0, 0, sizeof(MumbleInfo));
            if(mumbleinfo) wcsncpy(mumbleinfo->name, L"Lamiae", 256);
        }
    #elif defined(_POSIX_SHARED_MEMORY_OBJECTS)
        defformatstring(shmname, "/MumbleLink.%d", getuid());
        mumblelink = shm_open(shmname, O_RDWR, 0);
        if(mumblelink >= 0)
        {
            mumbleinfo = (MumbleInfo *)mmap(NULL, sizeof(MumbleInfo), PROT_READ|PROT_WRITE, MAP_SHARED, mumblelink, 0);
            if(mumbleinfo != (MumbleInfo *)-1) wcsncpy(mumbleinfo->name, L"Lamiae", 256);
        }
    #endif
    if(!VALID_MUMBLELINK) closemumble();
#else
    conoutf(CON_ERROR, "Mumble positional audio is not available on this platform.");
#endif
}

void closemumble()
{
#ifdef WIN32
    if(mumbleinfo) { UnmapViewOfFile(mumbleinfo); mumbleinfo = NULL; }
    if(mumblelink) { CloseHandle(mumblelink); mumblelink = NULL; }
#elif defined(_POSIX_SHARED_MEMORY_OBJECTS)
    if(mumbleinfo != (MumbleInfo *)-1) { munmap(mumbleinfo, sizeof(MumbleInfo)); mumbleinfo = (MumbleInfo *)-1; }
    if(mumblelink >= 0) { close(mumblelink); mumblelink = -1; }
#endif
}

static inline vec mumblevec(const vec &v, bool pos = false)
{
    // change from X left, Z up, Y forward to X right, Y up, Z forward
    // 8 cube units = 1 meter
    vec m(-v.x, v.z, v.y);
    if(pos) m.div(8);
    return m;
}

void updatemumble()
{
#ifdef VALID_MUMBLELINK
    if(!VALID_MUMBLELINK) return;

    static int timestamp = 0;

    mumbleinfo->version = 1;
    mumbleinfo->timestamp = ++timestamp;

    mumbleinfo->pos = mumblevec(player->o, true);
    mumbleinfo->front = mumblevec(vec(player->yaw*RAD, player->pitch*RAD));
    mumbleinfo->top = mumblevec(vec(player->yaw*RAD, (player->pitch+90)*RAD));
#endif
}


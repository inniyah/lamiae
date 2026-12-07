struct iqm;

struct iqmheader
{
    char magic[16];
    uint version;
    uint filesize;
    uint flags;
    uint num_text, ofs_text;
    uint num_meshes, ofs_meshes;
    uint num_vertexarrays, num_vertexes, ofs_vertexarrays;
    uint num_triangles, ofs_triangles, ofs_adjacency;
    uint num_joints, ofs_joints;
    uint num_poses, ofs_poses;
    uint num_anims, ofs_anims;
    uint num_frames, num_framechannels, ofs_frames, ofs_bounds;
    uint num_comment, ofs_comment;
    uint num_extensions, ofs_extensions;
};

struct iqmmesh
{
    uint name;
    uint material;
    uint first_vertex, num_vertexes;
    uint first_triangle, num_triangles;
};

enum
{
    IQM_POSITION     = 0,
    IQM_TEXCOORD     = 1,
    IQM_NORMAL       = 2,
    IQM_TANGENT      = 3,
    IQM_BLENDINDEXES = 4,
    IQM_BLENDWEIGHTS = 5,
    IQM_COLOR        = 6,
    IQM_CUSTOM       = 0x10
};

enum
{
    IQM_BYTE   = 0,
    IQM_UBYTE  = 1,
    IQM_SHORT  = 2,
    IQM_USHORT = 3,
    IQM_INT    = 4,
    IQM_UINT   = 5,
    IQM_HALF   = 6,
    IQM_FLOAT  = 7,
    IQM_DOUBLE = 8,
};

struct iqmtriangle
{
    uint vertex[3];
};

struct iqmjoint
{
    uint name;
    int parent;
    vec pos;
    quat orient;
    vec size;
};

struct iqmpose
{
    int parent;
    uint mask;
    vec offsetpos;
    vec4 offsetorient;
    vec offsetsize;
    vec scalepos;
    vec4 scaleorient;
    vec scalesize;
};

struct iqmanim
{
    uint name;
    uint first_frame, num_frames;
    float framerate;
    uint flags;
};

struct iqmvertexarray
{
    uint type;
    uint flags;
    uint format;
    uint size;
    uint offset;
};

struct iqm : skelloader<iqm>
{
    iqm(const char *name) : skelloader(name) {}

    static const char *formatname() { return "iqm"; }
    int type() const { return MDL_IQM; }

    struct iqmmeshgroup : skelmeshgroup
    {
        iqmmeshgroup()
        {
        }

        // true if num elements of the given size starting at ofs lie inside the file data
        // (the header itself is not kept in the buffer, so offsets must point past it),
        // and are aligned for their type, as the IQM exporter writes them
        static bool iqmrange(const iqmheader &hdr, uint ofs, uint num, size_t size, uint align = 4)
        {
            if(!num) return true;
            return ofs >= sizeof(iqmheader) && ofs%align == 0 && ofs <= hdr.filesize && uint64_t(num)*size <= hdr.filesize - ofs;
        }

        static bool checkiqm(const iqmheader &hdr, uchar *buf)
        {
            if(!iqmrange(hdr, hdr.ofs_text, hdr.num_text, 1, 1) ||
               !iqmrange(hdr, hdr.ofs_meshes, hdr.num_meshes, sizeof(iqmmesh)) ||
               !iqmrange(hdr, hdr.ofs_vertexarrays, hdr.num_vertexarrays, sizeof(iqmvertexarray)) ||
               !iqmrange(hdr, hdr.ofs_triangles, hdr.num_triangles, sizeof(iqmtriangle)) ||
               !iqmrange(hdr, hdr.ofs_joints, hdr.num_joints, sizeof(iqmjoint)) ||
               !iqmrange(hdr, hdr.ofs_poses, hdr.num_poses, sizeof(iqmpose)) ||
               !iqmrange(hdr, hdr.ofs_anims, hdr.num_anims, sizeof(iqmanim)) ||
               uint64_t(hdr.num_frames)*hdr.num_framechannels > UINT_MAX ||
               !iqmrange(hdr, hdr.ofs_frames, hdr.num_frames*hdr.num_framechannels, sizeof(ushort)))
                return false;
            if(hdr.num_poses > INT_MAX/sizeof(dualquat)) return false;
            // names are offsets into the text block: make sure the last one is terminated
            if(hdr.num_text) buf[hdr.ofs_text + hdr.num_text - 1] = '\0';
            return true;
        }

        static const char *iqmstring(const iqmheader &hdr, uchar *buf, uint name)
        {
            return hdr.num_text && name < hdr.num_text ? (const char *)&buf[hdr.ofs_text + name] : "";
        }

        bool loadiqmmeshes(const char *filename, const iqmheader &hdr, uchar *buf)
        {
            lilswap((uint *)&buf[hdr.ofs_vertexarrays], hdr.num_vertexarrays*sizeof(iqmvertexarray)/sizeof(uint));
            lilswap((uint *)&buf[hdr.ofs_triangles], hdr.num_triangles*sizeof(iqmtriangle)/sizeof(uint));
            lilswap((uint *)&buf[hdr.ofs_meshes], hdr.num_meshes*sizeof(iqmmesh)/sizeof(uint));
            lilswap((uint *)&buf[hdr.ofs_joints], hdr.num_joints*sizeof(iqmjoint)/sizeof(uint));

            float *vpos = NULL, *vnorm = NULL, *vtan = NULL, *vtc = NULL;
            uchar *vindex = NULL, *vweight = NULL;
            iqmvertexarray *vas = (iqmvertexarray *)&buf[hdr.ofs_vertexarrays];
            loopi(hdr.num_vertexarrays)
            {
                iqmvertexarray &va = vas[i];
                if(va.type <= IQM_BLENDWEIGHTS && !iqmrange(hdr, va.offset, hdr.num_vertexes, size_t(va.size)*(va.format == IQM_FLOAT ? sizeof(float) : 1), va.format == IQM_FLOAT ? 4 : 1))
                    return false;
                switch(va.type)
                {
                    case IQM_POSITION: if(va.format != IQM_FLOAT || va.size != 3) return false; vpos = (float *)&buf[va.offset]; lilswap(vpos, 3*hdr.num_vertexes); break;
                    case IQM_NORMAL: if(va.format != IQM_FLOAT || va.size != 3) return false; vnorm = (float *)&buf[va.offset]; lilswap(vnorm, 3*hdr.num_vertexes); break;
                    case IQM_TANGENT: if(va.format != IQM_FLOAT || va.size != 4) return false; vtan = (float *)&buf[va.offset]; lilswap(vtan, 4*hdr.num_vertexes); break;
                    case IQM_TEXCOORD: if(va.format != IQM_FLOAT || va.size != 2) return false; vtc = (float *)&buf[va.offset]; lilswap(vtc, 2*hdr.num_vertexes); break;
                    case IQM_BLENDINDEXES: if(va.format != IQM_UBYTE || va.size != 4) return false; vindex = (uchar *)&buf[va.offset]; break;
                    case IQM_BLENDWEIGHTS: if(va.format != IQM_UBYTE || va.size != 4) return false; vweight = (uchar *)&buf[va.offset]; break;
                }
            }
            if(!vpos) return false;

            iqmtriangle *tris = (iqmtriangle *)&buf[hdr.ofs_triangles];
            iqmmesh *imeshes = (iqmmesh *)&buf[hdr.ofs_meshes];
            iqmjoint *joints = (iqmjoint *)&buf[hdr.ofs_joints];

            loopi(hdr.num_joints) if(joints[i].parent < -1 || joints[i].parent >= int(i)) return false; // parents must come first

            if(hdr.num_joints)
            {
                if(skel->numbones <= 0)
                {
                    if(hdr.num_joints > INT_MAX/sizeof(dualquat)) return false;
                    const int numbones = hdr.num_joints;
                    skel->numbones = numbones;
                    skel->bones = new boneinfo[numbones];
                    loopi(hdr.num_joints)
                    {
                        iqmjoint &j = joints[i];
                        boneinfo &b = skel->bones[i];
                        if(!b.name) b.name = newstring(iqmstring(hdr, buf, j.name));
                        b.parent = j.parent;
                        if(skel->shared <= 1)
                        {
                            j.pos.y = -j.pos.y;
                            j.orient.x = -j.orient.x;
                            j.orient.z = -j.orient.z;
                            j.orient.normalize();
                            b.base = dualquat(j.orient, j.pos);
                            if(b.parent >= 0) b.base.mul(skel->bones[b.parent].base, dualquat(b.base));
                            (b.invbase = b.base).invert();
                        }
                    }
                }

                if(skel->shared <= 1)
                    skel->linkchildren();
            }

            loopi(hdr.num_meshes)
            {
                iqmmesh &im = imeshes[i];
                // triangles index vertices with ushorts, so a mesh can't have more than 64K of them
                if(im.num_vertexes > 0x10000 ||
                   uint64_t(im.first_vertex) + im.num_vertexes > hdr.num_vertexes ||
                   uint64_t(im.first_triangle) + im.num_triangles > hdr.num_triangles)
                {
                    conoutf(CON_ERROR, "iqm: mesh %d in %s is out of range", i, filename);
                    return false;
                }
                skelmesh *m = new skelmesh;
                m->group = this;
                meshes.add(m);
                m->name = newstring(iqmstring(hdr, buf, im.name));
                m->numverts = im.num_vertexes;
                int noblend = -1;
                if(m->numverts)
                {
                    m->verts = new vert[m->numverts];
                    if(!vindex || !vweight)
                    {
                        blendcombo c;
                        c.finalize(0);
                        noblend = m->addblendcombo(c);
                    }
                }
                int fv = im.first_vertex;
                float *mpos = vpos + 3*fv,
                      *mnorm = vnorm ? vnorm + 3*fv : NULL,
                      *mtan = vtan ? vtan + 4*fv : NULL,
                      *mtc = vtc ? vtc + 2*fv : NULL;
                uchar *mindex = vindex ? vindex + 4*fv : NULL, *mweight = vweight ? vweight + 4*fv : NULL;
                loopj(im.num_vertexes)
                {
                    vert &v = m->verts[j];
                    v.pos = vec(mpos[0], -mpos[1], mpos[2]);
                    mpos += 3;
                    if(mtc)
                    {
                        v.tc = vec2(mtc[0], mtc[1]);
                        mtc += 2;
                    }
                    else v.tc = vec2(0, 0);
                    if(mnorm)
                    {
                        v.norm = vec(mnorm[0], -mnorm[1], mnorm[2]);
                        mnorm += 3;
                        if(mtan)
                        {
                            m->calctangent(v, v.norm, vec(mtan[0], -mtan[1], mtan[2]), mtan[3]);
                            mtan += 4;
                        }
                    }
                    else { v.norm = vec(0, 0, 0); v.tangent = quat(0, 0, 0, 1); }
                    if(noblend < 0)
                    {
                        blendcombo c;
                        int sorted = 0;
                        loopk(4)
                        {
                            if(mweight[k] && mindex[k] >= skel->numbones) { conoutf(CON_ERROR, "iqm: invalid bone index in %s", filename); return false; }
                            sorted = c.addweight(sorted, mweight[k], mindex[k]);
                        }
                        mweight += 4;
                        mindex += 4;
                        c.finalize(sorted);
                        v.blend = m->addblendcombo(c);
                    }
                    else v.blend = noblend;
                }
                m->numtris = im.num_triangles;
                if(im.num_triangles) m->tris = new tri[im.num_triangles];
                iqmtriangle *mtris = tris + im.first_triangle;
                loopj(im.num_triangles)
                {
                    tri &t = m->tris[j];
                    loopk(3)
                    {
                        uint v = mtris->vertex[k] - fv; // wraps around if below first_vertex
                        if(v >= im.num_vertexes) { conoutf(CON_ERROR, "iqm: invalid triangle in %s", filename); return false; }
                        t.vert[k] = v;
                    }
                    ++mtris;
                }
                if(!m->numtris || !m->numverts)
                {
                    conoutf(CON_WARN, "empty mesh in %s", filename);
                    meshes.removeobj(m);
                    delete m;
                    continue;
                }
                if(vnorm && !vtan) m->calctangents();
            }

            sortblendcombos();

            return true;
        }

        bool loadiqmanims(const char *filename, const iqmheader &hdr, uchar *buf)
        {
            lilswap((uint *)&buf[hdr.ofs_poses], hdr.num_poses*sizeof(iqmpose)/sizeof(uint));
            lilswap((uint *)&buf[hdr.ofs_anims], hdr.num_anims*sizeof(iqmanim)/sizeof(uint));
            lilswap((ushort *)&buf[hdr.ofs_frames], hdr.num_frames*hdr.num_framechannels);

            iqmpose *poses = (iqmpose *)&buf[hdr.ofs_poses];
            iqmanim *anims = (iqmanim *)&buf[hdr.ofs_anims];
            ushort *frames = (ushort *)&buf[hdr.ofs_frames];
            if(hdr.num_anims)
            {
                // every bone of the skeleton reads its own pose, and the poses' channels must fit in a frame
                if(hdr.num_poses < uint(skel->numbones)) { conoutf(CON_ERROR, "iqm: %s has fewer poses than the skeleton has bones", filename); return false; }
                uint channels = 0;
                loopk(skel->numbones)
                {
                    if(poses[k].parent < -1 || poses[k].parent >= skel->numbones) return false;
                    for(uint mask = poses[k].mask&0x3FF; mask; mask &= mask-1) channels++;
                }
                if(channels > hdr.num_framechannels) { conoutf(CON_ERROR, "iqm: %s has invalid animation channels", filename); return false; }
            }
            loopi(hdr.num_anims)
            {
                iqmanim &a = anims[i];
                if(uint64_t(a.first_frame) + a.num_frames > hdr.num_frames ||
                   (int64_t(skel->numframes) + a.num_frames)*max(skel->numbones, 1) > INT_MAX/int(sizeof(dualquat)))
                {
                    conoutf(CON_ERROR, "iqm: animation %d in %s is out of range", i, filename);
                    return false;
                }
                string name;
                copystring(name, filename);
                concatstring(name, ":");
                concatstring(name, iqmstring(hdr, buf, a.name));
                skelanimspec *sa = skel->findskelanim(name);
                if(sa) continue;
                sa = &skel->addskelanim(name);
                sa->frame = skel->numframes;
                sa->range = a.num_frames;
                dualquat *animbones = new dualquat[(skel->numframes+a.num_frames)*skel->numbones];
                if(skel->framebones) // NULL until the first animation is loaded
                {
                    memcpy(animbones, skel->framebones, skel->numframes*skel->numbones*sizeof(dualquat));
                    delete[] skel->framebones;
                }
                skel->framebones = animbones;
                animbones += skel->numframes*skel->numbones;
                skel->numframes += a.num_frames;
                ushort *animdata = &frames[a.first_frame*hdr.num_framechannels];
                loopj(a.num_frames)
                {
                    dualquat *frame = &animbones[j*skel->numbones];
                    loopk(skel->numbones)
                    {
                        iqmpose &p = poses[k];
                        vec pos;
                        quat orient;
                        pos.x = p.offsetpos.x; if(p.mask&0x01) pos.x += *animdata++ * p.scalepos.x;
                        pos.y = -p.offsetpos.y; if(p.mask&0x02) pos.y -= *animdata++ * p.scalepos.y;
                        pos.z = p.offsetpos.z; if(p.mask&0x04) pos.z += *animdata++ * p.scalepos.z;
                        orient.x = -p.offsetorient.x; if(p.mask&0x08) orient.x -= *animdata++ * p.scaleorient.x;
                        orient.y = p.offsetorient.y; if(p.mask&0x10) orient.y += *animdata++ * p.scaleorient.y;
                        orient.z = -p.offsetorient.z; if(p.mask&0x20) orient.z -= *animdata++ * p.scaleorient.z;
                        orient.w = p.offsetorient.w; if(p.mask&0x40) orient.w += *animdata++ * p.scaleorient.w;
                        orient.normalize();
                        if(p.mask&0x380)
                        {
                            if(p.mask&0x80) animdata++;
                            if(p.mask&0x100) animdata++;
                            if(p.mask&0x200) animdata++;
                        }
                        dualquat dq(orient, pos);
                        if(adjustments.inrange(k)) adjustments[k].adjust(dq);
                        boneinfo &b = skel->bones[k];
                        dq.mul(b.invbase);
                        dualquat &dst = frame[k];
                        if(p.parent < 0) dst = dq;
                        else dst.mul(skel->bones[p.parent].base, dq);
                        dst.fixantipodal(skel->framebones[k]);
                    }
                }
            }

            return true;
        }

        bool loadiqm(const char *filename, bool doloadmesh, bool doloadanim)
        {
            stream *f = openfile(filename, "rb");
            if(!f) return false;

            uchar *buf = NULL;
            iqmheader hdr;
            if(f->read(&hdr, sizeof(hdr)) != sizeof(hdr) || memcmp(hdr.magic, "INTERQUAKEMODEL", sizeof(hdr.magic))) goto error;
            lilswap(&hdr.version, (sizeof(hdr) - sizeof(hdr.magic))/sizeof(uint));
            if(hdr.version != 2) goto error;
            if(hdr.filesize < sizeof(hdr) || hdr.filesize > (16<<20)) goto error; // sanity check... don't load files bigger than 16 MB
            buf = new (false) uchar[hdr.filesize];
            if(!buf || f->read(buf + sizeof(hdr), hdr.filesize - sizeof(hdr)) != hdr.filesize - sizeof(hdr)) goto error;
            if(!checkiqm(hdr, buf)) { conoutf(CON_ERROR, "iqm: %s is corrupted", filename); goto error; }

            if(doloadmesh && !loadiqmmeshes(filename, hdr, buf)) goto error;
            if(doloadanim && !loadiqmanims(filename, hdr, buf)) goto error;

            delete[] buf;
            delete f;
            return true;

        error:
            if(buf) delete[] buf;
            delete f;
            return false;
        }

        bool load(const char *filename, float smooth)
        {
            name = newstring(filename);

            return loadiqm(filename, true, false);
        }

        skelanimspec *loadanim(const char *animname)
        {
            const char *sep = strchr(animname, ':');
            skelanimspec *sa = skel->findskelanim(animname, sep ? '\0' : ':');
            if(!sa)
            {
                string filename;
                copystring(filename, animname);
                if(sep) filename[sep - animname] = '\0';
                if(loadiqm(filename, false, true))
                    sa = skel->findskelanim(animname, sep ? '\0' : ':');
            }
            return sa;
        }
    };

    skelmeshgroup *newmeshes() { return new iqmmeshgroup; }

    bool loaddefaultparts()
    {
        skelpart &mdl = addpart();
        const char *fname = name + strlen(name);
        do --fname; while(fname >= name && *fname!='/' && *fname!='\\');
        fname++;
        defformatstring(meshname, "media/models/%s/%s.iqm", name, fname);
        mdl.meshes = sharemeshes(path(meshname));
        if(!mdl.meshes) return false;
        mdl.initanimparts();
        mdl.initskins();
        return true;
    }
};

skelcommands<iqm> iqmcommands;

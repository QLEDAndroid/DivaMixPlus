/* DivaMix+ US 1.0.6 Android integration. Address and feature references:
 * lsmsmx/MikuMikuSwitchPlugin 83e344a, patches.hpp, FTRestoration.cpp,
 * ResScalerUI.cpp and PostProcessUI.cpp. See README and third-party notice.
 * Compiled in loader.c. No files are modified. */
#include <jni.h>
#include <stdatomic.h>
#include <stdint.h>
#include <sys/mman.h>
enum {D_SCALE,D_TONE,D_EXP,D_GAMMA,D_SAT,D_PSE,D_SHADOW,D_REFLECT,D_SUB,D_EDGE,D_MIN,
      D_AA,D_FILTER,D_SSS,D_TAA,D_NOREF,D_NOSHADOW,D_NOSELF,D_NODOF,D_REFRES,D_REFRRES,
      D_LOGOS,D_LYRICS,D_JP,D_NOMV,D_HANDS,D_CHALLENGE,D_DIM,D_DIFFICULTY,D_SHADOW_MAP,D_FT_UI,D_FT_LIGHT,D_FT_FULL,D_SSAA,D_COUNT};
static _Atomic int diva_options[D_COUNT];
static uint8_t *diva_main;
static int diva_valid;
#define DOPT(k) atomic_load_explicit(&diva_options[k],memory_order_relaxed)
JNIEXPORT void JNICALL Java_org_megamix_launcher_PluginSettings_configure(
        JNIEnv *env,jclass klass,jintArray settings) {
    (void)klass;
    if((*env)->GetArrayLength(env,settings)!=D_COUNT)return;
    jint data[D_COUNT];
    (*env)->GetIntArrayRegion(env,settings,0,D_COUNT,data);
    for(int i=0;i<D_COUNT;i++)atomic_store(&diva_options[i],data[i]);
}
float diva_screen_dim(void) {
    int v=DOPT(D_DIM);
    return v>0 && v<=85 ? v*.01f : 0;
}
static uint32_t diva_word(const uint8_t *p) { uint32_t v; memcpy(&v,p,4); return v; }
typedef struct { uint32_t offset,before,after; } diva_edit;
static void diva_group(module_t *m,const char *label,const diva_edit *edits,size_t n) {
    for(size_t i=0;i<n;i++) {
        if(edits[i].offset+4>m->file_image_len || diva_word(m->base+edits[i].offset)!=edits[i].before) {
            LOG("[DivaMix+] %s skipped: unexpected instruction at %x",label,edits[i].offset);
            return;
        }
    }
    for(size_t i=0;i<n;i++)memcpy(m->base+edits[i].offset,&edits[i].after,4);
    LOG("[DivaMix+] %s applied",label);
}
#define DCHANGE(label,...) do {const diva_edit edits[]={__VA_ARGS__}; diva_group(m,label,edits,sizeof(edits)/sizeof(*edits));}while(0)
// ThumbnailLoader.cpp loads additional sets on the game's own thread.
// Extend the two stock SPR_SEL_PVTMB calls at boot, retaining ID 4527.
// Both sequences live in verified unused padding of the final RX page.
static void diva_thumbnails(module_t *m,int count){
    if(count<=0 || count>24)return;
    uint32_t start=0x9fad40, cur=start,code[192];
    if(diva_word(m->base+0x77734)!=0x94166a1b || diva_word(m->base+0x77a24)!=0x9416699f ||
       diva_word(m->base+0x611fa0)!=0xa9bd57f6 || diva_word(m->base+0x6120a0)!=0xa9bf7bfd)return;
#define DIV_EMIT(w) do {code[(cur-start)/4]=(w);cur+=4;}while(0)
#define DIV_CALL(pc,to) (0x94000000u | ((((uint32_t)(to)-(pc))>>2)&0x03ffffffu))
    DIV_EMIT(0xa9bf7bf3); // save x19,lr
    DIV_EMIT(0xaa0103f3); // preserve output string_view pointer
    DIV_EMIT(DIV_CALL(cur,0x611fa0));
    for(int i=0;i<count;i++){
        DIV_EMIT(0x52800000u+32u*(6000+i));
        DIV_EMIT(0xaa1303e1);
        DIV_EMIT(0xa9007e7f); // reset the scratch string_view
        DIV_EMIT(DIV_CALL(cur,0x611fa0));
    }
    DIV_EMIT(0xa8c17bf3); DIV_EMIT(0xd65f03c0);
    uint32_t poll=cur;
    DIV_EMIT(0xa9bf7bf3);
    DIV_EMIT(DIV_CALL(cur,0x6120a0));
    for(int i=0;i<count;i++){
        DIV_EMIT(0x37000000u+32u*3*(count-i)); // tbnz w0,0,done
        DIV_EMIT(0x52800000u+32u*(6000+i));
        DIV_EMIT(DIV_CALL(cur,0x6120a0));
    }
    DIV_EMIT(0xa8c17bf3); DIV_EMIT(0xd65f03c0);
    if(cur>0x9fb000)return;
    for(uint32_t p=start;p<cur;p+=4)if(diva_word(m->base+p))return;
    memcpy(m->base+start,code,cur-start);
    DCHANGE("custom thumbnail sets",{0x77734,0x94166a1b,DIV_CALL(0x77734,start)},
            {0x77a24,0x9416699f,DIV_CALL(0x77a24,poll)});
#undef DIV_EMIT
#undef DIV_CALL
}
// SetCameraData in the supplied US 1.0.6 freecam.cpp restores a scripted
// shot before each draw. Match its camera-only override while a manual
// shot is live. This uses the same reserved game text page as thumbnails.
// The read-only adapter is created at boot, never edited during playback.
static _Atomic uint32_t diva_manual_shot;
static int diva_camera_supported;
static void diva_prepare_camera(module_t *m){
    const uint32_t set=0x25f250, slot=0x9fafe0;
    if(diva_word(m->base+set)!=0xf8404008 || diva_word(m->base+set+4)!=0xb9400c09 ||
       diva_word(m->base+set+8)!=0x905950ea)return;
    for(uint32_t p=slot;p<slot+32;p+=4)if(diva_word(m->base+p))return;
    const uint32_t camera[]={
        0x580000c8, // ldr x8, manual shot flag address
        0x88dffd08, // ldar w8,[x8]
        0x35000068, // cbnz w8, return
        0xf8404008, // original camera load
        0x14000000u | (((set+4-(slot+16))>>2)&0x03ffffffu),
        0xd65f03c0
    };
    uintptr_t flag=(uintptr_t)&diva_manual_shot;
    memcpy(m->base+slot,camera,sizeof camera);
    memcpy(m->base+slot+sizeof camera,&flag,sizeof flag);
    DCHANGE("PV camera control",{set,0xf8404008,0x14000000u|((slot-set)>>2)});
    diva_camera_supported=1;
}
typedef struct { int32_t bucket, id; char *text; } diva_str_ent;
static diva_str_ent *diva_str_tab;
static size_t diva_str_count;
static void (*diva_orig_load_str_array)(void);
static const char *(*diva_orig_get_str)(int32_t);
static int diva_str_cmp(const void *a,const void *b){
    const diva_str_ent *x=a,*y=b;
    if(x->bucket!=y->bucket)return x->bucket<y->bucket?-1:1;
    return x->id<y->id?-1:(x->id>y->id?1:0);
}
static const char *diva_str_lookup(int32_t bucket,int32_t id){
    if(!diva_str_tab || !diva_str_count)return NULL;
    diva_str_ent key={bucket,id,NULL};
    diva_str_ent *hit=bsearch(&key,diva_str_tab,diva_str_count,sizeof *diva_str_tab,diva_str_cmp);
    return hit?hit->text:NULL;
}
static void diva_load_str_array_hook(void){
    if(diva_orig_load_str_array)diva_orig_load_str_array();
    const char *ov=getenv("DM_ROMFS_OVERLAY");
    if(!ov || !*ov)return;
    const char *colon=strchr(ov,':');
    size_t dlen=colon?(size_t)(colon-ov):strlen(ov);
    char tsv[1024];
    if(dlen+32>=sizeof tsv)return;
    memcpy(tsv,ov,dlen);
    memcpy(tsv+dlen,"/rom/lang2/divamix_str_array.tsv",33);
    FILE *f=fopen(tsv,"r");
    if(!f)return;
    const char *lang="";
    if(diva_main){
        typedef const char *(*get_lang_t)(void);
        const char *lp=((get_lang_t)(diva_main+0x21c970))();
        if(lp){const char *sl=strrchr(lp,'/');lang=sl?sl+1:lp;}
    }
    typedef struct { diva_str_ent e; int prio; } tmp_ent;
    tmp_ent *tmp=NULL; size_t n=0,cap=0;
    char line[2048];
    while(fgets(line,sizeof line,f)){
        size_t L=strlen(line);
        while(L>0 && (line[L-1]=='\n' || line[L-1]=='\r'))line[--L]=0;
        char *t1=strchr(line,'\t'); if(!t1)continue; *t1=0;
        char *t2=strchr(t1+1,'\t'); if(!t2)continue; *t2=0;
        char *t3=strchr(t2+1,'\t'); if(!t3)continue; *t3=0;
        int prio=line[0]==0?0:(!strcmp(line,lang)?1:-1);
        if(prio<0)continue;
        if(n==cap){cap=cap?cap*2:128; tmp=realloc(tmp,cap*sizeof *tmp); if(!tmp){fclose(f);return;}}
        tmp[n].e.bucket=atoi(t1+1);
        tmp[n].e.id=atoi(t2+1);
        tmp[n].e.text=strdup(t3+1);
        tmp[n].prio=prio;
        n++;
    }
    fclose(f);
    if(!n){free(tmp);return;}
    diva_str_ent *out=malloc(n*sizeof *out);
    if(!out){free(tmp);return;}
    size_t m=0;
    for(int pass=0;pass<2;pass++){
        for(size_t i=0;i<n;i++){
            if(tmp[i].prio!=pass)continue;
            out[m++]=tmp[i].e;
        }
    }
    free(tmp);
    qsort(out,m,sizeof *out,diva_str_cmp);
    size_t w=0;
    for(size_t i=0;i<m;i++){
        if(w>0 && out[w-1].bucket==out[i].bucket && out[w-1].id==out[i].id){
            free(out[w-1].text);
            out[w-1]=out[i];
        }else{
            out[w++]=out[i];
        }
    }
    diva_str_tab=out;
    diva_str_count=w;
    LOG("[DivaMix+] StrArray hooks applied (%zu custom strings loaded)",diva_str_count);
}
static const char *diva_get_str_hook(int32_t id){
    const char *s=diva_str_lookup(0,id);
    if(s)return s;
    const char *orig=diva_orig_get_str?diva_orig_get_str(id):NULL;
    if(!orig && diva_orig_get_str)orig=diva_orig_get_str(0);
    return orig;
}
static const char *diva_str_resolve(int32_t str_id,int32_t bucket,int32_t item_id){
    const char *s=diva_str_lookup(bucket,item_id);
    if(s)return s;
    return diva_get_str_hook(str_id);
}
static void diva_str_init_hooks(module_t *m,uint8_t *hook_page,size_t *hook_used){
    const uint32_t load_off=0x15d110, get_off=0x15d380;
    uint32_t orig_load=diva_word(m->base+load_off), orig_get=diva_word(m->base+get_off);
    uint8_t *orig_load_stub=hook_page+*hook_used;
    {
        uint32_t c[]={orig_load,0x58000050,0xd61f0200};
        uintptr_t ra=(uintptr_t)(m->base+load_off+4);
        memcpy(orig_load_stub,c,sizeof c); memcpy(orig_load_stub+sizeof c,&ra,sizeof ra);
        *hook_used+=sizeof c+sizeof ra;
        diva_orig_load_str_array=(void(*)(void))orig_load_stub;
    }
    uint8_t *load_tramp=hook_page+*hook_used;
    {
        uint32_t c[]={0x58000050,0xd61f0200};
        uintptr_t fn=(uintptr_t)&diva_load_str_array_hook;
        memcpy(load_tramp,c,sizeof c); memcpy(load_tramp+sizeof c,&fn,sizeof fn);
        *hook_used+=sizeof c+sizeof fn;
        intptr_t d=(intptr_t)load_tramp-(intptr_t)(m->base+load_off);
        uint32_t b=0x14000000u|(((uint32_t)d>>2)&0x03ffffffu);
        memcpy(m->base+load_off,&b,4);
    }
    uint8_t *orig_get_stub=hook_page+*hook_used;
    {
        uint32_t c[]={orig_get,0x58000050,0xd61f0200};
        uintptr_t ra=(uintptr_t)(m->base+get_off+4);
        memcpy(orig_get_stub,c,sizeof c); memcpy(orig_get_stub+sizeof c,&ra,sizeof ra);
        *hook_used+=sizeof c+sizeof ra;
        diva_orig_get_str=(const char*(*)(int32_t))orig_get_stub;
    }
    uint8_t *get_tramp=hook_page+*hook_used;
    {
        uint32_t c[]={0x58000050,0xd61f0200};
        uintptr_t fn=(uintptr_t)&diva_get_str_hook;
        memcpy(get_tramp,c,sizeof c); memcpy(get_tramp+sizeof c,&fn,sizeof fn);
        *hook_used+=sizeof c+sizeof fn;
        intptr_t d=(intptr_t)get_tramp-(intptr_t)(m->base+get_off);
        uint32_t b=0x14000000u|(((uint32_t)d>>2)&0x03ffffffu);
        memcpy(m->base+get_off,&b,4);
    }
    static const struct { uint32_t site; uint32_t bucket; } sites[]={
        {0x3c3fd8,1},{0x3bbda0,2},{0x3b5b1c,3},{0x3db664,4},{0x3b76fc,5},{0x3d9bd4,6}
    };
    for(size_t i=0;i<sizeof(sites)/sizeof(*sites);i++){
        uint32_t site=sites[i].site;
        uint8_t *stub=hook_page+*hook_used;
        uint32_t c[]={
            0xa9bf7bfd, // stp x29, x30, [sp, #-16]!
            0x52800001u|(sites[i].bucket<<5), // mov w1, #bucket
            0x2a0803e2, // mov w2, w8
            0x58000090, // ldr x16, #16
            0xd63f0200, // blr x16
            0xa8c17bfd, // ldp x29, x30, [sp], #16
            0x58000070, // ldr x16, #12
            0xd61f0200, // br x16
        };
        uintptr_t fns[2]={(uintptr_t)&diva_str_resolve,(uintptr_t)(m->base+site+4)};
        memcpy(stub,c,sizeof c); memcpy(stub+sizeof c,fns,sizeof fns);
        *hook_used+=sizeof c+sizeof fns;
        intptr_t d=(intptr_t)stub-(intptr_t)(m->base+site);
        uint32_t b=0x14000000u|(((uint32_t)d>>2)&0x03ffffffu);
        memcpy(m->base+site,&b,4);
    }
    LOG("[DivaMix+] StrArray hooks installed @ 0x%x, 0x%x + 6 call sites",load_off,get_off);
}
static uint32_t *diva_pv_stack;
static size_t diva_pv_sp, diva_pv_cap;
static void diva_pv_push(uint32_t id){
    if(diva_pv_sp==diva_pv_cap){
        diva_pv_cap=diva_pv_cap?diva_pv_cap*2:512;
        diva_pv_stack=realloc(diva_pv_stack,diva_pv_cap*sizeof *diva_pv_stack);
    }
    if(diva_pv_stack)diva_pv_stack[diva_pv_sp++]=id;
}
static void diva_pv_parse_start(const char *data,size_t len){
    if(!data || !len)return;
    uint32_t last=0;
    if(len>=2 && (uint8_t)data[0]==0xff && (uint8_t)data[1]==0xfe){
        const uint16_t *u=(const uint16_t*)data; size_t n=len/2,i=1;
        while(i<n){
            while(i<n && (u[i]==9||u[i]==10||u[i]==13||u[i]==32))i++;
            if(i>=n)break;
            if(n-i>3 && u[i]=='p' && u[i+1]=='v' && u[i+2]=='_'){
                i+=3; uint32_t id=0; size_t d=0;
                while(i<n && u[i]>='0' && u[i]<='9'){id=id*10+(u[i]-'0');i++;d++;}
                if(d>0){if(id!=last && id!=0){last=id;diva_pv_push(id);}}
            }
            while(i<n && u[i]!=10 && u[i]!=13)i++;
        }
    }else{
        size_t i=0;
        while(i<len){
            while(i<len && (data[i]=='\t'||data[i]=='\n'||data[i]=='\r'||data[i]==' '))i++;
            if(i>=len)break;
            if(len-i>3 && data[i]=='p' && data[i+1]=='v' && data[i+2]=='_'){
                i+=3; uint32_t id=0; size_t d=0;
                while(i<len && data[i]>='0' && data[i]<='9'){id=id*10+(data[i]-'0');i++;d++;}
                if(d>0){if(id!=last && id!=0){last=id;diva_pv_push(id);}}
            }
            while(i<len && data[i]!='\n' && data[i]!='\r')i++;
        }
    }
}
static uint32_t diva_pv_loop_next(void){
    return diva_pv_sp>0 ? diva_pv_stack[--diva_pv_sp] : 0xffffffffu;
}
static void diva_pv_init_hooks(module_t *m,uint8_t *hook_page,size_t *hook_used){
    typedef struct { uint32_t offset, after; } diva_pv_edit;
    static const diva_pv_edit pv_edits[]={
        {0x4c1274,0x310006bf},{0x4c1344,0x310006bf},{0x4c1264,0x36000068},
        {0x4c1190,0xd503201f},{0x4c1270,0xd503201f},{0x4c1340,0xd503201f},
        {0x5d1be0,0xd503201f},{0x5d2a38,0xd503201f},{0x5d1bec,0xd503201f},
        {0x5d29d4,0x1400001a},{0x5d1bd8,0x14000038},{0x5d1be8,0x14000002},
        {0x5d1bf4,0x14000002},{0x5d1c04,0x14000002},{0x5d1c14,0x14000002},{0x5d1c24,0x14000025},
        {0x85c974,0x12800008},{0x85c978,0xb9081808},{0x85d4f8,0xb9081a93},
        {0x85d500,0xb9481a81},{0x85d5f4,0xb9481808},{0x85d618,0xb9481a61},{0x85d91c,0xb9481a61},
    };
    for(size_t i=0;i<sizeof(pv_edits)/sizeof(*pv_edits);i++){
        uint32_t orig=diva_word(m->base+pv_edits[i].offset);
        LOG("[DivaMix+] PvLoader @ 0x%x: 0x%08x -> 0x%08x",pv_edits[i].offset,orig,pv_edits[i].after);
        memcpy(m->base+pv_edits[i].offset,&pv_edits[i].after,4);
    }
    // PvLoaderParseStart @ 0x4c1180
    {
        const uint32_t site=0x4c1180;
        uint32_t orig=diva_word(m->base+site);
        uint8_t *stub=hook_page+*hook_used;
        uint32_t c[]={
            0xa9b607e0, // stp x0, x1, [sp, #-160]!
            0xa9010fe2, 0xa90217e4, 0xa9031fe6, 0xa90427e8,
            0xa9052fea, 0xa90637ec, 0xa9073fee, 0xa90877f2,
            0xf9004bfe, // str x30, [sp, #144]
            0xaa1503e0, // mov x0, x21
            0xaa1603e1, // mov x1, x22
            0x58000150, // ldr x16, #40 (to fn)
            0xd63f0200, // blr x16
            0xf9404bfe, // ldr x30, [sp, #144]
            0xa94877f2, 0xa9473fee, 0xa94637ec, 0xa9452fea,
            0xa94427e8, 0xa9431fe6, 0xa94217e4, 0xa9410fe2,
            0xa8ca07e0, // ldp x0, x1, [sp], #160
            orig,
            0x58000070, // ldr x16, #12 (to ret)
            0xd61f0200, // br x16
            0xd503201f, // align padding for 8-byte literals
        };
        uintptr_t fns[2]={(uintptr_t)&diva_pv_parse_start,(uintptr_t)(m->base+site+4)};
        memcpy(stub,c,sizeof c); memcpy(stub+sizeof c,fns,sizeof fns);
        *hook_used+=sizeof c+sizeof fns;
        intptr_t d=(intptr_t)stub-(intptr_t)(m->base+site);
        uint32_t b=0x14000000u|(((uint32_t)d>>2)&0x03ffffffu);
        memcpy(m->base+site,&b,4);
    }
    // PvLoaderLoopInit (0x4c1190), PvLoaderParseLoop1 (0x4c1338), PvLoaderParseLoop2 (0x4c1260)
    static const uint32_t loop_sites[]={0x4c1190,0x4c1338,0x4c1260};
    for(size_t i=0;i<3;i++){
        uint32_t site=loop_sites[i];
        uint32_t orig=diva_word(m->base+site);
        uint8_t *stub=hook_page+*hook_used;
        uint32_t c[]={
            0xa9b607e0, // stp x0, x1, [sp, #-160]!
            0xa9010fe2, 0xa90217e4, 0xa9031fe6, 0xa90427e8,
            0xa9052fea, 0xa90637ec, 0xa9073fee, 0xa90877f2,
            0xf9004bfe, // str x30, [sp, #144]
            0x58000130, // ldr x16, #36 (to fn)
            0xd63f0200, // blr x16
            0xaa0003f5, // mov x21, x0
            0xf9404bfe, // ldr x30, [sp, #144]
            0xa94877f2, 0xa9473fee, 0xa94637ec, 0xa9452fea,
            0xa94427e8, 0xa9431fe6, 0xa94217e4, 0xa9410fe2,
            0xa8ca07e0, // ldp x0, x1, [sp], #160
            orig,
            0x58000050, // ldr x16, #8 (to ret)
            0xd61f0200, // br x16
        };
        uintptr_t fns[2]={(uintptr_t)&diva_pv_loop_next,(uintptr_t)(m->base+site+4)};
        memcpy(stub,c,sizeof c); memcpy(stub+sizeof c,fns,sizeof fns);
        *hook_used+=sizeof c+sizeof fns;
        intptr_t d=(intptr_t)stub-(intptr_t)(m->base+site);
        uint32_t b=0x14000000u|(((uint32_t)d>>2)&0x03ffffffu);
        memcpy(m->base+site,&b,4);
    }
    LOG("[DivaMix+] PvLoader unlimited song patches applied");
}
static void diva_plugin_boot(module_t *m) {
    if(strcmp(m->name,"main"))return;
    if(strcmp(m->build_id,"179265bd41f7781dac979e7770201124") || m->file_image_len!=0xce8000 ||
       m->image_size!=0xbea10000 || m->data_off!=0xc9d000 || m->text_end!=0x9fad40 ||
       diva_word(m->base+0x49bbc4)!=0xf9457508 || diva_word(m->base+0x4a0154)!=0xbd19d400) {
        LOG("[DivaMix+] unsupported main, game adjustments disabled");return;
    }
    diva_main=m->base;
    // Song selection can request a looping star animation before its chart
    // has a rating. Only half-star indices 2..20 have level_star layers.
    // Share the existing setup at 12ab68 with Random and take the game's
    // level_star_none path at 12ab9c for absent charts, ratings or names.
    DCHANGE("song list rating fallback",
        {0x12ab2c,0x34000156,0x350000f6}, // Random -> 12ab48
        {0x12ab30,0xb0005bc8,0x34000377}, // no chart -> none
        {0x12ab34,0x91348108,0xb9404fe9}, // w9 = rating
        {0x12ab38,0x8b1a0275,0x5100092a}, // w10 = rating - 2
        {0x12ab3c,0xf8787904,0x7100495f}, // unsigned compare with 18
        {0x12ab40,0xb9700ea2,0x540002e8}, // outside table -> none
        {0x12ab44,0xaa1c03e0,0x14000005}, // lookup -> 12ab58
        {0x12ab50,0x1400000c,0x14000006}, // Random -> common setup
        {0x12ab58,0xb9404fe9,0xb0005bc8},
        {0x12ab5c,0xb0005bc8,0x9131e108},
        {0x12ab60,0x9131e108,0xf8695901},
        {0x12ab64,0xf8695901,0xb40001c1}, // empty layer -> none
        {0x12ab68,0xb0005bc8,0xb0005bc8},
        {0x12ab9c,0xb0005bc8,0xb0005bc8},
        {0x12abb4,0xd0004d61,0xd0004d61},
        {0x12abb8,0x91077421,0x91077421});
    const char *thumbs=getenv("DIVAMIX_THUMBS");
    if(thumbs){
        LOG("[DivaMix+] custom song library active, %s thumbnail sets",thumbs);
        diva_thumbnails(m,atoi(thumbs));
    }
    diva_prepare_camera(m);
    uint32_t ret=0xd65f03c0u,nop=0xd503201fu,zero=0x52800000u,one=zero+32;
    // MikuMikuSwitchPlugin FTRestoration::init / extraFtGraphics.
    // Validate the entire lighting and blur group before changing any flags.
    if(DOPT(D_FT_LIGHT)==1 && DOPT(D_FT_FULL)==1)DCHANGE("Future Tone graphics",
        {0x20b7e0,0x900056a8,zero},{0x20b7e4,0xf9444908,ret},
        {0x20b940,0x900056a8,one},{0x20b944,0xf9444908,ret},
        {0x20c140,0xf0005688,zero},{0x20c144,0xf9444908,ret},
        {0x20c9f0,0xf0005689,one},{0x20c9f4,0xf9444929,ret},
        {0x20cab0,0xf0005688,zero},{0x20cab4,0xf9444908,ret},
        {0x20b098,0x320003e1,0x52800001},
        {0x20b800,0x900056a8,ret},{0x20b8c0,0x900056a8,ret},
        {0x20b910,0x900056a8,ret},{0x20b960,0x900056a8,ret},
        {0x20b990,0x900056a8,ret},{0x20c160,0xf0005688,ret},
        {0x20c430,0xf0005688,ret},{0x20c460,0xf0005688,ret},
        {0x20c630,0xf0005688,ret},{0x20c660,0xf0005688,ret},
        {0x20c870,0xf0005688,ret},{0x20c8c0,0xf0005688,ret},
        {0x20c910,0xf0005688,ret},{0x20c960,0xf0005688,ret},
        {0x20ca50,0xf0005688,ret},{0x20ca80,0xf0005688,ret},
        {0x20cad0,0xf0005688,ret},{0x20cb30,0xf0005688,ret},
        {0x20cb80,0xf0005688,ret},{0x20cc20,0xf0005688,ret},
        {0x20c7b0,0xf0005688,ret},{0x2146d0,0x5291f288,ret});
    // Both readers of the parsed -ui_ps4 mode. Retain the Switch song
    // database, platform assets and other command-line flags.
    if(DOPT(D_FT_UI)==1)DCHANGE("Future Tone UI preview",
        {0x201e08,0x39420d00,one},{0x201e40,0x39420d08,0x52800028});
    // FTRestoration.cpp shadow targets 1, 3 and 4. Keep the two filtered
    // 256px maps and the independent post-processing targets unchanged.
    int map=DOPT(D_SHADOW_MAP);
    const int ft_lite = DOPT(D_FT_LIGHT)==1 && DOPT(D_FT_FULL)!=1;
    // Keep skin shading active on the non-toon path. Reduce offscreen maps
    // instead of dropping the face pass. Explicit map sizes win.
    if(map<0 && ft_lite)map=512;
    if(map==512 || map==768){
        uint32_t w=0x52800001u+32u*map,h=w+1;
        DCHANGE("reduced shadow maps",
            {0x5e5dcc,0x321603e1,w},{0x5e5dd0,0x321603e2,h},
            {0x5e5e34,0x321603e1,w},{0x5e5e38,0x321603e2,h},
            {0x5e5e58,0x321603e1,w},{0x5e5e5c,0x321603e2,h});
    }
    int aa=DOPT(D_AA),filter=DOPT(D_FILTER);
    if(aa>=0 && aa<=2) DCHANGE("anti-aliasing",
        {0x20c590,0xf0005688,aa==1?one:zero},{0x20c594,0xf9444908,ret},
        {0x20c5e0,0xf0005688,aa==2?one:zero},{0x20c5e4,0xf9444908,ret});
    if(filter>=0 && filter<=5) {
        uint32_t mov=0x52800008u+32u*filter;
        DCHANGE("magnification filter",{0x4ac774,0xb959e288,mov},{0x4ac794,0xb959e288,mov},
                {0x4a1134,0x320007e8,mov},{0x4a1138,0x1a9f1508,nop});
    }
    if(DOPT(D_SSS)==1 || ft_lite)DCHANGE("subsurface scattering",{0x20b850,0x900056a8,one},{0x20b854,0xf9444908,ret});
    if(DOPT(D_TAA)==1)DCHANGE("temporal AA",
        {0x481b40,0x94007a40,nop},{0x20c3d0,0xf0005689,one},{0x20c3d4,0xf9444929,ret},
        {0x4a044c,0xb9000c01,0xb9000c08},{0x4abac0,0x2a1f03fa,0x5280003a},
        {0x4ac018,0x54001b40,nop},{0x4abff8,0xb9402ff7,0x52800037},{0x4abffc,0x34000097,nop},
        {0x4ac0bc,0x7100051f,0x52800049},{0x4ac0c0,0x1a88b2e8,0x4b080128},{0x4ac3fc,0x340000b7,nop},
        {0x4ac87c,0x710006bf,0x710007ff},{0x4ac8a4,0x710006bf,0x710007ff},
        {0x4ac8cc,0x710006bf,0x710007ff},{0x4ac904,0x710006bf,0x710007ff});
    if(DOPT(D_NOREF)==1)DCHANGE("reflections off",{0x62918c,0x1a9f07e8,0x2a1f03e8},{0x629194,0x97fb2c6f,nop});
    if(DOPT(D_NOSHADOW)==1)DCHANGE("shadows off",{0x4f4284,0x320003e9,0x52800009});
    if(DOPT(D_NOSELF)==1)DCHANGE("self shadows off",{0x450cf4,0x39026128,0x3902613f});
    if(DOPT(D_NODOF)==1)DCHANGE("depth of field off",{0x49ba30,0x12000028,ret},{0x49ba90,0xd2a82408,ret});
    for(int i=0;i<2;i++){
        uint32_t w=DOPT(i?D_REFRRES:D_REFRES),off=i?0xb28ca8:0xb28cbc;
        if(w==UINT32_MAX && ft_lite)w=256;
        if(w==256 || w==512 || w==1024)DCHANGE(i?"refraction size":"reflection size",{off,512,w},{off+4,256,w/2});
    }
    if(DOPT(D_LOGOS)==1)DCHANGE("skip logos",{0x77ac0,0xfc1a0fec,one},{0x77ac4,0x6d00abeb,ret});
    // ExPatch from patches.hpp. Only change the in-memory chart availability
    // getter for this exact revision, leaving the player's unlock flags intact.
    if(DOPT(D_DIFFICULTY)==1)DCHANGE("all chart difficulties",{0xca300,0x39447400,one},{0xca304,ret,ret});
    if(DOPT(D_LYRICS)==1 && !memcmp(m->base+0xad358c,".lyric.",7) && !memcmp(m->base+0xae87df,".lyric_",7))
        m->base[0xad358c]=m->base[0xae87df]=0;
    if(DOPT(D_JP)==1)DCHANGE("Japanese",{0x21c964,0xb94a4900,zero},{0x21c974,0xb94a4908,zero+8});
    if(DOPT(D_NOMV)==1)DCHANGE("no PV movies",{0x4ca9a0,0x9123c3e0,0x1400006a},{0x4cab54,0x54001021,0x14000081});
    if(DOPT(D_HANDS)==1)DCHANGE("hand scaling off",{0x185ec0,0xb4004a40,0x14000252});
    if(DOPT(D_CHALLENGE)==1)DCHANGE("challenge time",{0x18c124,0x1a9f07fa,0x320003fa},
        {0x18c144,0x71000d1f,0x7100011f},{0x18bbb8,0x71000d1f,0x7100011f});
    // MMSP US 1.0.6 patches.hpp: pv_db lyric limit (150 -> 1000) and AET effects limit (83 -> 256).
    DCHANGE("pv_db lyric limit 1000",{0x4c3a18,0xf1025a7f,0xf10fa27f});
    if(0x17b610+4<=m->file_image_len){
        uint32_t eff_orig=diva_word(m->base+0x17b610), eff_after=0x7103fd3f;
        LOG("[DivaMix+] AET effects limit 256 @ 0x17b610: 0x%08x -> 0x%08x",eff_orig,eff_after);
        memcpy(m->base+0x17b610,&eff_after,4);
        LOG("[DivaMix+] AET effects limit 256 applied");
    }
    // Verified US 1.0.6 (179265bd41f7781dac979e7770201124) MMSP module & customize-item ID cap removal + ng=1 hair fix.
    {
        typedef struct { uint32_t offset, after; } diva_u106_edit;
        static const diva_u106_edit mod_edits[]={
            {0x0c4d58,0x2a0103e8}, // ADDR_MOD_LIMIT_1 + 8
            {0x0c8250,0xb4000060}, // ADDR_MOD_LIMIT_2: cbz x0, +0xc
            {0x0c8254,0xb9400000}, // ldr w0, [x0]
            {0x0c8258,0xd65f03c0}, // ret
            {0x0c825c,0x2a1f03e0}, // mov w0, wzr
            {0x0c8260,0xd65f03c0}, // ret
            {0x0c4c2c,0xd503201f}, // ADDR_INLINE_MOD_LIMIT_1
            {0x0c6b90,0x2a0803e1}, // ADDR_INLINE_MOD_LIMIT_2
            {0x0c706c,0x2a1b03e9}, // ADDR_INLINE_MOD_LIMIT_3
            {0x0c72c8,0x2a1a03e9}, // ADDR_INLINE_MOD_LIMIT_4
            {0x76d8c4,0x2a0003f8}, // ADDR_COS_LIMIT_2
            {0x519ba0,0x2a1f03e9}, // ADDR_COS_LIMIT_3
            {0x519bb0,0x2a1403f7}, // ADDR_COS_LIMIT_3_CSEL_FIX
            {0x3bbf70,0x52800008}, // custom hairs with ng=1
        };
        int ok=1;
        for(size_t i=0;i<sizeof(mod_edits)/sizeof(*mod_edits);i++){
            if(mod_edits[i].offset+4>m->file_image_len){ok=0;break;}
        }
        if(ok){
            for(size_t i=0;i<sizeof(mod_edits)/sizeof(*mod_edits);i++){
                uint32_t orig=diva_word(m->base+mod_edits[i].offset);
                LOG("[DivaMix+] module/customize @ 0x%x: 0x%08x -> 0x%08x",mod_edits[i].offset,orig,mod_edits[i].after);
                memcpy(m->base+mod_edits[i].offset,&mod_edits[i].after,4);
            }
            LOG("[DivaMix+] module/customize ID limits removed");
        }else{
            LOG("[DivaMix+] module/customize ID limits skipped: out of bounds");
        }
    }
    // Shared RW->RX trampoline page for SpriteLoader 32K, StrArray, and PvLoader hooks.
    uint8_t *hook_page=NULL;
    size_t hook_used=0;
    const size_t hook_cap=8192;
    {
        uint8_t *hint=(uint8_t*)(((uintptr_t)m->base-0x10000)&~0xfffULL);
        hook_page=(uint8_t*)mmap(hint,hook_cap,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);
        if(hook_page==MAP_FAILED){
            hook_page=NULL;
            LOG("[DivaMix+] hook trampoline page mmap failed");
        }else{
            intptr_t d0=(intptr_t)hook_page-(intptr_t)(m->base+0x9fad40);
            intptr_t d1=(intptr_t)hook_page-(intptr_t)m->base;
            if(d0<-0x07f00000 || d0>0x07f00000 || d1<-0x07f00000 || d1>0x07f00000){
                munmap(hook_page,hook_cap);
                hook_page=NULL;
                LOG("[DivaMix+] hook trampoline page out of +/-128MB branch range");
            }
        }
    }
    // Verified US 1.0.6 MMSP SpriteLoader: 4096 -> 32768 spritesets + SpriteFixupHook @ 0x61c91c.
    if(!getenv("DIVAMIX_DISABLE_SPRITE_32K") && hook_page && hook_used+64<=hook_cap){
        const uint32_t site=0x61c91c;
        uint32_t orig_insn=diva_word(m->base+site);
        uint8_t *tramp=hook_page+hook_used;
        uint32_t code[]={
            0xa9bf2fea, // stp x10, x11, [sp, #-16]!
            0x12040d2a, // and w10, w9, #0xf0000000
            0x531d714a, // lsl w10, w10, #3
            0x12006d29, // and w9, w9, #0x0fffffff
            0x2a0a0129, // orr w9, w9, w10
            0xa8c12fea, // ldp x10, x11, [sp], #16
            orig_insn,  // displaced instruction at 0x61c91c
            0x58000050, // ldr x16, #8
            0xd61f0200, // br x16
        };
        uintptr_t ret_addr=(uintptr_t)(m->base+site+4);
        memcpy(tramp,code,sizeof code);
        memcpy(tramp+sizeof code,&ret_addr,sizeof ret_addr);
        hook_used+=sizeof code+sizeof ret_addr;
        intptr_t delta=(intptr_t)tramp-(intptr_t)(m->base+site);
        uint32_t b_tramp=0x14000000u|(((uint32_t)delta>>2)&0x03ffffffu);
        memcpy(m->base+site,&b_tramp,4);
        LOG("[DivaMix+] SpriteFixupHook @ 0x%x: 0x%08x -> tramp %p",site,orig_insn,(void*)tramp);
        typedef struct { uint32_t offset, after; } diva_spr_edit;
        static const diva_spr_edit spr_edits[]={
            {0x1dd128,0x12003901}, // and w1, w8, #0x7fff
            {0x618d6c,0x53107aa8}, // ubfx w8, w21, #16, #15
            {0x61c3a8,0x53107829}, // ubfx w9, w1, #16, #15
            {0x61c43c,0x53107829}, // ubfx w9, w1, #16, #15
            {0x61c508,0x53107829}, // ubfx w9, w1, #16, #15
            {0x618df8,0x12010109}, // and w9, w8, #0x80000000
            {0x618dfc,0x320103ea}, // mov w10, #0x80000000
            {0x618f90,0x320103ea}, // mov w10, #0x80000000
            {0x61ddd4,0x32010116}, // orr w22, w8, #0x80000000
            {0x614e20,0x3201014a}, // orr w10, w10, #0x80000000
            {0x6150d0,0x531f7c29}, // lsr w9, w1, #0x1f
            {0x61c404,0x531f7c29}, // lsr w9, w1, #0x1f
            {0x61c47c,0x531f7c2a}, // lsr w10, w1, #0x1f
        };
        for(size_t i=0;i<sizeof(spr_edits)/sizeof(*spr_edits);i++){
            uint32_t orig=diva_word(m->base+spr_edits[i].offset);
            LOG("[DivaMix+] spriteset @ 0x%x: 0x%08x -> 0x%08x",spr_edits[i].offset,orig,spr_edits[i].after);
            memcpy(m->base+spr_edits[i].offset,&spr_edits[i].after,4);
        }
        LOG("[DivaMix+] spriteset limit 32768 applied");
    }
    // Verified US 1.0.6 MMSP StrArray hooks (ADDR_LOAD_STR_ARRAY 0x15d110, ADDR_GET_STR 0x15d380 + 6 call sites).
    if(!getenv("DIVAMIX_DISABLE_STR_ARRAY") && hook_page && hook_used+512<=hook_cap){
        diva_str_init_hooks(m,hook_page,&hook_used);
    }
    // Verified US 1.0.6 MMSP PvLoader unlimited song IDs (IfCheck jumps, truncation fixes, and pv_db scanner).
    if(!getenv("DIVAMIX_DISABLE_PV_LOADER") && hook_page && hook_used+512<=hook_cap){
        diva_pv_init_hooks(m,hook_page,&hook_used);
    }
    if(hook_page){
        __builtin___clear_cache((char*)hook_page,(char*)hook_page+hook_used);
        if(mprotect(hook_page,hook_cap,PROT_READ|PROT_EXEC)!=0){
            LOG("[DivaMix+] warning: hook_page mprotect PROT_EXEC failed");
        }
    }
    LOG("[DivaMix+] US 1.0.6 graphics adapter ready");
}
#undef DCHANGE
static uintptr_t diva_addr(uint8_t *p) { uintptr_t v; memcpy(&v,p,sizeof(v));return v; }
static uint8_t *diva_data(uintptr_t p,size_t bytes) {
    uintptr_t base=(uintptr_t)diva_main;
    if((p&3) || p<base+0xc9d000 || p>base+0xbea0c000-bytes)return NULL;
    return (uint8_t*)p;
}
// One owner for game data, the guest presentation thread. Restore the last
// game-supplied value on reset, including changes made between songs.
typedef struct { uint8_t *address; uint32_t original,applied; } diva_setting;
static diva_setting diva_live[24];
static int diva_set(int slot,uint8_t *p,int enabled,uint32_t value) {
    diva_setting *s=&diva_live[slot];
    uint32_t old=diva_word(p);
    if(!enabled) {
        if(s->address!=p)return 0;
        s->address=NULL;
        if(old!=s->applied)return 0;
        value=s->original;
    } else {
        if(s->address!=p || old!=s->applied)s->original=old;
        s->address=p; s->applied=value;
    }
    if(old==value)return 0;
    memcpy(p,&value,4);return 1;
}
static uint32_t diva_float(float f) { uint32_t n;memcpy(&n,&f,4);return n; }
// Read the US 1.0.6 scene on the game thread only (PluginHelpUi.cpp).
// The touch and Vulkan threads only consume the published flag.
static _Atomic int diva_menu_faces=1;
static _Atomic int diva_in_round,diva_manual_faces;
int diva_touch_faces(void) {return atomic_load(&diva_menu_faces) || atomic_load(&diva_manual_faces);}
int diva_round(void) {return atomic_load(&diva_in_round);}
void diva_toggle_faces(void) {atomic_fetch_xor(&diva_manual_faces,1);}
#include "diva_camera.inc"
void diva_plugin_frame(void) {
    uint8_t *b=diva_main;
    if(!b)return;
    if(!diva_valid) {
        if(diva_addr(b+0xcdf890)!=(uintptr_t)(b+0x4d488000) ||
           diva_addr(b+0xce1ae8)!=(uintptr_t)(b+0xb2e8b8e8))return;
        // FT's scrolling rows and its fixed header use the same half-star
        // names. A null name selects the entire AET composition on this port.
        // Fill only empty slots, after the game's labels have been loaded.
        if(DOPT(D_FT_UI)==1){
            uint8_t *stars=b+0xca3c78;
            uintptr_t blank=(uintptr_t)(b+0xad81dd),first=diva_addr(stars+16),last=diva_addr(stars+160);
            if(first>=(uintptr_t)b && first<(uintptr_t)(b+0xc9d000-16) &&
               last>=(uintptr_t)b && last<(uintptr_t)(b+0xc9d000-16) &&
               !strcmp((char *)first,"level_star_01") && !strcmp((char *)last,"level_star_10") &&
               !strcmp((char *)blank,"level_star_none")){
                int count=0;
                for(int i=0;i<2;i++)if(!diva_addr(stars+8*i)){
                    memcpy(stars+8*i,&blank,sizeof blank);count++;
                }
                LOG("[DivaMix+] FT unavailable chart labels filled: %d",count);
            }else LOG("[DivaMix+] FT star table did not match");
        }
        diva_valid=1;
        LOG("[DivaMix+] verified render and resolution tables");
    }
    static uint32_t previous=~0u, previous_sub=~0u;
    uint32_t scene=diva_word(b+0xb2b92640), sub=diva_word(b+0xb2b9265c);
    int round_active=(scene==2 || scene==10) && sub==7;
    // The game's own pause menu shares the gameplay scene (freecam.cpp).
    static int was_paused;
    int paused=round_active && diva_word(b+0xbe9b1048)==3;
    int watch=round_active && diva_word(b+0x4d285858)==1 &&
        diva_word(b+0x4d2c9990)==3 && diva_word(b+0xb2e1bbcc)!=1;
    float *view=(float*)diva_data((uintptr_t)(b+0xb2c7b818),8*sizeof(float));
    diva_pv_frame(view,watch && view,paused);
    uint32_t manual=diva_camera_supported && watch && view && (atomic_load(&diva_pv)&DIVA_CAM)!=0;
    if(atomic_exchange(&diva_manual_shot,manual)!=manual)
        LOG("[DivaMix+] PV shot %s",manual?"manual":"scripted");
    if(scene!=previous || sub!=previous_sub || paused!=was_paused){
        was_paused=paused;
        atomic_store(&diva_manual_faces,0);
        atomic_store(&diva_in_round,round_active && !paused);
        previous=scene; previous_sub=sub;
        // Selection is 2/5 and a live round is 2/7 on US 1.0.6.
        int faces=!round_active || paused;
        atomic_store(&diva_menu_faces,faces);
        LOG("[DivaMix+] scene %u/%u, touch menu buttons %s",scene,sub,faces?"on":"off");
    }
    uint8_t *table=b+0x4d488000ULL+0x65708f90ULL;
    // US plugin RandomInitHook. The menu and shader preferences are independent.
    // Only the explicit FT shading option requests the non-toon profile.
    static int reported=-1; static uint32_t reported_scene=~0u;
    uint8_t *config=diva_data(diva_addr(b+0xcdf838),0x80);
    int ft=DOPT(D_FT_LIGHT)==1;
    if(config && config[0x7f]<=1 && diva_word(table)<=1){
        if(ft){
            config[0x7f]=1;
            diva_set(16,table,1,0);
            // Keep the FT material flags independent of output height and shadow-map size.
            // Heavy blur and postprocessing remain exclusive to Extra FT effects.
            diva_set(17,table+4,1,0x00b0811a);
        }
        // FTRestoration: native -aa. Keep SSAA independent of the FT look.
        if(DOPT(D_SSAA)==1 && diva_word(config+0x28)<=1)
            diva_set(18,config+0x28,1,1);
        if(reported!=ft || scene!=reported_scene){
            LOG("[DivaMix+] extra FT %d, SSAA requested %d, native aa %u", DOPT(D_FT_FULL)==1,DOPT(D_SSAA)==1,diva_word(config+0x28));
            LOG("[DivaMix+] character shading %s, no_npr %d, ADP %u, graphics flags %08x",
                ft?"Future Tone":"game default",config[0x7f],diva_word(table),diva_word(table+4));
            reported=ft; reported_scene=scene;
        }
    }
    int scale=DOPT(D_SCALE),fixed=scale>=300 && scale<1000;
    for(int i=0;i<5;i++)diva_set(1+i,table+0xec+4*i,fixed,diva_float(scale*.001f));
    int sh=DOPT(D_SHADOW),re=DOPT(D_REFLECT);
    diva_set(6,table+0x100,sh>=0 && sh<=100,diva_float(sh*.01f));
    diva_set(7,table+0x108,re>=0 && re<=100,diva_float(re*.01f));
    if(DOPT(D_NOSHADOW)==1){b[0xb2e95308]=0;b[0xb2e94498]=0;}
    if(DOPT(D_NODOF)==1){b[0xb2e8b968]=1;b[0xb2e8b8f4]=0;}
    uint8_t *render=diva_data(diva_addr(b+0xb2e8b8e8),0x1a48);
    static int last=-2,ready;
    if(last!=scale || ready!=(render!=NULL)){
        last=scale;ready=render!=NULL;
        LOG("[DivaMix+] stage scale %d/1000 (-1 = game), post-process context %s",last,ready?"ready":"pending");
    }
    if(!render)return;
    int tone=DOPT(D_TONE);
    int dirty=diva_set(8,render+0x19c4,tone>=0 && tone<=3,(uint32_t)tone);
    // Verified against 1.0.6 setters. Gamma is at 19d4, not the UI readback field.
    static const unsigned offsets[]={0x19c8,0x19d4,0x17f4,0x1a14,0x1a18,0x1a1c};
    static const int keys[]={D_EXP,D_GAMMA,D_SAT,D_SUB,D_EDGE,D_MIN};
    static const int limits[]={500,300,100,100,100,100};
    for(int i=0;i<6;i++) {
        int v=DOPT(keys[i]);
        dirty|=diva_set(9+i,render+offsets[i],v>=0 && v<=limits[i],diva_float(v*.01f));
    }
    uint8_t *ctx=diva_data(diva_addr(render+0x1a40),0xb74);
    int pse=DOPT(D_PSE);
    if(ctx)dirty|=diva_set(15,ctx+0xb70,pse>=0 && pse<=100,diva_float(pse*.01f));
    if(dirty) {
        uint32_t refresh=1;memcpy(render+0x1288,&refresh,4);memcpy(render+0x1a3c,&refresh,4);
    }
}

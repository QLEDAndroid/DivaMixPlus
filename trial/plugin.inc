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
      D_LOGOS,D_LYRICS,D_JP,D_NOMV,D_HANDS,D_CHALLENGE,D_DIM,D_DIFFICULTY,D_SHADOW_MAP,D_FT_UI,D_FT_LIGHT,D_FT_FULL,D_SSAA,D_AUTO_EXP,D_BLOOM,D_FLARE,D_COUNT};
static _Atomic int diva_options[D_COUNT];
static uint8_t *diva_main;
static int diva_valid;
#define DOPT(k) atomic_load_explicit(&diva_options[k],memory_order_relaxed)
static _Atomic int g_diva_autoplay, g_diva_autoplay_init, g_diva_back_mv;
static _Atomic int g_diva_ps_layout = -1;
__attribute__((weak)) void dm_overlay_theme_reload(void) {}
__attribute__((weak)) void diva_rec_on_round(int active) { (void)active; }
int diva_autoplay_get(void) {
    if(!atomic_load_explicit(&g_diva_autoplay_init,memory_order_acquire)){
        const char *e=getenv("DIVAMIX_AUTOPLAY");
        atomic_store_explicit(&g_diva_autoplay,(e && atoi(e)==1)?1:0,memory_order_relaxed);
        atomic_store_explicit(&g_diva_autoplay_init,1,memory_order_release);
    }
    return atomic_load_explicit(&g_diva_autoplay,memory_order_relaxed)!=0;
}
void diva_autoplay_set(int on) {
    atomic_store_explicit(&g_diva_autoplay,on?1:0,memory_order_relaxed);
    atomic_store_explicit(&g_diva_autoplay_init,1,memory_order_release);
    LOG("[DivaMix+] Auto-play %s (pause menu)",on?"enabled":"disabled");
}
int diva_ps_layout_active(void) {
    int v=atomic_load_explicit(&g_diva_ps_layout,memory_order_relaxed);
    if(v<0){
        const char *e=getenv("DIVAMIX_PS_LAYOUT");
        v=(e && atoi(e)==1)?1:0;
        atomic_store_explicit(&g_diva_ps_layout,v,memory_order_relaxed);
    }
    return v;
}
JNIEXPORT void JNICALL Java_org_megamix_launcher_PluginSettings_configureLive(
        JNIEnv *env,jclass klass,jint auto_play,jint back_mv,jint ps_layout) {
    (void)env; (void)klass;
    atomic_store_explicit(&g_diva_autoplay,auto_play?1:0,memory_order_relaxed);
    atomic_store_explicit(&g_diva_autoplay_init,1,memory_order_release);
    atomic_store_explicit(&g_diva_back_mv,back_mv?1:0,memory_order_relaxed);
    int prev_ps=atomic_exchange_explicit(&g_diva_ps_layout,ps_layout?1:0,memory_order_relaxed);
    if(prev_ps!=(ps_layout?1:0))dm_overlay_theme_reload();
    LOG("[DivaMix+] live settings updated: autoplay=%d back_mv=%d ps_layout=%d",
        auto_play?1:0,back_mv?1:0,ps_layout?1:0);
}
JNIEXPORT void JNICALL Java_org_megamix_launcher_PluginSettings_configure(
        JNIEnv *env,jclass klass,jintArray settings) {
    (void)klass;
    if(!settings || (*env)->GetArrayLength(env,settings)!=D_COUNT)return;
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
    if(count<=0 || count>21)return;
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
    if(cur>0x9fafe0)return;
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
// ---- Generic ARM64 instruction relocator, trampoline & inline hook helpers ----
static int diva_is_pcrel_unhandled(uint32_t insn){
    return (insn&0x7e000000u)==0x34000000u || (insn&0x7e000000u)==0x36000000u ||
           (insn&0xff000010u)==0x54000000u || (insn&0x3b000000u)==0x18000000u ||
           (insn&0xfc000000u)==0x94000000u;
}
static size_t diva_emit_mov64(uint32_t *out,uint32_t rd,uint64_t val){
    out[0]=0xd2800000u|(((uint32_t)(val&0xffffu))<<5)|rd;
    out[1]=0xf2a00000u|(((uint32_t)((val>>16)&0xffffu))<<5)|rd;
    out[2]=0xf2c00000u|(((uint32_t)((val>>32)&0xffffu))<<5)|rd;
    if(val>>48){
        out[3]=0xf2e00000u|(((uint32_t)((val>>48)&0xffffu))<<5)|rd;
        return 4;
    }
    return 3;
}
static size_t diva_emit_reloc(uint32_t *out,uint32_t insn,uintptr_t pc_orig){
    if((insn&0x9f000000u)==0x90000000u){
        uint32_t rd=insn&31u;
        uint64_t immlo=(insn>>29)&3u, immhi=(insn>>5)&0x7ffffu;
        int64_t imm=(int64_t)(((immhi<<2)|immlo)<<43)>>43;
        uint64_t page=((uint64_t)pc_orig&~0xfffULL)+(uint64_t)(imm<<12);
        return diva_emit_mov64(out,rd,page);
    }
    if((insn&0x9f000000u)==0x10000000u){
        uint32_t rd=insn&31u;
        uint64_t immlo=(insn>>29)&3u, immhi=(insn>>5)&0x7ffffu;
        int64_t imm=(int64_t)(((immhi<<2)|immlo)<<43)>>43;
        uint64_t addr=(uint64_t)pc_orig+(uint64_t)imm;
        return diva_emit_mov64(out,rd,addr);
    }
    out[0]=insn;
    return 1;
}
static int diva_hook_trampoline(module_t *m,uint8_t *hp,size_t *hu,size_t cap,uint32_t site,void *hook_fn,void **orig_out){
    if(!hp || *hu+88>cap || site+4>m->file_image_len)return 0;
    *hu=(*hu+7)&~(size_t)7;
    uint32_t orig_insn=diva_word(m->base+site);
    if(orig_out){
        if((orig_insn&0xfc000000u)==0x14000000u){
            int64_t imm26=(int64_t)((uint64_t)(orig_insn&0x03ffffffu)<<38)>>38;
            *orig_out=(void*)(m->base+site+(imm26<<2));
        }else{
            if(diva_is_pcrel_unhandled(orig_insn)){
                LOG("[DivaMix+] skipping trampoline: unhandled PC-rel insn 0x%08x @ 0x%x",orig_insn,site);
                return 0;
            }
            uint8_t *os=hp+*hu;
            uint32_t oc[10];
            size_t k=diva_emit_reloc(oc,orig_insn,(uintptr_t)(m->base+site));
            size_t lit_idx=(k+2+1)&~(size_t)1;
            oc[k]=0x58000010u|(((uint32_t)(lit_idx-k))<<5);
            oc[k+1]=0xd61f0200u;
            if((k+2)&1)oc[k+2]=0xd503201fu;
            uintptr_t ra=(uintptr_t)(m->base+site+4);
            memcpy(os,oc,lit_idx*4); memcpy(os+lit_idx*4,&ra,sizeof ra);
            *hu+=lit_idx*4+sizeof ra;
            *orig_out=(void*)os;
        }
    }
    uint8_t *tr=hp+*hu;
    uint32_t tc[]={0x58000050,0xd61f0200};
    uintptr_t fn=(uintptr_t)hook_fn;
    memcpy(tr,tc,sizeof tc); memcpy(tr+sizeof tc,&fn,sizeof fn);
    *hu+=sizeof tc+sizeof fn;
    intptr_t d=(intptr_t)tr-(intptr_t)(m->base+site);
    if(d<-0x07f00000 || d>0x07f00000)return 0;
    uint32_t b=0x14000000u|(((uint32_t)d>>2)&0x03ffffffu);
    memcpy(m->base+site,&b,4);
    return 1;
}
static int diva_hook_inline(module_t *m,uint8_t *hp,size_t *hu,size_t cap,uint32_t site,void (*cb)(uint64_t *regs),int nop_orig){
    if(!hp || *hu+304>cap || site+4>m->file_image_len)return 0;
    *hu=(*hu+7)&~(size_t)7;
    uint32_t orig_insn=nop_orig?0xd503201fu:diva_word(m->base+site);
    if(!nop_orig && ((orig_insn&0xfc000000u)==0x14000000u || diva_is_pcrel_unhandled(orig_insn))){
        LOG("[DivaMix+] skipping inline hook: unhandled PC-rel insn 0x%08x @ 0x%x",orig_insn,site);
        return 0;
    }
    uint8_t *st=hp+*hu;
    // Save q0..q7 (128B), x0..x30 (256B), and NZCV (in callee-saved x19) around C callback.
    uint32_t c[64]={
        0xd10203ff, 0xad0007e0, 0xad010fe2, 0xad0217e4, 0xad031fe6,
        0xd10403ff, 0xa90007e0, 0xa9010fe2, 0xa90217e4, 0xa9031fe6, 0xa90427e8,
        0xa9052fea, 0xa90637ec, 0xa9073fee, 0xa90847f0, 0xa9094ff2, 0xa90a57f4,
        0xa90b5ff6, 0xa90c67f8, 0xa90d6ffa, 0xa90e77fc, 0x910603e8, 0xa90f23fe,
        0xd53b4213, 0x910003e0, 0,          0xd63f0200, 0xd51b4213,
        0xf9407bfe, 0xa94e77fc, 0xa94d6ffa,
        0xa94c67f8, 0xa94b5ff6, 0xa94a57f4, 0xa9494ff2, 0xa94847f0, 0xa9473fee,
        0xa94637ec, 0xa9452fea, 0xa94427e8, 0xa9431fe6, 0xa94217e4, 0xa9410fe2,
        0xa94007e0, 0x910403ff,
        0xad431fe6, 0xad4217e4, 0xad410fe2, 0xad4007e0, 0x910203ff,
    };
    size_t k=50;
    k+=diva_emit_reloc(c+k,orig_insn,(uintptr_t)(m->base+site));
    size_t br_idx=k;
    size_t lit_idx=(k+2+1)&~(size_t)1;
    c[25]=0x58000010u|(((uint32_t)(lit_idx-25))<<5);
    c[br_idx]=0x58000010u|(((uint32_t)(lit_idx+2-br_idx))<<5);
    c[br_idx+1]=0xd61f0200u;
    if((br_idx+2)&1)c[br_idx+2]=0xd503201fu;
    uintptr_t fns[2]={(uintptr_t)cb,(uintptr_t)(m->base+site+4)};
    memcpy(st,c,lit_idx*4); memcpy(st+lit_idx*4,fns,sizeof fns);
    *hu+=lit_idx*4+sizeof fns;
    intptr_t d=(intptr_t)st-(intptr_t)(m->base+site);
    if(d<-0x07f00000 || d>0x07f00000)return 0;
    uint32_t b=0x14000000u|(((uint32_t)d>>2)&0x03ffffffu);
    memcpy(m->base+site,&b,4);
    return 1;
}
static void diva_str_cb_b1(uint64_t *r){r[0]=(uint64_t)(uintptr_t)diva_str_resolve((int32_t)r[0],1,(int32_t)r[8]);}
static void diva_str_cb_b2(uint64_t *r){r[0]=(uint64_t)(uintptr_t)diva_str_resolve((int32_t)r[0],2,(int32_t)r[8]);}
static void diva_str_cb_b3(uint64_t *r){r[0]=(uint64_t)(uintptr_t)diva_str_resolve((int32_t)r[0],3,(int32_t)r[8]);}
static void diva_str_cb_b4(uint64_t *r){r[0]=(uint64_t)(uintptr_t)diva_str_resolve((int32_t)r[0],4,(int32_t)r[8]);}
static void diva_str_cb_b5(uint64_t *r){r[0]=(uint64_t)(uintptr_t)diva_str_resolve((int32_t)r[0],5,(int32_t)r[8]);}
static void diva_str_cb_b6(uint64_t *r){r[0]=(uint64_t)(uintptr_t)diva_str_resolve((int32_t)r[0],6,(int32_t)r[8]);}
static void diva_str_init_hooks(module_t *m,uint8_t *hook_page,size_t *hook_used,size_t cap){
    const uint32_t load_off=0x15d110, get_off=0x15d380;
    LOG("[DivaMix+] StrArray @ 0x%x=0x%08x, 0x%x=0x%08x",load_off,diva_word(m->base+load_off),get_off,diva_word(m->base+get_off));
    int ok=1;
    ok&=diva_hook_trampoline(m,hook_page,hook_used,cap,load_off,(void*)diva_load_str_array_hook,(void**)&diva_orig_load_str_array);
    ok&=diva_hook_trampoline(m,hook_page,hook_used,cap,get_off,(void*)diva_get_str_hook,(void**)&diva_orig_get_str);
    static const struct { uint32_t site; void (*cb)(uint64_t *); } sites[]={
        {0x3c3fd8,diva_str_cb_b1},{0x3bbda0,diva_str_cb_b2},{0x3b5b1c,diva_str_cb_b3},
        {0x3db664,diva_str_cb_b4},{0x3b76fc,diva_str_cb_b5},{0x3d9bd4,diva_str_cb_b6}
    };
    for(size_t i=0;i<sizeof(sites)/sizeof(*sites);i++){
        LOG("[DivaMix+] StrArray site @ 0x%x: orig=0x%08x",sites[i].site,diva_word(m->base+sites[i].site));
        ok&=diva_hook_inline(m,hook_page,hook_used,cap,sites[i].site,sites[i].cb,1);
    }
    LOG("[DivaMix+] StrArray hooks %s @ 0x%x, 0x%x + 6 call sites",ok?"installed":"partial",load_off,get_off);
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
static void diva_pv_parse_start_cb(uint64_t *r){
    diva_pv_parse_start((const char*)(uintptr_t)r[21],(size_t)r[22]);
}
static void diva_pv_loop_next_cb(uint64_t *r){
    r[21]=diva_pv_loop_next();
}
static void diva_pv_init_hooks(module_t *m,uint8_t *hook_page,size_t *hook_used,size_t cap){
    typedef struct { uint32_t offset, after; } diva_pv_edit;
    static const diva_pv_edit pv_edits[]={
        {0x4c1274,0x310006bf},{0x4c1344,0x310006bf},{0x4c1264,0x36000068},
        {0x4c1270,0xd503201f},{0x4c1340,0xd503201f},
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
    int ok=1;
    // PvLoaderParseStart @ 0x4c1180
    ok&=diva_hook_inline(m,hook_page,hook_used,cap,0x4c1180,diva_pv_parse_start_cb,0);
    // PvLoaderLoopInit (0x4c1190, displaced insn NOP'd), PvLoaderParseLoop1 (0x4c1338), PvLoaderParseLoop2 (0x4c1260)
    static const uint32_t loop_sites[]={0x4c1190,0x4c1338,0x4c1260};
    for(size_t i=0;i<3;i++){
        if(loop_sites[i]==0x4c1190){
            LOG("[DivaMix+] PvLoader @ 0x%x: 0x%08x -> 0xd503201f (inline hook)",loop_sites[i],diva_word(m->base+loop_sites[i]));
        }
        ok&=diva_hook_inline(m,hook_page,hook_used,cap,loop_sites[i],diva_pv_loop_next_cb,loop_sites[i]==0x4c1190?1:0);
    }
    LOG("[DivaMix+] PvLoader unlimited song patches %s",ok?"applied":"partially skipped");
}
// ---- MMSP MemoryHooks (pool unification + TexDb/ObjDb O(MaxID) fix) ----
static void *(*diva_std_alloc)(void *,size_t);
static void *(*diva_std_alloc_align)(void *,size_t,size_t);
static size_t (*diva_std_getsize)(void *,const void *);
static void (*diva_sega_free_fn)(void *);
static void *(*diva_orig_heap_disp)(uint32_t,size_t,const char *);
static void *(*diva_orig_malloc)(size_t);
static void *(*diva_orig_calloc)(size_t,size_t);
static void *(*diva_orig_realloc)(void *,size_t);
static void *(*diva_orig_memalign)(size_t,size_t);
static void *(*diva_orig_aligned)(size_t,size_t);
static void *(*diva_orig_res_alloc)(size_t);
static void *(*diva_orig_vtable_alloc)(uintptr_t,size_t,size_t,uintptr_t);
static void (*diva_orig_free)(void *);
static void diva_ensure_sdk_allocs(void){
    if(!diva_std_alloc)diva_std_alloc=guest_sym("_ZN2nn3mem17StandardAllocator8AllocateEm");
    if(!diva_std_alloc_align)diva_std_alloc_align=guest_sym("_ZN2nn3mem17StandardAllocator8AllocateEmm");
    if(!diva_std_getsize)diva_std_getsize=guest_sym("_ZNK2nn3mem17StandardAllocator9GetSizeOfEPKv");
    if(!diva_sega_free_fn && diva_main)diva_sega_free_fn=(void(*)(void*))(diva_main+0x0004bdf0);
}
static void *diva_rescue_pool(size_t size,size_t align){
    if(!size || !diva_main)return NULL;
    diva_ensure_sdk_allocs();
    uint8_t *large=diva_main+0x4d0eb000, *small=diva_main+0x4d0eb048;
    uint8_t *pool=(size>0x20000)?small:large;
    if(*(const uint32_t*)pool==0)return NULL;
    if(align>8 && diva_std_alloc_align)return diva_std_alloc_align(pool,size,align);
    if(diva_std_alloc)return diva_std_alloc(pool,size);
    return NULL;
}
static void *diva_hook_heap_disp(uint32_t cat,size_t sz,const char *tag){
    void *p=diva_orig_heap_disp(cat,sz,tag);
    return (!p && sz>0)?diva_rescue_pool(sz,8):p;
}
static void *diva_hook_malloc(size_t sz){
    void *p=diva_orig_malloc(sz);
    return (!p && sz>0)?diva_rescue_pool(sz,8):p;
}
static void *diva_hook_calloc(size_t cnt,size_t sz){
    void *p=diva_orig_calloc(cnt,sz);
    size_t total=0;
    if(!p && cnt && sz && !__builtin_mul_overflow(cnt,sz,&total)){
        p=diva_rescue_pool(total,8);
        if(p)memset(p,0,total);
    }
    return p;
}
static void *diva_hook_memalign(size_t sz,size_t align){
    void *p=diva_orig_memalign(sz,align);
    return (!p && sz>0)?diva_rescue_pool(sz,align):p;
}
static void *diva_hook_aligned(size_t sz,size_t align){
    void *p=diva_orig_aligned(sz,align);
    return (!p && sz>0)?diva_rescue_pool(sz,align):p;
}
static void *diva_hook_res_alloc(size_t sz){
    void *p=diva_orig_res_alloc(sz);
    return (!p && sz>0)?diva_rescue_pool(sz,8):p;
}
static void *diva_hook_vtable_alloc(uintptr_t iface,size_t sz,size_t p2,uintptr_t p3){
    void *p=diva_orig_vtable_alloc(iface,sz,p2,p3);
    return (!p && sz>0)?diva_rescue_pool(sz,8):p;
}
static void *diva_hook_realloc(void *old_ptr,size_t new_sz){
    void *p=diva_orig_realloc(old_ptr,new_sz);
    if(!p && new_sz>0){
        if(!old_ptr)return diva_rescue_pool(new_sz,8);
        size_t osz=0;
        if(diva_std_getsize && diva_main){
            void *large=diva_main+0x4d0eb000, *small=diva_main+0x4d0eb048;
            if(*(const uint32_t*)large)osz=diva_std_getsize(large,old_ptr);
            if(!osz && *(const uint32_t*)small)osz=diva_std_getsize(small,old_ptr);
        }
        if(osz==0)return NULL;
        p=diva_rescue_pool(new_sz,8);
        if(p){
            size_t copy=osz<new_sz?osz:new_sz;
            memcpy(p,old_ptr,copy);
            if(diva_orig_free)diva_orig_free(old_ptr);
        }
    }
    return p;
}
static void diva_hook_free(void *ptr){
    if(ptr && diva_orig_free)diva_orig_free(ptr);
}
static uint32_t *diva_tex_restore, *diva_obj_restore;
static size_t diva_tex_restore_n, diva_obj_restore_n;
static int diva_u32_cmp(const void *a,const void *b){
    uint32_t x=*(const uint32_t*)a, y=*(const uint32_t*)b;
    return x<y?-1:(x>y?1:0);
}
static void diva_tex_presort(uint64_t *regs){
    free(diva_tex_restore); diva_tex_restore=NULL; diva_tex_restore_n=0;
    typedef struct { uint32_t id, pad0; uint64_t ptr; } tex_ent;
    typedef struct { uint32_t count, pad0; tex_ent *entries; } tex_db;
    tex_db **list=*(tex_db***)(uintptr_t)(regs[31]+0x20);
    uint32_t dbc=(uint32_t)regs[21];
    if(!list || !dbc)return;
    size_t total=0;
    for(uint32_t d=0;d<dbc;d++)if(list[d] && list[d]->entries)total+=list[d]->count;
    if(!total)return;
    uint32_t *ids=malloc(total*sizeof *ids);
    if(!ids)return;
    size_t n=0;
    for(uint32_t d=0;d<dbc;d++)if(list[d] && list[d]->entries){
        for(uint32_t e=0;e<list[d]->count;e++)ids[n++]=list[d]->entries[e].id;
    }
    qsort(ids,n,sizeof *ids,diva_u32_cmp);
    size_t u=0;
    for(size_t i=0;i<n;i++)if(u==0 || ids[i]!=ids[u-1])ids[u++]=ids[i];
    diva_tex_restore=ids; diva_tex_restore_n=u;
    LOG("[DivaMix+] TexDb presort: dbs=%u total=%zu unique=%zu maxId=0x%x", dbc, n, u, u ? ids[u-1] : 0u);
    for(uint32_t d=0;d<dbc;d++)if(list[d] && list[d]->entries){
        for(uint32_t e=0;e<list[d]->count;e++){
            uint32_t *hit=bsearch(&list[d]->entries[e].id,ids,u,sizeof *ids,diva_u32_cmp);
            if(hit)list[d]->entries[e].id=(uint32_t)(hit-ids);
        }
    }
}
static void diva_tex_postsort(uint64_t *regs){
    if(!diva_tex_restore || !diva_tex_restore_n)return;
    typedef struct { uint32_t id, pad0; uint64_t ptr; } tex_ent;
    tex_ent **sorted=(tex_ent**)(uintptr_t)regs[23];
    uint32_t u=(uint32_t)regs[25];
    if(sorted && u){
        for(uint32_t i=0;i<u;i++)if(sorted[i] && sorted[i]->id<diva_tex_restore_n){
            sorted[i]->id=diva_tex_restore[sorted[i]->id];
        }
    }
    free(diva_tex_restore); diva_tex_restore=NULL; diva_tex_restore_n=0;
}
static void diva_obj_presort(uint64_t *regs){
    free(diva_obj_restore); diva_obj_restore=NULL; diva_obj_restore_n=0;
    typedef struct { uint8_t p0[0x10]; uint32_t id; uint8_t p1[0x44]; } obj_ent;
    typedef struct { uint32_t count, pad0; obj_ent *entries; uint8_t p2[0x18]; } obj_db;
    obj_db **list=*(obj_db***)(uintptr_t)(regs[31]+0x58);
    uint32_t dbc=*(uint32_t*)(uintptr_t)(regs[31]+0x60);
    if(!list || !dbc)return;
    size_t total=0;
    for(uint32_t d=0;d<dbc;d++)if(list[d] && list[d]->entries)total+=list[d]->count;
    if(!total)return;
    uint32_t *ids=malloc(total*sizeof *ids);
    if(!ids)return;
    size_t n=0;
    for(uint32_t d=0;d<dbc;d++)if(list[d] && list[d]->entries){
        for(uint32_t e=0;e<list[d]->count;e++)ids[n++]=list[d]->entries[e].id;
    }
    qsort(ids,n,sizeof *ids,diva_u32_cmp);
    size_t u=0;
    for(size_t i=0;i<n;i++)if(u==0 || ids[i]!=ids[u-1])ids[u++]=ids[i];
    diva_obj_restore=ids; diva_obj_restore_n=u;
    LOG("[DivaMix+] ObjDb presort: dbs=%u total=%zu unique=%zu maxId=0x%x", dbc, n, u, u ? ids[u-1] : 0u);
    for(uint32_t d=0;d<dbc;d++)if(list[d] && list[d]->entries){
        for(uint32_t e=0;e<list[d]->count;e++){
            uint32_t *hit=bsearch(&list[d]->entries[e].id,ids,u,sizeof *ids,diva_u32_cmp);
            if(hit)list[d]->entries[e].id=(uint32_t)(hit-ids);
        }
    }
}
static void diva_obj_postsort(uint64_t *regs){
    if(!diva_obj_restore || !diva_obj_restore_n)return;
    typedef struct { uint8_t p0[0x10]; uint32_t id; uint8_t p1[0x44]; } obj_ent;
    obj_ent **sorted=(obj_ent**)(uintptr_t)regs[23];
    uint32_t u=(uint32_t)regs[27];
    if(sorted && u){
        for(uint32_t i=0;i<u;i++)if(sorted[i] && sorted[i]->id<diva_obj_restore_n){
            sorted[i]->id=diva_obj_restore[sorted[i]->id];
        }
    }
    free(diva_obj_restore); diva_obj_restore=NULL; diva_obj_restore_n=0;
}
static void diva_db_sort_init_hooks(module_t *m,uint8_t *hp,size_t *hu,size_t cap){
    int ok=1;
    ok&=diva_hook_inline(m,hp,hu,cap,0x0066b2dc,diva_tex_presort,0);
    ok&=diva_hook_inline(m,hp,hu,cap,0x0066b510,diva_tex_postsort,0);
    ok&=diva_hook_inline(m,hp,hu,cap,0x00458570,diva_obj_presort,0);
    ok&=diva_hook_inline(m,hp,hu,cap,0x00458880,diva_obj_postsort,0);
    LOG("[DivaMix+] TexDb/ObjDb O(N) sort hooks %s", ok ? "applied" : "partially skipped");
}
static void diva_mem_init_hooks(module_t *m,uint8_t *hp,size_t *hu,size_t cap){
    int ok=1;
    ok&=diva_hook_trampoline(m,hp,hu,cap,0x0041cbc0,(void*)diva_hook_heap_disp,(void**)&diva_orig_heap_disp);
    ok&=diva_hook_trampoline(m,hp,hu,cap,0x0004bd80,(void*)diva_hook_malloc,(void**)&diva_orig_malloc);
    ok&=diva_hook_trampoline(m,hp,hu,cap,0x0004be40,(void*)diva_hook_calloc,(void**)&diva_orig_calloc);
    ok&=diva_hook_trampoline(m,hp,hu,cap,0x0004bec0,(void*)diva_hook_realloc,(void**)&diva_orig_realloc);
    ok&=diva_hook_trampoline(m,hp,hu,cap,0x0004c2f0,(void*)diva_hook_memalign,(void**)&diva_orig_memalign);
    ok&=diva_hook_trampoline(m,hp,hu,cap,0x0004c010,(void*)diva_hook_aligned,(void**)&diva_orig_aligned);
    ok&=diva_hook_trampoline(m,hp,hu,cap,0x0004c3d0,(void*)diva_hook_res_alloc,(void**)&diva_orig_res_alloc);
    ok&=diva_hook_trampoline(m,hp,hu,cap,0x0004c650,(void*)diva_hook_vtable_alloc,(void**)&diva_orig_vtable_alloc);
    ok&=diva_hook_trampoline(m,hp,hu,cap,0x0004bdf0,(void*)diva_hook_free,(void**)&diva_orig_free);
    LOG("[DivaMix+] MemoryHooks %s",ok?"applied":"partially skipped");
}
// ---- MMSP SaveDataSystem (DivaModData.dat persistence for >=1000 IDs) ----
#define DIVA_SCORE_SIZE 0x11f4
typedef struct { int32_t pv_id; uint8_t data[DIVA_SCORE_SIZE-4]; } diva_score_t;
typedef struct { uint32_t id; uint8_t u0, u1; } diva_mod_ent_t;
typedef struct { uint32_t id; uint8_t u0; } diva_cstm_ent_t;
static pthread_mutex_t diva_save_mu=PTHREAD_MUTEX_INITIALIZER;
static diva_score_t **diva_scores; static size_t diva_nscores, diva_capscores;
static int32_t *diva_sys_slots; static size_t diva_nsys, diva_capsys;
static diva_mod_ent_t **diva_mods_save; static size_t diva_nmods_save, diva_capmods_save;
static diva_cstm_ent_t **diva_cstms_save; static size_t diva_ncstms_save, diva_capcstms_save;
static void *(*diva_orig_find_or_create)(void*,int32_t);
static void *(*diva_orig_find_score)(void*,int32_t);
static uint64_t (*diva_orig_save_mgr)(int);
static void *(*diva_orig_find_mod1)(void*,uint32_t);
static void *(*diva_orig_find_mod2)(void*,uint32_t);
static void *(*diva_orig_find_cstm1)(void*,uint32_t);
static void *(*diva_orig_find_cstm2)(void*,uint32_t);
static void diva_force_reg(int32_t id,void *ptr){
    if(id<=0 || !ptr || !diva_main)return;
    ((void(*)(int32_t,void*))(diva_main+0x0c86f0))(id,ptr);
}
static diva_score_t *diva_find_mod_score(int32_t id){
    for(size_t i=0;i<diva_nscores;i++)if(diva_scores[i]->pv_id==id)return diva_scores[i];
    return NULL;
}
static diva_score_t *diva_store_mod_score(const diva_score_t *s){
    diva_score_t *dst=diva_find_mod_score(s->pv_id);
    if(!dst){
        dst=malloc(sizeof *dst); if(!dst)return NULL;
        if(diva_nscores==diva_capscores){
            size_t ncap=diva_capscores?diva_capscores*2:128;
            diva_score_t **tmp=realloc(diva_scores,ncap*sizeof *diva_scores);
            if(!tmp){free(dst);return NULL;}
            diva_scores=tmp; diva_capscores=ncap;
        }
        diva_scores[diva_nscores++]=dst;
    }
    memcpy(dst,s,sizeof *dst);
    diva_force_reg(s->pv_id,dst);
    return dst;
}
static diva_mod_ent_t *diva_alloc_mod_ent(uint32_t id,uint8_t u0,uint8_t u1){
    for(size_t i=0;i<diva_nmods_save;i++)if(diva_mods_save[i]->id==id){
        diva_mods_save[i]->u0=u0; diva_mods_save[i]->u1=u1; return diva_mods_save[i];
    }
    diva_mod_ent_t *e=malloc(sizeof *e); if(!e)return NULL;
    if(diva_nmods_save==diva_capmods_save){
        size_t ncap=diva_capmods_save?diva_capmods_save*2:64;
        diva_mod_ent_t **tmp=realloc(diva_mods_save,ncap*sizeof *diva_mods_save);
        if(!tmp){free(e);return NULL;}
        diva_mods_save=tmp; diva_capmods_save=ncap;
    }
    *e=(diva_mod_ent_t){id,u0,u1};
    diva_mods_save[diva_nmods_save++]=e;
    return e;
}
static diva_cstm_ent_t *diva_alloc_cstm_ent(uint32_t id,uint8_t u0){
    for(size_t i=0;i<diva_ncstms_save;i++)if(diva_cstms_save[i]->id==id){
        diva_cstms_save[i]->u0=u0; return diva_cstms_save[i];
    }
    diva_cstm_ent_t *e=malloc(sizeof *e); if(!e)return NULL;
    if(diva_ncstms_save==diva_capcstms_save){
        size_t ncap=diva_capcstms_save?diva_capcstms_save*2:64;
        diva_cstm_ent_t **tmp=realloc(diva_cstms_save,ncap*sizeof *diva_cstms_save);
        if(!tmp){free(e);return NULL;}
        diva_cstms_save=tmp; diva_capcstms_save=ncap;
    }
    *e=(diva_cstm_ent_t){id,u0};
    diva_cstms_save[diva_ncstms_save++]=e;
    return e;
}
static void diva_save_path(char *out,size_t n){
    const char *d=getenv("DM_SAVE");
    if(!d || !*d)d=getenv("DIVAMIX_CONTENT_DIR");
    snprintf(out,n,"%s/DivaModData.dat",d && *d?d:".");
}
static void diva_load_sd(void){
    char p[1024]; diva_save_path(p,sizeof p);
    FILE *f=fopen(p,"rb"); if(!f)return;
    uint32_t hdr[5];
    if(fread(hdr,4,5,f)==5 && hdr[0]==1 && hdr[1]==20){
        for(uint32_t i=0;i<hdr[2];i++){
            diva_score_t s; if(fread(&s,sizeof s,1,f)!=1)break;
            diva_store_mod_score(&s);
        }
        for(uint32_t i=0;i<hdr[3];i++){
            uint32_t id; uint8_t u[2];
            if(fread(&id,4,1,f)!=1 || fread(u,1,2,f)!=2)break;
            diva_alloc_mod_ent(id,u[0],u[1]);
        }
        for(uint32_t i=0;i<hdr[4];i++){
            uint32_t id; uint8_t u0;
            if(fread(&id,4,1,f)!=1 || fread(&u0,1,1,f)!=1)break;
            diva_alloc_cstm_ent(id,u0);
        }
    }
    fclose(f);
}
static void diva_save_sd(void){
    if(!diva_nscores && !diva_nmods_save && !diva_ncstms_save)return;
    char p[1024], tmp[1040]; diva_save_path(p,sizeof p); snprintf(tmp,sizeof tmp,"%s.tmp",p);
    FILE *f=fopen(tmp,"wb"); if(!f)return;
    uint32_t hdr[5]={1,20,(uint32_t)diva_nscores,(uint32_t)diva_nmods_save,(uint32_t)diva_ncstms_save};
    fwrite(hdr,4,5,f);
    for(size_t i=0;i<diva_nscores;i++)fwrite(diva_scores[i],sizeof(diva_score_t),1,f);
    for(size_t i=0;i<diva_nmods_save;i++){
        fwrite(&diva_mods_save[i]->id,4,1,f);
        uint8_t u[2]={diva_mods_save[i]->u0,diva_mods_save[i]->u1};
        fwrite(u,1,2,f);
    }
    for(size_t i=0;i<diva_ncstms_save;i++){
        fwrite(&diva_cstms_save[i]->id,4,1,f);
        fwrite(&diva_cstms_save[i]->u0,1,1,f);
    }
    fclose(f);
    rename(tmp,p);
}
static void *diva_hook_find_or_create(void *mgr,int32_t id){
    if(id<=0)return diva_orig_find_or_create(mgr,id);
    pthread_mutex_lock(&diva_save_mu);
    diva_score_t *found=diva_find_mod_score(id);
    void *res=found;
    if(!res){
        int sys_has=0;
        for(size_t i=0;i<diva_nsys;i++)if(diva_sys_slots[i]==id){sys_has=1;break;}
        if(sys_has || diva_nsys<300){
            res=diva_orig_find_or_create(mgr,id);
            if(res && !sys_has){
                if(diva_nsys==diva_capsys){
                    diva_capsys=diva_capsys?diva_capsys*2:300;
                    diva_sys_slots=realloc(diva_sys_slots,diva_capsys*sizeof *diva_sys_slots);
                }
                diva_sys_slots[diva_nsys++]=id;
            }
        }
        if(!res){
            diva_score_t s; memset(&s,0,sizeof s); s.pv_id=id;
            for(size_t off=288;off<DIVA_SCORE_SIZE;off+=288)s.data[off-4]=1;
            res=diva_store_mod_score(&s);
        }
    }
    pthread_mutex_unlock(&diva_save_mu);
    return res;
}
static void *diva_hook_find_score(void *mgr,int32_t id){
    if(id<=0)return diva_orig_find_score(mgr,id);
    pthread_mutex_lock(&diva_save_mu);
    void *res=diva_find_mod_score(id);
    pthread_mutex_unlock(&diva_save_mu);
    return res?res:diva_orig_find_score(mgr,id);
}
static void *diva_hook_find_mod(void *mgr,uint32_t id,void *(*orig)(void*,uint32_t)){
    pthread_mutex_lock(&diva_save_mu);
    for(size_t i=0;i<diva_nmods_save;i++)if(diva_mods_save[i]->id==id){
        void *r=&diva_mods_save[i]->u0; pthread_mutex_unlock(&diva_save_mu); return r;
    }
    pthread_mutex_unlock(&diva_save_mu);
    void *res=orig(mgr,id);
    if(!res && id>0){
        pthread_mutex_lock(&diva_save_mu);
        diva_mod_ent_t *e=diva_alloc_mod_ent(id,3,0);
        res=e?&e->u0:NULL;
        pthread_mutex_unlock(&diva_save_mu);
    }
    return res;
}
static void *diva_hook_find_mod1(void *m,uint32_t id){return diva_hook_find_mod(m,id,diva_orig_find_mod1);}
static void *diva_hook_find_mod2(void *m,uint32_t id){return diva_hook_find_mod(m,id,diva_orig_find_mod2);}
static void *diva_hook_find_cstm(void *mgr,uint32_t id,void *(*orig)(void*,uint32_t)){
    pthread_mutex_lock(&diva_save_mu);
    for(size_t i=0;i<diva_ncstms_save;i++)if(diva_cstms_save[i]->id==id){
        void *r=&diva_cstms_save[i]->u0; pthread_mutex_unlock(&diva_save_mu); return r;
    }
    pthread_mutex_unlock(&diva_save_mu);
    void *res=orig(mgr,id);
    if(!res && id>0){
        pthread_mutex_lock(&diva_save_mu);
        diva_cstm_ent_t *e=diva_alloc_cstm_ent(id,3);
        res=e?&e->u0:NULL;
        pthread_mutex_unlock(&diva_save_mu);
    }
    return res;
}
static void *diva_hook_find_cstm1(void *m,uint32_t id){return diva_hook_find_cstm(m,id,diva_orig_find_cstm1);}
static void *diva_hook_find_cstm2(void *m,uint32_t id){return diva_hook_find_cstm(m,id,diva_orig_find_cstm2);}
static uint64_t diva_hook_save_mgr(int mode){
    uint64_t r=diva_orig_save_mgr(mode);
    pthread_mutex_lock(&diva_save_mu);
    if(mode==0)diva_load_sd();
    else if(mode==1 || mode==2)diva_save_sd();
    pthread_mutex_unlock(&diva_save_mu);
    return r;
}
static void diva_save_init_hooks(module_t *m,uint8_t *hp,size_t *hu,size_t cap){
    int ok=1;
    ok&=diva_hook_trampoline(m,hp,hu,cap,0x0c61e0,(void*)diva_hook_find_or_create,(void**)&diva_orig_find_or_create);
    ok&=diva_hook_trampoline(m,hp,hu,cap,0x0c7890,(void*)diva_hook_find_score,(void**)&diva_orig_find_score);
    ok&=diva_hook_trampoline(m,hp,hu,cap,0x0c9720,(void*)diva_hook_save_mgr,(void**)&diva_orig_save_mgr);
    ok&=diva_hook_trampoline(m,hp,hu,cap,0x0c8850,(void*)diva_hook_find_mod1,(void**)&diva_orig_find_mod1);
    ok&=diva_hook_trampoline(m,hp,hu,cap,0x0c8c30,(void*)diva_hook_find_mod2,(void**)&diva_orig_find_mod2);
    ok&=diva_hook_trampoline(m,hp,hu,cap,0x0c8870,(void*)diva_hook_find_cstm1,(void**)&diva_orig_find_cstm1);
    ok&=diva_hook_trampoline(m,hp,hu,cap,0x0c8c50,(void*)diva_hook_find_cstm2,(void**)&diva_orig_find_cstm2);
    static const struct { uint32_t o, a; } se[]={
        {0x0c5c48,0x2a0003e1},{0x0c5c4c,0xaa1303e0},{0x0c5c50,0x94000164},{0x0c5c54,0x1400005d},
        {0x0c6404,0x2a0003e1},{0x0c6408,0xf9402fe0},{0x0c640c,0x97ffff75},{0x0c6410,0x140000b5},
        {0x0c67a4,0x2a0803e1},{0x0c67a8,0xf9402fe0},{0x0c67ac,0x94000439},{0x0c67b0,0xb9400308},
        {0x0c67b4,0xb40003a0},{0x0c67b8,0xaa0003ea},{0x0c67bc,0x14000018},{0x0c6828,0x2a0803e1},
        {0x0c682c,0xf9402fe0},{0x0c6830,0x94000418},{0x0c6834,0xb4005500},{0x0c6838,0xaa0003e9},
        {0x0c683c,0x14000045},{0x0c69b0,0x2a0803e1},{0x0c69b4,0xf9402fe0},{0x0c69b8,0x940003b6},
        {0x0c69bc,0xb40048a0},{0x0c69c0,0xaa0003e9},{0x0c69c4,0x14000047},{0x0c6bd4,0x2a0003e1},
        {0x0c6bd8,0xf9402fe0},{0x0c6bdc,0x97fffd81},{0x0c6be0,0xaa0003fc},{0x0c6be4,0x14000080},
        {0x0c6e3c,0x2a0003e1},{0x0c6e40,0xf9402fe0},{0x0c6e44,0x97fffce7},{0x0c6e48,0xaa0003fa},
        {0x0c6e4c,0x14000080},{0x0c7094,0xb9400301},{0x0c7098,0xf9402fe0},{0x0c709c,0x97fffc51},
        {0x0c70a0,0xaa0003fb},{0x0c70a4,0x14000081},{0x0c90cc,0x37f80501},{0x0c90d0,0xa9bf7be2},
        {0x0c90d4,0x97fff9ef},{0x0c90d8,0xaa0003e8},{0x0c90dc,0xa8c17be2},{0x0c90e0,0xb5000068},
        {0x0c90e4,0xaa1f03e0},{0x0c90e8,0xd65f03c0},{0x0c90ec,0x14000026},{0x0c8f4c,0x37f80661},
        {0x0c8f50,0xa9bf7be2},{0x0c8f54,0x97fffa4f},{0x0c8f58,0xaa0003f4},{0x0c8f5c,0xa8c17be2},
        {0x0c8f60,0xb40005d4},{0x0c8f64,0x1400003a},{0x0c9018,0xaa1f03e0},{0x0c901c,0x14000012},
        {0x0c91fc,0x97fff3f9},{0x0c9200,0xaa0003f3},{0x0c9204,0x1400003d},{0x0ca728,0x2a0003e1},
        {0x0ca72c,0xf9456ee0},{0x0ca730,0x97ffeeac},{0x0ca734,0xaa0003f4},{0x0ca738,0xf94013ed},
        {0x0ca73c,0x1400004c},{0x0caa70,0x2a0003e1},{0x0caa74,0xf9456ec0},{0x0caa78,0x97ffedda},
        {0x0caa7c,0xaa0003f5},{0x0caa80,0xf9400bed},{0x0caa84,0x1400004c},
    };
    for(size_t i=0;i<sizeof(se)/sizeof(*se);i++)memcpy(m->base+se[i].o,&se[i].a,4);
    LOG("[DivaMix+] SaveDataSystem %s",ok?"applied":"partially skipped");
}
// ---- MMSP SpriteDrawLimitPatch, AetDB (56-byte AetSetEntry), PvLyric (75-byte fix) ----
typedef struct { float pos[3], uv[2]; uint32_t color; } diva_spr_vtx_t;
static diva_spr_vtx_t *diva_spr_vtx_arr;
static size_t diva_spr_vtx_cap=0x2000;
static void (*diva_orig_spr_clear)(void*);
static int diva_spr_ensure(size_t need){
    if(!diva_spr_vtx_arr){
        diva_spr_vtx_arr=malloc(diva_spr_vtx_cap*sizeof *diva_spr_vtx_arr);
        if(!diva_spr_vtx_arr)return 0;
    }
    if(need>=diva_spr_vtx_cap){
        size_t ncap=diva_spr_vtx_cap;
        while(need>=ncap){
            if(ncap>SIZE_MAX/2)return 0;
            ncap*=2;
        }
        size_t bytes=0;
        if(__builtin_mul_overflow(ncap,sizeof *diva_spr_vtx_arr,&bytes))return 0;
        diva_spr_vtx_t *tmp=realloc(diva_spr_vtx_arr,bytes);
        if(!tmp)return 0;
        diva_spr_vtx_arr=tmp;
        diva_spr_vtx_cap=ncap;
    }
    return 1;
}
static void diva_spr_set_vtx(uintptr_t This,const diva_spr_vtx_t *arr,size_t n){
    size_t *cnt=(size_t*)(diva_main+0xbe3840e0ULL);
    if(*cnt>SIZE_MAX-n || !diva_spr_ensure(*cnt+n))return;
    *(size_t*)(This+0x100)=n;
    *(size_t*)(This+0xf8)=*cnt;
    if(diva_spr_vtx_arr && arr && n)memmove(diva_spr_vtx_arr+*cnt,arr,n*sizeof *arr);
    *cnt+=n;
}
static void diva_spr_res_vtx(uintptr_t This,int32_t n){
    if(n<=0)return;
    size_t *cnt=(size_t*)(diva_main+0xbe3840e0ULL);
    size_t un=(size_t)n;
    if(*cnt>SIZE_MAX-un || !diva_spr_ensure(*cnt+un))return;
    *(size_t*)(This+0xf8)=*cnt;
    *cnt+=un;
}
static void diva_spr_mgr_clear(void *mgr){
    if(diva_orig_spr_clear)diva_orig_spr_clear(mgr);
    if(!diva_spr_vtx_arr)diva_spr_ensure(1);
}
static uintptr_t diva_spr_vtx_at(size_t i){
    if(!diva_spr_vtx_arr)diva_spr_ensure(i+1);
    return diva_spr_vtx_arr?(uintptr_t)(diva_spr_vtx_arr+i):0;
}
static void diva_spr_mid_sp(uint64_t *r){r[8]=diva_spr_vtx_at(*(size_t*)(uintptr_t)(r[31]+0x100));}
static void diva_spr_mid_x22_9(uint64_t *r){r[9]=diva_spr_vtx_at(*(size_t*)(uintptr_t)(r[22]+0xf8));}
static void diva_spr_mid_x23_10(uint64_t *r){r[10]=diva_spr_vtx_at(*(size_t*)(uintptr_t)(r[23]+0xf8));}
static void diva_spr_mid_x20_12(uint64_t *r){r[12]=diva_spr_vtx_at(*(size_t*)(uintptr_t)(r[20]+0xf8));}
static void diva_spr_mid_x20_10(uint64_t *r){r[10]=diva_spr_vtx_at(*(size_t*)(uintptr_t)(r[20]+0xf8));}
static void diva_spr_mid_x20_11(uint64_t *r){r[11]=diva_spr_vtx_at(*(size_t*)(uintptr_t)(r[20]+0xf8));}
static void diva_spr_mid_x22_11(uint64_t *r){r[11]=diva_spr_vtx_at(*(size_t*)(uintptr_t)(r[22]+0xf8));}
static void diva_sprdraw_init_hooks(module_t *m,uint8_t *hp,size_t *hu,size_t cap){
    int ok=1;
    ok&=diva_hook_trampoline(m,hp,hu,cap,0x006154c0,(void*)diva_spr_set_vtx,NULL);
    ok&=diva_hook_trampoline(m,hp,hu,cap,0x00615520,(void*)diva_spr_res_vtx,NULL);
    ok&=diva_hook_trampoline(m,hp,hu,cap,0x00617e40,(void*)diva_spr_mgr_clear,(void**)&diva_orig_spr_clear);
    ok&=diva_hook_inline(m,hp,hu,cap,0x006124b4,diva_spr_mid_sp,1);
    ok&=diva_hook_inline(m,hp,hu,cap,0x006155dc,diva_spr_mid_x22_9,1);
    ok&=diva_hook_inline(m,hp,hu,cap,0x00615788,diva_spr_mid_x23_10,1);
    ok&=diva_hook_inline(m,hp,hu,cap,0x006157a4,diva_spr_mid_x23_10,1);
    ok&=diva_hook_inline(m,hp,hu,cap,0x00619938,diva_spr_mid_x20_12,1);
    ok&=diva_hook_inline(m,hp,hu,cap,0x0061a0f8,diva_spr_mid_x20_10,1);
    ok&=diva_hook_inline(m,hp,hu,cap,0x0061a5f0,diva_spr_mid_x20_11,1);
    ok&=diva_hook_inline(m,hp,hu,cap,0x0061a6b8,diva_spr_mid_x22_11,1);
    LOG("[DivaMix+] SpriteDrawLimitPatch %s",ok?"applied":"partially skipped");
}
typedef struct { uint8_t p0[8]; uint32_t id; uint8_t p1[44]; } diva_aet_ent_t; // 56 bytes
static void *diva_hook_get_aet(void *a1,uint32_t id){
    diva_aet_ent_t **vec=(diva_aet_ent_t**)((uint8_t*)a1+0x18);
    diva_aet_ent_t *beg=vec[0], *end=vec[1];
    for(diva_aet_ent_t *it=beg;it<end;it++){
        if(it->id==id)return &it->id;
    }
    void **def=(void**)(diva_main+0x00cdf720);
    return def?*def:NULL;
}
static void diva_aetdb_init_hooks(module_t *m,uint8_t *hp,size_t *hu,size_t cap){
    static const struct { uint32_t o, a; } ae[]={
        {0x001e1188,0x14000047},{0x001e292c,0xb9000be2},{0x001e2930,0xaa1303e0},
        {0x001e2934,0x97ffff03},{0x001e2938,0xb9400be2},{0x001e293c,0xaa0003e8},{0x001e2940,0x14000008},
    };
    for(size_t i=0;i<sizeof(ae)/sizeof(*ae);i++)memcpy(m->base+ae[i].o,&ae[i].a,4);
    int ok=diva_hook_trampoline(m,hp,hu,cap,0x001e2540,(void*)diva_hook_get_aet,NULL);
    LOG("[DivaMix+] AetDB %s",ok?"applied":"partially skipped");
}
static char diva_lyric_buf[0x400];
static uint64_t (*diva_orig_bounded_copy)(uint64_t,uint64_t,uint64_t);
static uint64_t diva_hook_bounded_copy(uint64_t dst,uint64_t src,uint64_t cap){
    uint64_t r=diva_orig_bounded_copy(dst,src,cap);
    if(cap==0x4c)diva_orig_bounded_copy((uint64_t)(uintptr_t)diva_lyric_buf,src,sizeof diva_lyric_buf);
    return r;
}
static void diva_lyric_draw_cb(uint64_t *r){r[1]=(uint64_t)(uintptr_t)diva_lyric_buf;}
static void diva_lyric_init_hooks(module_t *m,uint8_t *hp,size_t *hu,size_t cap){
    int ok=1;
    ok&=diva_hook_trampoline(m,hp,hu,cap,0x00058930,(void*)diva_hook_bounded_copy,(void**)&diva_orig_bounded_copy);
    ok&=diva_hook_inline(m,hp,hu,cap,0x00175ebc,diva_lyric_draw_cb,0);
    LOG("[DivaMix+] PvLyric %s",ok?"applied":"partially skipped");
}
static void (*diva_orig_nl_set_mode)(void*,int);
static void (*diva_orig_nl_init)(void*,void*,void*,void*,void*,bool);
static void diva_hook_nl_set_mode(void *a,int mode){
    (void)mode;
    if(diva_orig_nl_set_mode)diva_orig_nl_set_mode(a,1);
}
static void diva_hook_nl_init(void *a,void *p1,void *p2,void *p3,void *p4,bool p5){
    if(diva_orig_nl_init)diva_orig_nl_init(a,p1,p2,p3,p4,p5);
    if(diva_orig_nl_set_mode)diva_orig_nl_set_mode(a,1);
}
#include <errno.h>
#ifndef MAP_FIXED_NOREPLACE
#define MAP_FIXED_NOREPLACE 0x100000
#endif
static int diva_near_ok(uintptr_t p,const module_t *m,size_t size){
    intptr_t d0=(intptr_t)p-(intptr_t)m->base;
    intptr_t d1=(intptr_t)p-(intptr_t)(m->base+m->text_end);
    intptr_t d2=(intptr_t)(p+size)-(intptr_t)(m->base+m->text_end);
    return d0>=-0x07e00000 && d0<=0x07e00000 &&
           d1>=-0x07e00000 && d1<=0x07e00000 &&
           d2>=-0x07e00000 && d2<=0x07e00000;
}
static uint8_t *diva_alloc_near(const module_t *m,size_t size){
    uintptr_t base=(uintptr_t)m->base;
    uintptr_t lo=base>0x06000000?(base-0x06000000):0x10000;
    uintptr_t start=(base>size+0x10000)?((base-size)&~0xffffULL):0;
    int no_replace_ok=1;
    for(uintptr_t a=start; a>=lo && a<=base; a-=0x10000){
        if(!diva_near_ok(a,m,size)){if(a<0x10000)break; continue;}
        void *p=mmap((void*)a,size,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS|MAP_FIXED_NOREPLACE,-1,0);
        if(p!=MAP_FAILED){
            if(diva_near_ok((uintptr_t)p,m,size)){
                LOG("[DivaMix+] hook_page (%s) @ %p (delta %+lld from base)",m->name,p,(long long)((intptr_t)p-(intptr_t)base));
                return (uint8_t*)p;
            }
            munmap(p,size);
        }else if(errno==EINVAL || errno==EOPNOTSUPP){
            no_replace_ok=0; break;
        }
        if(a<0x10000)break;
    }
    if(no_replace_ok && m->image_size<0x06000000){
        uintptr_t hi=base+0x06000000;
        uintptr_t s=(base+m->image_size+0xffffULL)&~0xffffULL;
        for(uintptr_t a=s; a<=hi; a+=0x10000){
            if(!diva_near_ok(a,m,size))break;
            void *p=mmap((void*)a,size,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS|MAP_FIXED_NOREPLACE,-1,0);
            if(p!=MAP_FAILED){
                if(diva_near_ok((uintptr_t)p,m,size)){
                    LOG("[DivaMix+] hook_page (%s) @ %p (delta %+lld from base)",m->name,p,(long long)((intptr_t)p-(intptr_t)base));
                    return (uint8_t*)p;
                }
                munmap(p,size);
            }else if(errno==EINVAL || errno==EOPNOTSUPP){
                no_replace_ok=0; break;
            }
        }
    }
    // Fallback: scan /proc/self/maps for any free gap within +/-128MB (or plain hint if MAP_FIXED_NOREPLACE unsupported).
    FILE *fp=fopen("/proc/self/maps","r");
    if(fp){
        uintptr_t prev_end=0x10000;
        char line[512];
        while(fgets(line,sizeof line,fp)){
            unsigned long long s=0,e=0;
            if(sscanf(line,"%llx-%llx",&s,&e)!=2)continue;
            uintptr_t gap_s=(prev_end+0xfffULL)&~0xfffULL;
            if(s>gap_s && (uintptr_t)s-gap_s>=size){
                uintptr_t cand=((uintptr_t)s-size)&~0xfffULL;
                if(cand>=gap_s && diva_near_ok(cand,m,size)){
                    int flags=MAP_PRIVATE|MAP_ANONYMOUS|(no_replace_ok?MAP_FIXED_NOREPLACE:0);
                    void *p=mmap((void*)cand,size,PROT_READ|PROT_WRITE,flags,-1,0);
                    if(p!=MAP_FAILED){
                        if(diva_near_ok((uintptr_t)p,m,size)){
                            fclose(fp);
                            LOG("[DivaMix+] hook_page (%s) @ %p (delta %+lld from base)",m->name,p,(long long)((intptr_t)p-(intptr_t)base));
                            return (uint8_t*)p;
                        }
                        munmap(p,size);
                    }
                }
            }
            if((uintptr_t)e>prev_end)prev_end=(uintptr_t)e;
        }
        fclose(fp);
    }
    LOG("[DivaMix+] hook_page (%s) allocation failed within +/-128MB",m->name);
    return NULL;
}
static void diva_sdk_init_hooks(module_t *m){
    if(!getenv("DIVAMIX_ENABLE_MEMORY_HOOKS"))return;
    uintptr_t set_mode=(uintptr_t)guest_sym("_ZN2nn3mem19NumberLineAllocator17SetAllocationModeENS1_14AllocationModeE");
    uintptr_t init_fn=(uintptr_t)guest_sym("_ZN2nn3mem19NumberLineAllocator10InitializeEPFPvmS2_ES2_PFvS2_S2_ES2_b");
    if(!set_mode && !init_fn)return;
    const size_t cap=4096;
    uint8_t *hp=diva_alloc_near(m,cap);
    if(!hp)return;
    size_t hu=0; int ok=0;
    if(set_mode && set_mode>=(uintptr_t)m->base && set_mode<(uintptr_t)m->base+m->text_end){
        ok|=diva_hook_trampoline(m,hp,&hu,cap,(uint32_t)(set_mode-(uintptr_t)m->base),(void*)diva_hook_nl_set_mode,(void**)&diva_orig_nl_set_mode);
    }
    if(init_fn && init_fn>=(uintptr_t)m->base && init_fn<(uintptr_t)m->base+m->text_end){
        ok|=diva_hook_trampoline(m,hp,&hu,cap,(uint32_t)(init_fn-(uintptr_t)m->base),(void*)diva_hook_nl_init,(void**)&diva_orig_nl_init);
    }
    if(hu){
        __builtin___clear_cache((char*)hp,(char*)hp+hu);
        if(mprotect(hp,cap,PROT_READ|PROT_EXEC)!=0)LOG("[DivaMix+] warning: sdk hook_page mprotect failed");
        LOG("[DivaMix+] sdk NumberLineAllocator BestFit %s",ok?"applied":"skipped");
    }else{
        munmap(hp,cap);
    }
}
// ---- Milestone 7A/7B: Verified US 1.0.6 Mod Patches (MMSP v13.0 + IPSwitch 1.0.6 ENG) ----
static int diva_valid_ptr(const void *p){
    uintptr_t v=(uintptr_t)p;
    return v>=0x10000ULL && v!=(uintptr_t)-1 && (uint32_t)v!=0xffffffffu;
}
static int diva_m7a_is_pcrel_unhandled(uint32_t insn){
    return diva_is_pcrel_unhandled(insn);
}
static void diva_m7a_pv_weight_fix(module_t *m){
    static const uint32_t offs[2]={0x678ef8,0x678f84};
    uint32_t origs[2];
    for(size_t i=0;i<2;i++){
        if(offs[i]+4>m->file_image_len){LOG("[DivaMix+] pv_weight limit fix skipped: out of bounds");return;}
        origs[i]=diva_word(m->base+offs[i]);
    }
    // 0x678ef8 is verified US 1.0.6 `add x1, x1, #0x2b2` (0x910ac821 -> "pv_weight_..." @ 0xabc2b2).
    int ok0=(origs[0]==0x910ac821u || (origs[0]&0xfc000000u)==0x94000000u);
    int ok1=((origs[1]&0xff000000u)==0x91000000u || (origs[1]&0xfc000000u)==0x94000000u);
    if(!ok0 || !ok1){
        LOG("[DivaMix+] pv_weight limit fix skipped: unexpected 0x%08x @ 0x%x, 0x%08x @ 0x%x",
            origs[0],offs[0],origs[1],offs[1]);
        return;
    }
    const uint32_t nop=0xd503201fu;
    for(size_t i=0;i<2;i++){
        memcpy(m->base+offs[i],&nop,4);
        LOG("[DivaMix+] pv_weight @ 0x%x: 0x%08x -> 0x%08x",offs[i],origs[i],nop);
    }
    LOG("[DivaMix+] pv_weight limit removed");
}
static void diva_m7a_restore_saturation(module_t *m){
    static const uint32_t cmps[2]={0x5d1a64,0x5d28b0};
    static const uint32_t brs[2]={0x5d1a68,0x5d28b4};
    uint32_t oc[2],ob[2];
    for(size_t i=0;i<2;i++){
        if(brs[i]+4>m->file_image_len){LOG("[DivaMix+] Saturation 207 restore skipped: out of bounds");return;}
        oc[i]=diva_word(m->base+cmps[i]);
        ob[i]=diva_word(m->base+brs[i]);
        if((oc[i]&0x7f80001fu)!=0x7100001fu || (ob[i]&0xff000010u)!=0x54000000u){
            LOG("[DivaMix+] Saturation 207 restore skipped: unexpected 0x%08x/0x%08x @ 0x%x",oc[i],ob[i],cmps[i]);
            return;
        }
    }
    const uint32_t nop=0xd503201fu;
    for(size_t i=0;i<2;i++){
        memcpy(m->base+cmps[i],&nop,4);
        memcpy(m->base+brs[i],&nop,4);
        LOG("[DivaMix+] Saturation 207 @ 0x%x: 0x%08x/0x%08x -> nop/nop",cmps[i],oc[i],ob[i]);
    }
    LOG("[DivaMix+] Restore cut song (Saturation PV 207) applied");
}
// MMSP OpdMakerFix.cpp (US 1.0.6): fixes hair/cloth physics baking & prevents OOM/corrupt tail on MM+ mods.
static volatile int diva_opd_pending[6];
static volatile uintptr_t diva_opd_last_player[6];
static uintptr_t diva_opd_watch[16];
static volatile int diva_opd_watching;
static float diva_opd_max_frames;
static void (*diva_orig_opd_harvest)(uint64_t,uint64_t);
static void (*diva_orig_opd_close)(uint64_t);
static void (*diva_orig_opd_finalize)(uint32_t);
static void (*diva_orig_opd_ctrl)(void*);
static void (*diva_orig_opd_part_destroy)(void*);
static void (*diva_orig_opd_list_iter)(uint8_t*,uint64_t*);
typedef struct { int32_t *slot; int32_t motion_id; uint8_t *mot; } diva_opd_rm_t;
static diva_opd_rm_t diva_opd_resolve(uint32_t cid){
    diva_opd_rm_t out={NULL,-1,NULL};
    if(cid>=6u || !diva_main)return out;
    int32_t *const *sp=(int32_t*const*)(diva_main+0xce1a78);
    if(!*sp)return out;
    out.slot=(int32_t*)((uint8_t*)(*sp)+cid*0x2a0u);
    out.motion_id=out.slot[0];
    if(out.motion_id<0 || out.motion_id>=4096)return out;
    int32_t *const *fp=(int32_t*const*)(diva_main+0xce1d58);
    if(!*fp)return out;
    if(*(int32_t*)((uint8_t*)(*fp)+(int64_t)out.motion_id*0xcc)==-1)return out;
    typedef void*(*mot_get_t)(uint64_t,int32_t);
    out.mot=(uint8_t*)((mot_get_t)(diva_main+0x519ef0))(0,out.motion_id);
    return out;
}
static void diva_opd_fix_node_range(uint8_t *blk,uintptr_t bo,uintptr_t eo,uint64_t stride){
    uint64_t *b=(uint64_t*)(blk+bo), *e=(uint64_t*)(blk+eo);
    if(*e>=*b && (*e-*b)%stride==0)return;
    *e=*b;
}
static void diva_opd_fix_block_list(uint8_t *part,uintptr_t lbo,uintptr_t leo,uintptr_t nbo,uintptr_t neo,uint64_t stride){
    uint64_t *lb=(uint64_t*)(part+lbo), *le=(uint64_t*)(part+leo);
    if(*le<*lb || (*le-*lb)%8u!=0){*le=*lb;return;}
    uint64_t cnt=(*le-*lb)/8u;
    if(!cnt || cnt>256u)return;
    uint64_t *arr=(uint64_t*)(uintptr_t)(*lb);
    for(uint64_t i=0;i<cnt;i++){
        uint8_t *blk=(uint8_t*)(uintptr_t)arr[i];
        if(blk)diva_opd_fix_node_range(blk,nbo,neo,stride);
    }
}
static void diva_opd_guard_sizing(uint32_t cid){
    diva_opd_rm_t rm=diva_opd_resolve(cid);
    if(!rm.mot)return;
    void *osage=*(void**)(rm.mot+0x30);
    if(!osage)return;
    typedef void*(*part_get_t)(void*,int32_t);
    part_get_t pg=(part_get_t)(diva_main+0x500ae0);
    for(int32_t i=0;i<16;i++){
        uint8_t *part=(uint8_t*)pg(osage,0xf+i);
        if(!part || *(const uint64_t*)(part+0x1c0)==0)continue;
        diva_opd_fix_block_list(part,0x158,0x160,0x98,0xa0,0x1d0);
        diva_opd_fix_block_list(part,0x1a0,0x1a8,0x78,0x80,0xf0);
    }
}
static void diva_opd_sanitize_frames(uint32_t cid){
    diva_opd_rm_t rm=diva_opd_resolve(cid);
    if(!rm.mot)return;
    float *frames=(float*)(rm.mot+0x1a00);
    float count=*frames;
    if(count>=1.0f && count<=20000.0f){
        if(count>diva_opd_max_frames)diva_opd_max_frames=count;
        return;
    }
    *frames=diva_opd_max_frames>=1.0f?diva_opd_max_frames:600.0f;
}
static void diva_opd_harvest_hook(uint64_t cid64,uint64_t mid){
    uint32_t c=(uint32_t)cid64;
    diva_opd_guard_sizing(c);
    diva_opd_sanitize_frames(c);
    float *frames=NULL, saved=0.0f;
    diva_opd_rm_t rm=diva_opd_resolve(c);
    if(rm.mot){
        float *f=(float*)(rm.mot+0x1a00);
        float count=*f;
        if(count>=1.0f && count<=20000.0f){frames=f;saved=count;*f=count+2.0f;}
    }
    diva_orig_opd_harvest(cid64,mid);
    if(frames)*frames=saved;
    if(c<6u)diva_opd_pending[c]=1;
}
static void diva_opd_close_hook(uint64_t cid64){
    uint32_t id=(uint32_t)cid64;
    diva_opd_rm_t rm=diva_opd_resolve(id);
    if(rm.slot && rm.mot){
        void *osage=*(void**)(rm.mot+0x30);
        if(osage){
            typedef void*(*part_get_t)(void*,int32_t);
            part_get_t pg=(part_get_t)(diva_main+0x500ae0);
            const uintptr_t *ptrs=(const uintptr_t*)((uint8_t*)rm.slot+0x1a0);
            for(int32_t i=0;i<16;i++){
                uint8_t *part=(uint8_t*)pg(osage,0xf+i);
                diva_opd_watch[i]=(part && *(const uint64_t*)(part+0x1c0)!=0)?ptrs[i]:0;
            }
            diva_opd_watching=1;
        }
    }
    if(id<6u){diva_opd_pending[id]=0; diva_opd_last_player[id]=0;}
    diva_orig_opd_close(cid64);
    diva_opd_watching=0;
}
static void diva_opd_part_destroy_hook(void *p){
    if(diva_opd_watching && p){
        uintptr_t v=(uintptr_t)p;
        for(int i=0;i<16;i++){
            if(diva_opd_watch[i]==v){
                uint64_t *b=(uint64_t*)((uint8_t*)p+0x40), *e=(uint64_t*)((uint8_t*)p+0x48);
                if(*e<*b || (*e-*b)%0x28u!=0)*e=*b;
                break;
            }
        }
    }
    diva_orig_opd_part_destroy(p);
}
static void diva_opd_ctrl_hook(void *player){
    if(player){
        uint8_t *p=(uint8_t*)player;
        void *chara=*(void**)(p+0x00);
        int32_t id=chara?(int32_t)(*(const int8_t*)chara):-1;
        if((uint32_t)id<6u)diva_opd_last_player[id]=(uintptr_t)player;
        if((uint32_t)id<6u && diva_opd_pending[id]){
            diva_opd_pending[id]=0;
            float *frame=(float*)(p+0x0c);
            float maxf=*(float*)(p+0x10);
            if(maxf>0.0f){
                float saved=*frame;
                *frame=0.0f;
                for(int i=0;i<600;i++)diva_orig_opd_ctrl(player);
                *frame=saved;
            }
        }
    }
    diva_orig_opd_ctrl(player);
}
static void diva_opd_finalize_hook(uint32_t cid){
    if(cid<6u && diva_main){
        uintptr_t player=diva_opd_last_player[cid];
        if(diva_valid_ptr((const void*)player)){
            void *chara=*(void*const*)(player+0x00);
            if(diva_valid_ptr(chara) && *(const int8_t*)chara==(int8_t)cid){
                int32_t *const *sp=(int32_t*const*)(diva_main+0xce1a78);
                if(*sp){
                    uint8_t *slot=(uint8_t*)(*sp)+(size_t)cid*0x2a0u;
                    int armed=(*(const uint8_t*)(slot+0x04)&1u)!=0;
                    uint32_t idx=*(const uint32_t*)(slot+0x08);
                    uint32_t cap=*(const uint32_t*)(slot+0x0c);
                    if(armed && idx<cap && cap<=20000u && (cap-idx)<=600u){
                        typedef void(*set_frame_t)(float,void*);
                        typedef void(*add_frame_t)(uint32_t);
                        float *frame=(float*)(player+0x0c);
                        float saved=*frame;
                        set_frame_t sf=(set_frame_t)(diva_main+0x524c50);
                        add_frame_t af=(add_frame_t)(diva_main+0x480060);
                        for(uint32_t f=idx;f<cap;f++){
                            sf((float)f,(void*)player);
                            diva_orig_opd_ctrl((void*)player);
                            af(cid);
                            if(*(const uint32_t*)(slot+0x08)>=cap)break;
                        }
                        *frame=saved;
                    }
                }
            }
        }
    }
    diva_orig_opd_finalize(cid);
}
static void diva_opd_list_iter_hook(uint8_t *dir,uint64_t *slot){
    if(!dir || !slot || *slot!=(uint64_t)(uintptr_t)dir){
        diva_orig_opd_list_iter(dir,slot);
        return;
    }
    typedef struct { uintptr_t dir; uint32_t idx; int done; } cur_t;
    static cur_t cursors[4];
    cur_t *c=NULL;
    for(int i=0;i<4;i++)if(cursors[i].dir==(uintptr_t)dir){c=&cursors[i];break;}
    if(!c){
        for(int i=0;i<4;i++)if(!cursors[i].dir){c=&cursors[i];break;}
        if(!c)c=&cursors[0];
        c->dir=(uintptr_t)dir; c->idx=0; c->done=0;
    }else if(c->done){c->idx=0;c->done=0;}
    const uint8_t *entries=*(const uint8_t*const*)(dir+0x18);
    int64_t count=*(const int64_t*)(dir+0x30);
    if(!entries || count<=0 || (int64_t)c->idx>=count){
        *slot=0; c->done=1; return;
    }
    memcpy((uint8_t*)slot+8,entries+(size_t)c->idx*0x310u,0x310u);
    c->idx++;
}
static void diva_m7a_opd_init_hooks(module_t *m,uint8_t *hp,size_t *hu,size_t cap){
    static const uint32_t sites[6]={0x480040,0x4800c0,0x480080,0x524bf0,0x1eef50,0x037480};
    void *fns[6]={(void*)diva_opd_harvest_hook,(void*)diva_opd_close_hook,(void*)diva_opd_finalize_hook,
                  (void*)diva_opd_ctrl_hook,(void*)diva_opd_part_destroy_hook,(void*)diva_opd_list_iter_hook};
    void **origs[6]={(void**)&diva_orig_opd_harvest,(void**)&diva_orig_opd_close,(void**)&diva_orig_opd_finalize,
                     (void**)&diva_orig_opd_ctrl,(void**)&diva_orig_opd_part_destroy,(void**)&diva_orig_opd_list_iter};
    for(size_t i=0;i<6;i++){
        if(sites[i]+4>m->file_image_len || diva_m7a_is_pcrel_unhandled(diva_word(m->base+sites[i]))){
            LOG("[DivaMix+] OpdMakerFix skipped: unsafe insn 0x%08x @ 0x%x",
                sites[i]+4<=m->file_image_len?diva_word(m->base+sites[i]):0u,sites[i]);
            return;
        }
    }
    int ok=1;
    for(size_t i=0;i<6;i++){
        LOG("[DivaMix+] OpdMakerFix @ 0x%x: orig=0x%08x",sites[i],diva_word(m->base+sites[i]));
        ok&=diva_hook_trampoline(m,hp,hu,cap,sites[i],fns[i],origs[i]);
    }
    LOG("[DivaMix+] OpdMakerFix physics hooks %s",ok?"applied":"partial");
}
// MMSP patches.hpp ClearMovieSurfaceFrontInlineHook @ 0x4cadf8 (backMV, live atomic g_diva_back_mv).
static void diva_m7a_backmv_cb(uint64_t *r){
    if(!atomic_load_explicit(&g_diva_back_mv,memory_order_relaxed))return;
    uintptr_t rp=(uintptr_t)r[0];
    if(!diva_valid_ptr((const void*)rp))return;
    char **sp=(char**)rp, **ep=sp+1;
    char *s=*sp, *e=*ep;
    if(diva_valid_ptr(s) && e>s && (size_t)(e-s)==5 && memcmp(s,"FRONT",5)==0){
        *ep=s; s[0]='\0';
    }
}
static void diva_m7a_backmv_init_hook(module_t *m,uint8_t *hp,size_t *hu,size_t cap){
    const uint32_t site=0x4cadf8;
    if(site+4>m->file_image_len || diva_m7a_is_pcrel_unhandled(diva_word(m->base+site))){
        LOG("[DivaMix+] backMV skipped: unsafe insn @ 0x%x",site);
        return;
    }
    LOG("[DivaMix+] backMV @ 0x%x: orig=0x%08x",site,diva_word(m->base+site));
    int ok=diva_hook_inline(m,hp,hu,cap,site,diva_m7a_backmv_cb,0);
    LOG("[DivaMix+] backMV hook %s (initial=%d)",ok?"applied":"failed",
        atomic_load_explicit(&g_diva_back_mv,memory_order_relaxed));
}
// IPSwitch 1.0.6 ENG.pchtxt: Force FT mouth/expressions/look animations (opt-in DIVAMIX_FT_EXPRESSIONS=1).
static void diva_m7a_ft_expressions(module_t *m){
    static const uint32_t mouth[11]={0x96,0x86,0x8e,0x92,0x90,0x84,0x88,0x8a,0x8c,0x94,0x98};
    static const uint32_t expr[26]={0x0b,0x13,0x1d,0x25,0x29,0x2d,0x31,0x35,0x41,0x45,0x4d,0x51,0x7f,
                                    0x39,0x0f,0x59,0x19,0x55,0x21,0x49,0x07,0x3d,0xea,0xec,0xee,0xf0};
    static const uint32_t look[9]={0xa8,0xaa,0xae,0xac,0xb2,0xb0,0xb6,0xb4,0xa6};
    static const struct { uint32_t off; const uint32_t *vals; size_t n; } tabs[3]={
        {0xb12cec,mouth,11},{0xb27d34,expr,26},{0xb12da4,look,9}
    };
    for(size_t t=0;t<3;t++){
        if(tabs[t].off+tabs[t].n*4>m->file_image_len){LOG("[DivaMix+] FT expressions skipped: out of bounds");return;}
        for(size_t i=0;i<tabs[t].n;i++){
            if(diva_word(m->base+tabs[t].off+i*4)>=0x1000u){
                LOG("[DivaMix+] FT expressions skipped: unexpected value 0x%08x @ 0x%x",
                    diva_word(m->base+tabs[t].off+i*4),(unsigned)(tabs[t].off+i*4));
                return;
            }
        }
    }
    for(size_t t=0;t<3;t++){
        uint32_t first=diva_word(m->base+tabs[t].off);
        memcpy(m->base+tabs[t].off,tabs[t].vals,tabs[t].n*4);
        LOG("[DivaMix+] FT expressions table @ 0x%x (%zu entries): 0x%x -> 0x%x",
            tabs[t].off,tabs[t].n,first,tabs[t].vals[0]);
    }
    LOG("[DivaMix+] Arcade facial expressions (Future Tone) applied");
}
// MMSP AutoPlay.cpp + nc/game/game.cpp GetHitState (0x1aef20, US 1.0.6, live atomic g_diva_autoplay).
static int32_t diva_auto_down[8], diva_auto_tapped[8];
static int32_t diva_auto_last_slide=-1, diva_auto_last_slide2=-1;
static int32_t diva_auto_seen[64]; static int diva_auto_seen_pos, diva_auto_seen_init, diva_auto_play_se_ok, diva_auto_vfx_ok;
static void *diva_auto_last_game;
static void diva_auto_play_hit_eff(float x,float y){
    if(!diva_auto_vfx_ok || !diva_valid_ptr(diva_main))return;
    typedef void (*scale_pos_fn)(const float[2],float[2]);
    typedef void (*def_aet_fn)(void*);
    typedef int32_t (*play_aet_fn)(void*,int32_t);
    float in_pos[2]={x,y}, sc[2]={0.0f,0.0f};
    ((scale_pos_fn)(diva_main+0x1a4500))(in_pos,sc);
    uint8_t args[0x200];
    memset(args,0,sizeof(args));
    ((def_aet_fn)(diva_main+0x78320))(args);
    *(uint32_t*)(args+0x00)=3u;
    *(const char**)(args+0x08)="hit_eff00";
    *(float*)(args+0x58)=-1.0f;
    *(float*)(args+0x5c)=-1.0f;
    *(int32_t*)(args+0x60)|=0x20000;
    *(int32_t*)(args+0x64)=0;
    *(int32_t*)(args+0x6c)=8;
    *(int32_t*)(args+0x70)=13;
    *(float*)(args+0x74)=sc[0];
    *(float*)(args+0x78)=sc[1];
    *(float*)(args+0x7c)=0.0f;
    ((play_aet_fn)(diva_main+0x21f930))(args,0);
}
static int32_t (*diva_orig_key_down)(void*,int32_t);
static int32_t (*diva_orig_key_tapped)(void*,int32_t);
typedef int32_t (*diva_hit_state_fn)(
    void*,uint8_t*,size_t*,float*,void*,void*,int32_t*,float*,int32_t*,
    uint8_t*,uint8_t*,uint8_t*,uint8_t*,uint8_t*,uint8_t*,void*);
static diva_hit_state_fn diva_orig_get_hit_state;
static int32_t diva_auto_key_down_hook(void *h,int32_t k){
    int32_t v=diva_orig_key_down(h,k);
    if(atomic_load_explicit(&g_diva_autoplay,memory_order_relaxed) && k>=0 && k<8)v|=diva_auto_down[k];
    return v;
}
static int32_t diva_auto_key_tapped_hook(void *h,int32_t k){
    int32_t v=diva_orig_key_tapped(h,k);
    if(atomic_load_explicit(&g_diva_autoplay,memory_order_relaxed) && k>=0 && k<8)v|=diva_auto_tapped[k];
    return v;
}
static int diva_auto_is_slide(const uint8_t *t){
    int32_t ty=*(const int32_t*)(t+0x14);
    return t[0x43] || t[0x44] || t[0x45] || (ty>=12 && ty<=16) || (ty>=23 && ty<=24);
}
static int32_t diva_auto_get_hit_state_hook(
    void *game,uint8_t *play_default_se,size_t *rating_count,float *rating_pos,
    void *a5,void *se,int32_t *multi_count,float *player_hit_time,int32_t *target_index,
    uint8_t *is_success_note,uint8_t *slide,uint8_t *slide_chain,
    uint8_t *slide_chain_start,uint8_t *slide_chain_max,uint8_t *slide_chain_continues,void *a16){
    int enabled=atomic_load_explicit(&g_diva_autoplay,memory_order_relaxed);
    if(!enabled || !diva_valid_ptr(game)){
        if(!enabled)for(int i=0;i<8;i++){diva_auto_tapped[i]=0;diva_auto_down[i]=0;}
        return diva_orig_get_hit_state(game,play_default_se,rating_count,rating_pos,a5,se,
            multi_count,player_hit_time,target_index,is_success_note,slide,slide_chain,
            slide_chain_start,slide_chain_max,slide_chain_continues,a16);
    }
    for(int i=0;i<8;i++){diva_auto_tapped[i]=0;diva_auto_down[i]=0;}
    uint8_t *head=*(uint8_t**)((uint8_t*)game+0x20);
    if(diva_valid_ptr(head)){
        uint8_t *first=NULL; int32_t first_idx=0x7fffffff; int guard=0;
        for(uint8_t *t=head;diva_valid_ptr(t) && guard<128;t=*(uint8_t**)(t+0x08),guard++){
            if(*(int32_t*)(t+0x474)!=21)continue;
            if(diva_auto_is_slide(t))continue;
            int32_t ti=*(int32_t*)(t+0x4c0);
            if(!first || ti<first_idx){first=t;first_idx=ti;}
        }
        if(diva_valid_ptr(first)){
            float rem=*(float*)(first+0x18);
            if(rem<=0.016f && rem>=-0.032f){
                int32_t fmc=*(int32_t*)(first+0x478); guard=0;
                for(uint8_t *t=head;diva_valid_ptr(t) && guard<128;t=*(uint8_t**)(t+0x08),guard++){
                    if(*(int32_t*)(t+0x474)!=21)continue;
                    if(t!=first && !(fmc>=0 && *(int32_t*)(t+0x478)==fmc))continue;
                    int32_t ty=*(int32_t*)(t+0x14);
                    if((ty>=0 && ty<=7) || (ty>=18 && ty<=21)){
                        int32_t bt=(ty>=18)?(ty-18):(ty%4);
                        static const int32_t idx_map[4]={2,0,1,3}, mask_map[4]={16,32,64,128};
                        diva_auto_tapped[idx_map[bt]]|=mask_map[bt];
                        diva_auto_down[idx_map[bt]]|=mask_map[bt];
                    }
                }
            }
        }
    }
    int32_t res=diva_orig_get_hit_state(game,play_default_se,rating_count,rating_pos,a5,se,
        multi_count,player_hit_time,target_index,is_success_note,slide,slide_chain,
        slide_chain_start,slide_chain_max,slide_chain_continues,a16);
    // Re-read head after Orig in case target list changed or was freed.
    head=*(uint8_t**)((uint8_t*)game+0x20);
    if(!diva_valid_ptr(head))return res;
    if(!diva_auto_seen_init){for(int i=0;i<64;i++)diva_auto_seen[i]=-1;diva_auto_seen_init=1;}
    if(game!=diva_auto_last_game || *(int32_t*)(head+0x4c0)+16<diva_auto_last_slide){
        diva_auto_last_game=game;
        diva_auto_last_slide=-1; diva_auto_last_slide2=-1;
        for(int i=0;i<64;i++)diva_auto_seen[i]=-1;
        diva_auto_seen_pos=0;
    }
    if(diva_valid_ptr(target_index) && *target_index!=-1 &&
       (*target_index==diva_auto_last_slide || *target_index==diva_auto_last_slide2)){
        res=21;
        if(diva_valid_ptr(rating_count))*rating_count=0;
        if(diva_valid_ptr(play_default_se))*play_default_se=0;
        if(diva_valid_ptr(slide_chain))*slide_chain=1;
        if(diva_valid_ptr(slide_chain_continues))*slide_chain_continues=1;
        return res;
    }
    if(res!=21)return res;
    int guard=0;
    for(uint8_t *t=head;diva_valid_ptr(t) && guard<128;t=*(uint8_t**)(t+0x08),guard++){
        if(*(int32_t*)(t+0x474)!=21 || !diva_auto_is_slide(t))continue;
        int32_t ti=*(int32_t*)(t+0x4c0);
        int seen=0;
        for(int i=0;i<64;i++)if(diva_auto_seen[i]==ti){seen=1;break;}
        if(seen)continue;
        float rem=*(float*)(t+0x18);
        if(rem<=0.038f && rem>=-0.04f){
            diva_auto_last_slide=ti;
            diva_auto_seen[diva_auto_seen_pos]=ti;
            diva_auto_seen_pos=(diva_auto_seen_pos+1)&63;
            *(int32_t*)(t+0x474)=0;
            *(float*)(t+0x1c)=rem;
            res=0;
            if(diva_valid_ptr(rating_count))*rating_count=1;
            if(diva_valid_ptr(multi_count))*multi_count=1;
            if(diva_valid_ptr(target_index))*target_index=ti;
            if(diva_valid_ptr(player_hit_time))*player_hit_time=rem;
            if(diva_valid_ptr(play_default_se))*play_default_se=0;
            if(t[0x45]){
                if(diva_valid_ptr(slide))*slide=0;
                if(diva_valid_ptr(slide_chain))*slide_chain=1;
                if(diva_valid_ptr(slide_chain_start))*slide_chain_start=t[0x41];
                if(diva_valid_ptr(slide_chain_max))*slide_chain_max=t[0x42];
                if(diva_valid_ptr(slide_chain_continues))*slide_chain_continues=1;
                if(diva_valid_ptr(rating_pos)){rating_pos[0]=*(float*)(t+0x80);rating_pos[1]=*(float*)(t+0x84);}
                diva_auto_play_hit_eff(*(float*)(t+0x80),*(float*)(t+0x84));
            }else{
                uint8_t *t2=NULL; int g2=0;
                for(uint8_t *q=*(uint8_t**)(t+0x08);diva_valid_ptr(q) && g2<128;q=*(uint8_t**)(q+0x08),g2++){
                    if(*(int32_t*)(q+0x474)==21 && diva_auto_is_slide(q)){
                        float d=*(float*)(q+0x18)-rem; if(d<0)d=-d;
                        if(d<0.03f){t2=q;diva_auto_last_slide2=*(int32_t*)(q+0x4c0);break;}
                    }
                }
                if(diva_valid_ptr(slide))*slide=1;
                if(diva_valid_ptr(slide_chain))*slide_chain=0;
                if(diva_valid_ptr(slide_chain_start))*slide_chain_start=0;
                if(diva_valid_ptr(slide_chain_max))*slide_chain_max=0;
                if(diva_valid_ptr(slide_chain_continues))*slide_chain_continues=0;
                if(diva_valid_ptr(t2)){
                    *(int32_t*)(t2+0x474)=0;
                    *(float*)(t2+0x1c)=*(float*)(t2+0x18);
                    float mx=(*(float*)(t+0x80)+*(float*)(t2+0x80))*0.5f;
                    float my=(*(float*)(t+0x84)+*(float*)(t2+0x84))*0.5f;
                    if(diva_valid_ptr(rating_pos)){rating_pos[0]=mx;rating_pos[1]=my;}
                    diva_auto_play_hit_eff(mx,my);
                }else{
                    if(diva_valid_ptr(rating_pos)){rating_pos[0]=*(float*)(t+0x80); rating_pos[1]=*(float*)(t+0x84);}
                    diva_auto_play_hit_eff(*(float*)(t+0x80),*(float*)(t+0x84));
                }
                // Match upstream MMSP AutoPlay.cpp: keep *play_default_se=0 and explicitly play se->slide (SoundEffect+0x18).
                if(diva_auto_play_se_ok && diva_valid_ptr(se) && diva_valid_ptr(diva_main)){
                    const uint8_t *sb=(const uint8_t*)se+0x18;
                    const char *sname=(sb[0]&1u)?*(const char*const*)(sb+16):(const char*)(sb+1);
                    if(diva_valid_ptr(sname) && sname[0]){
                        typedef int32_t (*play_se_t)(int32_t,const char*,float);
                        ((play_se_t)(diva_main+0x607dc0))(1,sname,1.0f);
                    }
                }
            }
            int32_t ty=*(int32_t*)(t+0x14);
            if((ty==23 || ty==24) && diva_valid_ptr(is_success_note))*is_success_note=1;
            break;
        }
    }
    return res;
}
static void diva_m7a_autoplay_init_hooks(module_t *m,uint8_t *hp,size_t *hu,size_t cap){
    // Verified US 1.0.6 MMSP: 0x1b7750 GetPvKeyStateDown, 0x1b77a0 GetPvKeyStateTapped, 0x1aef20 GetHitState, 0x607dc0 PlaySoundEffect.
    static const uint32_t sites[3]={0x1b7750,0x1b77a0,0x1aef20};
    for(size_t i=0;i<3;i++){
        if(sites[i]+4>m->file_image_len || diva_m7a_is_pcrel_unhandled(diva_word(m->base+sites[i]))){
            LOG("[DivaMix+] AutoPlay skipped: unsafe insn 0x%08x @ 0x%x",
                sites[i]+4<=m->file_image_len?diva_word(m->base+sites[i]):0u,sites[i]);
            return;
        }
    }
    diva_auto_play_se_ok=(0x607dc0+4<=m->file_image_len && diva_word(m->base+0x607dc0)==0xd10303ff);
    LOG("[DivaMix+] AutoPlay @ 0x1b7750=0x%08x, 0x1b77a0=0x%08x, 0x1aef20=0x%08x, PlaySE@0x607dc0=0x%08x (%s)",
        diva_word(m->base+0x1b7750),diva_word(m->base+0x1b77a0),diva_word(m->base+0x1aef20),
        0x607dc0+4<=m->file_image_len?diva_word(m->base+0x607dc0):0u,
        diva_auto_play_se_ok?"verified":"se skipped");
    int ok=1;
    ok&=diva_hook_trampoline(m,hp,hu,cap,0x1b7750,(void*)diva_auto_key_down_hook,(void**)&diva_orig_key_down);
    ok&=diva_hook_trampoline(m,hp,hu,cap,0x1b77a0,(void*)diva_auto_key_tapped_hook,(void**)&diva_orig_key_tapped);
    ok&=diva_hook_trampoline(m,hp,hu,cap,0x1aef20,(void*)diva_auto_get_hit_state_hook,(void**)&diva_orig_get_hit_state);
    diva_auto_vfx_ok=(!getenv("DIVAMIX_DISABLE_AUTOPLAY_VFX") &&
        0x1a4500+4<=m->file_image_len && 0x78320+4<=m->file_image_len && 0x21f930+4<=m->file_image_len);
    LOG("[DivaMix+] AutoPlay VFX @ 0x1a4500=0x%08x, 0x78320=0x%08x, 0x21f930=0x%08x (%s)",
        0x1a4500+4<=m->file_image_len?diva_word(m->base+0x1a4500):0u,
        0x78320+4<=m->file_image_len?diva_word(m->base+0x78320):0u,
        0x21f930+4<=m->file_image_len?diva_word(m->base+0x21f930):0u,
        diva_auto_vfx_ok?"enabled":"disabled");
    LOG("[DivaMix+] Auto-play hooks %s (initial=%d)",ok?"applied":"partial",
        atomic_load_explicit(&g_diva_autoplay,memory_order_relaxed));
}
static uintptr_t diva_addr(uint8_t *p);
static uint8_t *diva_data(uintptr_t p,size_t bytes);
static int diva_patch_us106(module_t *m,uint32_t off,uint32_t expected,uint32_t insn,const char *label){
    if(off+4>m->file_image_len){
        LOG("[DivaMix+] FT patch %s skipped: OOB @ 0x%x",label,off);
        return 0;
    }
    uint32_t orig=diva_word(m->base+off);
    if(orig!=expected){
        LOG("[DivaMix+] FT patch %s skipped: @ 0x%x got 0x%08x != 0x%08x",label,off,orig,expected);
        return 0;
    }
    memcpy(m->base+off,&insn,4);
    return 1;
}
static uintptr_t (*diva_orig_random_init)(uintptr_t,uintptr_t,uintptr_t,uintptr_t);
static uintptr_t diva_random_init_hook(uintptr_t a0,uintptr_t a1,uintptr_t a2,uintptr_t a3){
    uintptr_t r=diva_orig_random_init?diva_orig_random_init(a0,a1,a2,a3):0;
    uint8_t *b=diva_main;
    if(!b)return r;
    uint8_t *config=diva_data(diva_addr(b+0xcdf838),0x80);
    if(config && config[0x7f]<=1)config[0x7f]=1;
    if(diva_addr(b+0xcdf890)==(uintptr_t)(b+0x4d488000)){
        uint8_t *table=b+0x4d488000ULL+0x65708f90ULL;
        uint32_t zero=0, adp_hi=0x00b0811au;
        memcpy(table,&zero,4);
        if(DOPT(D_FT_FULL)==1)memcpy(table+4,&adp_hi,4);
    }
    return r;
}
static void diva_m7a_early_ft_init(module_t *m,uint8_t *hp,size_t *hu,size_t cap){
    if(0x1f4150+4<=m->file_image_len && !diva_m7a_is_pcrel_unhandled(diva_word(m->base+0x1f4150))){
        int ok=diva_hook_trampoline(m,hp,hu,cap,0x1f4150,(void*)diva_random_init_hook,(void**)&diva_orig_random_init);
        LOG("[DivaMix+] Early FT RandomInitHook @ 0x1f4150=0x%08x (%s)",
            diva_word(m->base+0x1f4150),ok?"applied":"failed");
    }else{
        LOG("[DivaMix+] Early FT RandomInitHook skipped @ 0x1f4150");
    }
    int patched=0;
    patched+=diva_patch_us106(m,0x20b3e0,0x900056a8u,0x52800000u,"adp_get0_mov0");
    patched+=diva_patch_us106(m,0x20b3e4,0xf9444908u,0xd65f03c0u,"adp_get0_ret");
    patched+=diva_patch_us106(m,0x20b400,0x900056a9u,0xd65f03c0u,"adp_set0_ret");
    patched+=diva_patch_us106(m,0x20c2b0,0xf0005688u,0xd65f03c0u,"adp_get1_ret");
    patched+=diva_patch_us106(m,0x20b624,0xf82a6909u,0xd503201fu,"adp_set1_nop");
    patched+=diva_patch_us106(m,0x20c310,0xf0005688u,0xd65f03c0u,"adp_get2_ret");
    patched+=diva_patch_us106(m,0x20b630,0xf82a6909u,0xd503201fu,"adp_set2_nop");
    uint32_t w3d=(0x3d4574+4<=m->file_image_len)?diva_word(m->base+0x3d4574):0u;
    char hx[64]={0}, asc[32]={0};
    if(0xaec298<=m->file_image_len){
        for(int i=0;i<24;i++){
            uint8_t c=m->base[0xaec280+i];
            snprintf(hx+i*2,sizeof(hx)-i*2,"%02x",c);
            asc[i]=(c>=0x20 && c<0x7f)?(char)c:'.';
        }
    }
    LOG("[DivaMix+] Early FT ADP lock %d/7; probe 0x3d4574=0x%08x, 0xaec280=[%s] (%s)",
        patched,w3d,hx,asc);
}
static void diva_plugin_boot(module_t *m) {
    if(!strcmp(m->name,"sdk")){diva_sdk_init_hooks(m);return;}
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
    if(map==512 || map==768 || map==2048){
        uint32_t w=0x52800001u+32u*map,h=w+1;
        DCHANGE(map==2048?"2048px shadow maps":"reduced shadow maps",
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
    size_t hook_used=0;
    const size_t hook_cap=32768;
    uint8_t *hook_page=diva_alloc_near(m,hook_cap);
    // Verified US 1.0.6 MMSP SpriteLoader: 4096 -> 32768 spritesets + SpriteFixupHook @ 0x61c91c.
    if(!getenv("DIVAMIX_DISABLE_SPRITE_32K") && hook_page && hook_used+64<=hook_cap){
        int spr_prewidened=0;
        {
            const char *ov=getenv("DM_ROMFS_OVERLAY");
            if(ov && *ov){
                const char *colon=strchr(ov,':');
                size_t dlen=colon?(size_t)(colon-ov):strlen(ov);
                char marker[1024];
                if(dlen+36<sizeof marker){
                    memcpy(marker,ov,dlen);
                    memcpy(marker+dlen,"/rom_switch/rom/2d/.divamix_spr_wide",37);
                    FILE *mf=fopen(marker,"r");
                    if(mf){spr_prewidened=1;fclose(mf);}
                }
            }
        }
        if(spr_prewidened){
            LOG("[DivaMix+] SpriteFixupHook skipped (pre-widened spr_db.bin > 4096 sets)");
        }else{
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
        }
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
        diva_str_init_hooks(m,hook_page,&hook_used,hook_cap);
    }
    // Verified US 1.0.6 MMSP PvLoader unlimited song IDs (IfCheck jumps, truncation fixes, and pv_db scanner).
    if(!getenv("DIVAMIX_DISABLE_PV_LOADER") && hook_page && hook_used+512<=hook_cap){
        diva_pv_init_hooks(m,hook_page,&hook_used,hook_cap);
    }
    // Verified US 1.0.6 MMSP TexDb/ObjDb O(N) sort hooks (opt-in until offsets are verified).
    {
        const char *enable_db_sort = getenv("DIVAMIX_ENABLE_DB_SORT");
        if(enable_db_sort && strcmp(enable_db_sort, "1") == 0){
            if(hook_page && hook_used + 512 <= hook_cap){
                diva_db_sort_init_hooks(m, hook_page, &hook_used, hook_cap);
            }
        }else{
            LOG("[DivaMix+] TexDb/ObjDb O(N) sort hooks off (default)");
        }
    }
    // Verified US 1.0.6 MMSP MemoryHooks (cross-pool rescue, opt-in).
    if(!getenv("DIVAMIX_ENABLE_MEMORY_HOOKS")){
        LOG("[DivaMix+] MemoryHooks off (default)");
    }else if(hook_page && hook_used+2048<=hook_cap){
        diva_mem_init_hooks(m,hook_page,&hook_used,hook_cap);
    }
    // Verified US 1.0.6 MMSP SaveDataSystem (DivaModData.dat persistence for >=1000 IDs, opt-in).
    if(!getenv("DIVAMIX_ENABLE_EXT_SAVE")){
        LOG("[DivaMix+] SaveDataSystem off (default)");
    }else if(hook_page && hook_used+1024<=hook_cap){
        diva_save_init_hooks(m,hook_page,&hook_used,hook_cap);
    }
    // Verified US 1.0.6 MMSP SpriteDrawLimitPatch, AetDB, and PvLyric.
    if(!getenv("DIVAMIX_DISABLE_STABILITY_PATCHES") && hook_page && hook_used+2048<=hook_cap){
        diva_sprdraw_init_hooks(m,hook_page,&hook_used,hook_cap);
        diva_aetdb_init_hooks(m,hook_page,&hook_used,hook_cap);
        diva_lyric_init_hooks(m,hook_page,&hook_used,hook_cap);
        {
            static const uint32_t ls_offs[]={0x9ae20,0x9b0d8};
            const uint32_t nop_insn=0xd503201f;
            for(size_t i=0;i<2;i++){
                uint32_t orig=diva_word(m->base+ls_offs[i]);
                memcpy(m->base+ls_offs[i],&nop_insn,4);
                LOG("[DivaMix+] loading screen @ 0x%x: 0x%08x -> 0x%08x",ls_offs[i],orig,nop_insn);
            }
        }
        if(getenv("DIVAMIX_NO_WATERMARKS")){
            uint8_t zero=0;
            memcpy(m->base+0xac9e1a,&zero,1);
            memcpy(m->base+0xab7545,&zero,1);
            LOG("[DivaMix+] No Watermarks applied");
        }
    }
    // Milestone 7A/7B compatibility patches (default ON, with safe env kill-switches).
    diva_autoplay_get();
    atomic_store_explicit(&g_diva_back_mv,getenv("DIVAMIX_BACK_MV")?1:0,memory_order_relaxed);
    atomic_store_explicit(&g_diva_ps_layout,getenv("DIVAMIX_PS_LAYOUT")?1:0,memory_order_relaxed);
    if(!getenv("DIVAMIX_DISABLE_PV_WEIGHT_FIX"))diva_m7a_pv_weight_fix(m);
    if(!getenv("DIVAMIX_DISABLE_SATURATION"))diva_m7a_restore_saturation(m);
    if(!getenv("DIVAMIX_DISABLE_OPD_FIX") && hook_page && hook_used+1024<=hook_cap){
        diva_m7a_opd_init_hooks(m,hook_page,&hook_used,hook_cap);
    }
    // Live-toggleable hooks (installed at boot, runtime-gated on g_diva_back_mv / g_diva_autoplay).
    if(!getenv("DIVAMIX_DISABLE_BACK_MV_HOOK") && hook_page && hook_used+512<=hook_cap){
        diva_m7a_backmv_init_hook(m,hook_page,&hook_used,hook_cap);
    }
    if(getenv("DIVAMIX_FT_EXPRESSIONS")){
        diva_m7a_ft_expressions(m);
    }
    if(!getenv("DIVAMIX_DISABLE_AUTOPLAY_HOOKS") && hook_page && hook_used+512<=hook_cap){
        diva_m7a_autoplay_init_hooks(m,hook_page,&hook_used,hook_cap);
    }
    if(DOPT(D_FT_LIGHT)==1 && !getenv("DIVAMIX_DISABLE_EARLY_FT") && hook_page && hook_used+256<=hook_cap){
        diva_m7a_early_ft_init(m,hook_page,&hook_used,hook_cap);
    }
    if(hook_page){
        LOG("[DivaMix+] hook_page used %zu / %zu bytes",hook_used,hook_cap);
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
        static int prev_round;
        if(round_active!=prev_round){prev_round=round_active;diva_rec_on_round(round_active);}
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
    static const int limits[]={500,300,200,100,100,100};
    for(int i=0;i<6;i++) {
        int v=DOPT(keys[i]);
        dirty|=diva_set(9+i,render+offsets[i],v>=0 && v<=limits[i],diva_float(v*.01f));
    }
    int aexp=DOPT(D_AUTO_EXP),bloom=DOPT(D_BLOOM),flare=DOPT(D_FLARE);
    dirty|=diva_set(19,render+0x19d0,aexp==0 || aexp==1,(uint32_t)aexp);
    typedef struct { uint8_t *render; uint32_t orig[3],last_written[3]; int valid; } diva_rgb_state;
    static diva_rgb_state bloom_st,flare_st;
    static int hdr_logged;
    struct { diva_rgb_state *st; unsigned off; int pct; } rgb_ops[]={{&bloom_st,0x1a08,bloom},{&flare_st,0x19ec,flare}};
    for(int i=0;i<2;i++){
        diva_rgb_state *s=rgb_ops[i].st; int pct=rgb_ops[i].pct; uint8_t *dst=render+rgb_ops[i].off;
        if(s->render!=render){s->render=render;s->valid=0;}
        if(pct<0 || pct>150 || pct==100){s->valid=0;continue;}
        uint32_t cur[3],out[3]; memcpy(cur,dst,12);
        if(!s->valid || memcmp(cur,s->last_written,12)!=0){memcpy(s->orig,cur,12);s->valid=1;}
        for(int c=0;c<3;c++){float f;memcpy(&f,&s->orig[c],4);out[c]=diva_float(f*(pct*0.01f));}
        if(memcmp(cur,out,12)!=0){memcpy(dst,out,12);dirty=1;}
        memcpy(s->last_written,out,12);
    }
    if(!hdr_logged && (aexp==0 || aexp==1 || (bloom>=0 && bloom<=150) || (flare>=0 && flare<=150))){
        hdr_logged=1;
        LOG("[DivaMix+] Native HDR overrides active (autoExp=%d, bloom=%d%%, flare=%d%%)",aexp,bloom,flare);
    }
    uint8_t *ctx=diva_data(diva_addr(render+0x1a40),0xb74);
    int pse=DOPT(D_PSE);
    if(ctx)dirty|=diva_set(15,ctx+0xb70,pse>=0 && pse<=100,diva_float(pse*.01f));
    if(dirty) {
        uint32_t refresh=1;memcpy(render+0x1288,&refresh,4);memcpy(render+0x1a3c,&refresh,4);
    }
}

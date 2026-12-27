"""Android bindings for the US game settings and pause-menu editor."""
from pathlib import Path
from mali_present import patch

def configure_plugin(engine):
    source = Path(__file__).resolve().parents[1]
    android = engine / "android"
    host = engine / "host"
    (host / "diva_plugin.inc").write_bytes((source / "trial/plugin.inc").read_bytes())
    (host / "diva_camera.inc").write_bytes((source / "trial/camera.inc").read_bytes())
    # A portable rom/ replacement may be requested through a platform subroot.
    # Check the literal path first within each layer, then the portable file.
    if 'root_path(root, sub, candidate, sizeof candidate)' not in (host / "hle_fs.c").read_text(encoding="utf-8"):
        patch(host / "hle_fs.c", [
        ("""            strlcpy(out, candidate, n); free(roots); return 1;
        }
    }
    int found = root_path(m->dir, rest, out, n)""",
         """            strlcpy(out, candidate, n); free(roots); return 1;
        }
        const char *path = rest + strspn(rest, "/");
        const char *sub = strchr(path, '/');
        if (sub && !strncmp(sub, "/rom/", 5) &&
            (!strncmp(path, "rom_switch/", 11) || !strncmp(path, "rom_switch_en/", 14) ||
             !strncmp(path, "rom_ps4/", 8) || !strncmp(path, "rom_ps4_patch/", 14)) &&
            root_path(root, sub, candidate, sizeof candidate) && !access(candidate, F_OK)) {
            strlcpy(out, candidate, n); free(roots); return 1;
        }
    }
    int found = root_path(m->dir, rest, out, n)""")
    ])
    hle_fs_text = (host / "hle_fs.c").read_text(encoding="utf-8")
    if 'song table %s' not in hle_fs_text:
        patch(host / "hle_fs.c", [
            ('        if (root_path(root, rest, candidate, sizeof candidate) && !access(candidate, F_OK)) {',
             """        if (root_path(root, rest, candidate, sizeof candidate) && !access(candidate, F_OK)) {
            const char *leaf=strrchr(rest,'/');
            if(leaf && (!strcmp(leaf,"/pv_db.txt") || !strcmp(leaf,"/pv_field.txt") ||
                    !strcmp(leaf,"/stage_data.bin") || !strcmp(leaf,"/mot_db.farc") ||
                    !strcmp(leaf,"/auth_3d_db.bin") || !strcmp(leaf,"/obj_db.bin") ||
                    !strcmp(leaf,"/tex_db.bin") || !strcmp(leaf,"/spr_db.bin") || !strcmp(leaf,"/aet_db.bin"))){
                struct stat st;
                if(stat(candidate,&st)==0){
                    static long long last_spr_sz=-1;
                    long long sz=(long long)st.st_size;
                    if(strcmp(leaf,"/spr_db.bin")!=0 || __atomic_exchange_n(&last_spr_sz,sz,__ATOMIC_RELAXED)!=sz)
                        LOG("[DivaMix+] song table %s (%lld bytes)",leaf+1,sz);
                }
            }""")
        ])
    if 'mod scene file' not in hle_fs_text:
        patch(host / "hle_fs.c", [
            ('            root_path(root, sub, candidate, sizeof candidate) && !access(candidate, F_OK)) {',
             """            root_path(root, sub, candidate, sizeof candidate) && !access(candidate, F_OK)) {
            if(!strncmp(sub,"/rom/auth_3d/CAMPV",18) || !strncmp(sub,"/rom/rob/mot_PV",15))
                LOG("[DivaMix+] mod scene file %.42s",sub);""")
        ])
    # Case-insensitive overlay fallback for mixed-case Windows/MM+ mod files,
    # and AOC (DLC) overlay interception so mod packs can override DLC assets.
    patch(host / "hle_fs.c", [
        ("#include <stdio.h>", "#include <stdio.h>\n#include <strings.h>"),
        ("typedef struct { char name[32]; char dir[1024]; char overlay[4096]; char commit[1024]; int ro; } mount_t;",
         """typedef struct { char name[32]; char dir[1024]; char *overlay; char commit[1024]; int ro; } mount_t;
static void diva_set_overlay(mount_t *m, const char *val) {
    free(m->overlay);
    m->overlay = NULL;
    if (!val || !*val) return;
    m->overlay = strdup(val);
    if (!m->overlay) die("rom overlay allocation failed");
    static int logged = 0;
    if (!logged) {
        logged = 1;
        int n = 0;
        for (const char *p = val; *p; ) {
            while (*p == ':') p++;
            if (!*p) break;
            n++;
            while (*p && *p != ':') p++;
        }
        LOG("[DivaMix+] mounted %d overlay layers", n);
    }
}"""),
        ("""    g_mnt[g_nmnt].ro = ro; g_mnt[g_nmnt].overlay[0] = 0; g_mnt[g_nmnt].commit[0] = 0;
    if (!strcmp(name, "rom") && getenv("DM_ROMFS_OVERLAY"))
        strlcpy(g_mnt[g_nmnt].overlay, getenv("DM_ROMFS_OVERLAY"), sizeof g_mnt[0].overlay);""",
         """    g_mnt[g_nmnt].ro = ro; g_mnt[g_nmnt].overlay = NULL; g_mnt[g_nmnt].commit[0] = 0;
    if (!strcmp(name, "rom") && getenv("DM_ROMFS_OVERLAY"))
        diva_set_overlay(&g_mnt[g_nmnt], getenv("DM_ROMFS_OVERLAY"));"""),
        ('g_mnt[g_nmnt - 1].overlay[0] ? " (overlay first)" : ""',
         '(g_mnt[g_nmnt - 1].overlay && g_mnt[g_nmnt - 1].overlay[0]) ? " (overlay first)" : ""'),
        ("if (g_mnt[i].overlay[0] && !create)",
         "if (g_mnt[i].overlay && g_mnt[i].overlay[0] && !create)"),
        ("            strlcpy(g_mnt[i].overlay, getenv(\"DM_ROMFS_OVERLAY\"), sizeof g_mnt[i].overlay); break;",
         "            diva_set_overlay(&g_mnt[i], getenv(\"DM_ROMFS_OVERLAY\")); break;"),
        ("    char (*names)[0x301] = calloc(2048, sizeof *names);",
         "    int names_cap = 2048;\n    char (*names)[0x301] = calloc(names_cap, sizeof *names);"),
        ("    const char **all = calloc(65, sizeof *all);",
         "    int cap = 256;\n    const char **all = calloc(cap, sizeof *all);"),
        ('    for (char *root = strtok_r(roots, ":", &save); root && nr < 65; root = strtok_r(NULL, ":", &save)) all[nr++] = root;',
         """    for (char *root = strtok_r(roots, ":", &save); root; root = strtok_r(NULL, ":", &save)) {
        if (nr >= cap) {
            cap *= 2;
            const char **tmp = realloc(all, (size_t)cap * sizeof *all);
            if (!tmp) die("rom overlay directory snapshot allocation failed");
            all = tmp;
        }
        all[nr++] = root;
    }"""),
        ("        if (!root_path(all[ri], rest, parent, 1024)) continue;",
         "        if (!root_path(all[ri], rest, parent, 1024) && !root_path_icase(all[ri], rest, parent, 1024)) continue;"),
        ("            if (!dup && nn < 2048) strlcpy(names[nn++], guest, sizeof names[0]);",
         """            if (!dup) {
                if (nn >= names_cap) {
                    names_cap *= 2;
                    char (*tmp_names)[0x301] = realloc(names, (size_t)names_cap * sizeof *names);
                    if (!tmp_names) die("rom overlay directory snapshot allocation failed");
                    names = tmp_names;
                }
                strlcpy(names[nn++], guest, sizeof names[0]);
            }"""),
        ("if (g_mnt[i].overlay[0]) dir_snapshot(h, &g_mnt[i], c + 1);",
         "if (g_mnt[i].overlay && g_mnt[i].overlay[0]) dir_snapshot(h, &g_mnt[i], c + 1);"),
        ("static int rom_overlay_path(", """static int path_component_icase(char *parent, size_t n, const char *name) {
    const dir_index *x = dir_index_get(parent);
    if (!x || !x->n) { errno = ENOENT; return 0; }
    const name_ent *hit = NULL;
    for (size_t i = 0; i < x->n; i++) {
        if (!strcasecmp(x->e[i].guest, name)) { hit = &x->e[i]; break; }
    }
    if (!hit) { errno = ENOENT; return 0; }
    size_t len = strlen(parent), k = strlen(hit->phys);
    if (len + k + 2 > n) { errno = ENAMETOOLONG; return 0; }
    parent[len] = '/'; memcpy(parent + len + 1, hit->phys, k + 1); return 1;
}
static int layer_has_top_icase(const char *root, const char *rest) {
    const char *p = rest + strspn(rest, "/");
    if (!*p) return 1;
    const char *end = strchr(p, '/');
    size_t k = end ? (size_t)(end - p) : strlen(p);
    if (!k || k >= 0x300) return 1;
    char top[0x301]; memcpy(top, p, k); top[k] = 0;
    const dir_index *x = dir_index_get(root);
    if (!x) return 1;
    name_ent key = {top, NULL};
    if (bsearch(&key, x->e, x->n, sizeof *x->e, name_ent_cmp)) return 1;
    for (size_t i = 0; i < x->n; i++) if (!strcasecmp(x->e[i].guest, top)) return 1;
    return 0;
}
static int root_path_icase(const char *root, const char *rest, char *out, size_t n) {
    strlcpy(out, root, n);
    while (*rest) {
        while (*rest == '/') rest++;
        if (!*rest) break;
        const char *end = strchr(rest, '/'); if (!end) end = rest + strlen(rest);
        size_t k = end - rest; char part[0x301];
        if (k >= sizeof part) { errno = ENAMETOOLONG; return 0; }
        memcpy(part, rest, k); part[k] = 0;
        if (!strcmp(part, "..")) { errno = ENOENT; return 0; }
        if (strcmp(part, ".") && !path_component(out, n, part, 0, 1) && !path_component_icase(out, n, part)) return 0;
        rest = end;
    }
    return 1;
}
static int rom_overlay_path("""),
        ("        if (root_path(root, rest, candidate, sizeof candidate) && !access(candidate, F_OK)) {",
         "        if (layer_has_top_icase(root, rest) && (root_path(root, rest, candidate, sizeof candidate) || root_path_icase(root, rest, candidate, sizeof candidate)) && !access(candidate, F_OK)) {"),
        ("            root_path(root, sub, candidate, sizeof candidate) && !access(candidate, F_OK)) {",
         "            layer_has_top_icase(root, sub) && (root_path(root, sub, candidate, sizeof candidate) || root_path_icase(root, sub, candidate, sizeof candidate)) && !access(candidate, F_OK)) {"),
        ("    return mount(name, dir, 1);   // mount_ex logs it", """    Result r = mount(name, dir, 1);   // mount_ex logs it
    if (r == RES_OK && getenv("DM_ROMFS_OVERLAY")) {
        PATH_LOCK();
        pthread_mutex_lock(&g_lock);
        for (int i = 0; i < g_nmnt; i++) if (!strcmp(g_mnt[i].name, name)) {
            diva_set_overlay(&g_mnt[i], getenv("DM_ROMFS_OVERLAY")); break;
        }
        pthread_mutex_unlock(&g_lock);
    }
    return r;"""),
        ("            int dup = 0; for (int j = 0; j < nn; j++) if (!strcmp(names[j], guest)) { dup = 1; break; }",
         "            int dup = 0; for (int j = 0; j < nn; j++) if (!strcasecmp(names[j], guest)) { dup = 1; break; }")
    ])
    patch(host / "loader.c", [
        ("static void map_image(module_t *m, const char *dir);",
         '#include "diva_plugin.inc"\nstatic void map_image(module_t *m, const char *dir);'),
        ("memcpy(m->base, raw, fl); memcpy(a, raw + fl, sz - fl); free(raw); revert_cuts(m, dir); install_key_page(m);",
         "memcpy(m->base, raw, fl); memcpy(a, raw + fl, sz - fl); free(raw); revert_cuts(m, dir); install_key_page(m);\n        diva_plugin_boot(m);")
    ])
    present = "NVN(nvnQueuePresentTexture, void, NVNqueue *q, NVNwindow *w, int idx) {"
    patch(engine / "gfx/nvn/hle_nvn.c",[
        (present, present + "\n    extern void diva_plugin_frame(void);\n    diva_plugin_frame();")
    ])
    header = android / "overlay_layout.h"
    old = "OVM_DIVA_GRAPHICS, OVM_FPS, OVM_SR, OVM_SHARP"
    if old in header.read_text(encoding="utf-8"):
        patch(header, [(old,"OVM_DIVA_GRAPHICS, OVM_FPS, OVM_DIVA_HOME, OVM_SHARP")])
    if "OVM_PAD, OVM_AUDIO, -1}" in header.read_text(encoding="utf-8"):
        patch(header,[("OVM_PAD, OVM_AUDIO, -1}", "OVM_PAD, OVM_AUDIO, OVM_CAMERA}")])
    if "OVM_RECORD" not in header.read_text(encoding="utf-8"):
        patch(header, [
            ("#define OVM_PER_TAB 9", "#define OVM_PER_TAB 10"),
            ("OVM_AUDIO, OVM_TOUCH,", "OVM_AUDIO, OVM_TOUCH, OVM_DIVA_HOME,"),
            ("{OVM_OVERLAY, OVM_TOUCH, OVM_MENU_BTN, OVM_OPACITY, OVM_EDIT, OVM_ZONE, OVM_RUMBLE, OVM_PAD, OVM_AUDIO}",
             "{OVM_OVERLAY, OVM_MENU_BTN, OVM_OPACITY, OVM_EDIT, OVM_ZONE, OVM_RUMBLE, OVM_PAD, OVM_AUDIO, OVM_CAMERA, -1}"),
            ("OVM_ZONE, OVM_EXTERNAL_SIZE, OVM_DISPLAY", "OVM_ZONE, OVM_EXTERNAL_SIZE, OVM_CAMERA, OVM_PV_CLEAN, OVM_DISPLAY"),
            ("OVM_ROW_GRAPH, -1, -1, -1, -1}", "OVM_ROW_GRAPH, OVM_PV_CLEAN, -1, -1, -1, -1}"),
            ("OVM_SIZE, -1, -1, -1, -1, -1}", "OVM_SIZE, -1, -1, -1, -1, -1, -1}"),
        ])
        patch(android / "overlay_layout.h",[
            ("OVM_DISPLAY, OVM_RESUME, OVM_TAB, OVM_N", "OVM_DISPLAY, OVM_RESUME, OVM_TAB, OVM_DIVA_GRAPHICS, OVM_AUTOPLAY, OVM_N"),
            ("{OVM_FPS, OVM_SR, OVM_SHARP, OVM_DISPLAY, OVM_MODE, OVM_EXPORT, OVM_IMPORT, OVM_EXTERNAL_SIZE, -1}",
             "{OVM_DIVA_GRAPHICS, OVM_DIVA_HOME, OVM_MODE, OVM_AUTOPLAY, OVM_DISPLAY, OVM_FPS, OVM_SHARP, OVM_EXPORT, OVM_IMPORT, OVM_EXTERNAL_SIZE}")
        ])
    patch(android / "front_android.c",[
        ('static void ed_open(void); static void sp_open(void); static void save_export(void);',
         'static void ed_open(void); static void sp_open(void); static void save_export(void);\nstatic jmethodID diva_graphics_method;\n__attribute__((weak)) extern int diva_autoplay_get(void);\n__attribute__((weak)) extern void diva_autoplay_set(int on);'),
        ('    if (activity_class) diva_editor_method =', '''    if (activity_class) diva_graphics_method = (*env)->GetMethodID(env, activity_class, "openGraphics", "()V");
    if ((*env)->ExceptionCheck(env)) (*env)->ExceptionClear(env);
    if (activity_class) diva_editor_method ='''),
        ('    else if (item == OVM_EXPORT) {', '''    else if (item == OVM_DIVA_GRAPHICS) { menu_java(diva_graphics_method, "Graphics"); }
    else if (item == OVM_AUTOPLAY) { if (diva_autoplay_set && diva_autoplay_get) { diva_autoplay_set(!diva_autoplay_get()); atomic_fetch_add(&g_fps_ver, 1); } }
    else if (item == OVM_EXPORT) {'''),
        ('    else if ((bit == DM_BTN_LEFT || bit == DM_BTN_RIGHT) && item == OVM_DISPLAY)',
         '    else if ((bit == DM_BTN_LEFT || bit == DM_BTN_RIGHT) && item == OVM_AUTOPLAY) menu_do(OVM_AUTOPLAY);\n    else if ((bit == DM_BTN_LEFT || bit == DM_BTN_RIGHT) && item == OVM_DISPLAY)')
    ])
    if "OVM_RECORD" not in (android / "gfx_vk_present.c").read_text(encoding="utf-8"):
        patch(android / "gfx_vk_present.c",[
            ('    case OVM_EDIT: return TR("Edit layout",', '    case OVM_DIVA_GRAPHICS: return "Graphics";\n    case OVM_AUTOPLAY: return "Auto-play";\n    case OVM_EDIT: return TR("Edit layout",'),
            ('    case OVM_EDIT: return TR("Edit",', '    case OVM_DIVA_GRAPHICS: return "Open";\n    case OVM_EDIT: return TR("Edit",'),
            ('static const char *ovm_mode(int i)',
             '__attribute__((weak)) extern int diva_autoplay_get(void);\nstatic const char *ovm_autoplay(int i) { return i ? "On" : "Off"; }\nstatic const char *ovm_mode(int i)'),
            ('static const char *ovm_seg(int it, int i) { return it == OVM_DISPLAY ?',
             'static const char *ovm_seg(int it, int i) { return it == OVM_AUTOPLAY ? ovm_autoplay(i) : it == OVM_DISPLAY ?'),
            ('static int ovm_segs(int it) { return it == OVM_DISPLAY ?',
             'static int ovm_segs(int it) { return it == OVM_AUTOPLAY ? 2 : it == OVM_DISPLAY ?'),
            ('int n = ovm_segs(it), cur = it == OVM_DISPLAY ?',
             'int n = ovm_segs(it), cur = it == OVM_AUTOPLAY ? (diva_autoplay_get ? diva_autoplay_get() != 0 : 0) : it == OVM_DISPLAY ?'),
            ('    if (menu >= 0) g_fg_menu = now;', '''    extern float diva_screen_dim(void);
    float dim = diva_screen_dim();
    if (menu < 0 && dim > 0) ov_rect(cb,0,0,W,H,bx-2,by-2,bx+2,by+2,dim);
    if (menu >= 0) g_fg_menu = now;''')
        ])

    patch(android / "front_android.c", [
        ('#include "diva_controls.inc"', 'static jmethodID diva_home_method;\n#include "diva_controls.inc"'),
        ("    if (activity_class) diva_graphics_method =", """    if (activity_class) diva_home_method = (*env)->GetMethodID(env, activity_class, "returnHome", "()V");
    if ((*env)->ExceptionCheck(env)) (*env)->ExceptionClear(env);
    if (activity_class) diva_graphics_method ="""),
        ("    else if (item == OVM_EDIT) {", """    else if (item == OVM_DIVA_HOME) { menu_java(diva_home_method,"Main menu"); return; }
    else if (item == OVM_EDIT) {""")
    ])
    patch(android / "gfx_vk_present.c", [
        ('    case OVM_DIVA_GRAPHICS: return "Graphics";', '    case OVM_DIVA_HOME: return "Return to main menu";\n    case OVM_DIVA_GRAPHICS: return "Graphics";'),
        ('    case OVM_DIVA_GRAPHICS: return "Open";', '    case OVM_DIVA_HOME: return "Exit";\n    case OVM_DIVA_GRAPHICS: return "Open";')
    ])
    patch(android / "perf_android.c", [
        ("static _Atomic int g_fps_pin = -1;", """#include <jni.h>
static _Atomic int g_fps_pin = -1;
static _Atomic int diva_warm;
JNIEXPORT void JNICALL Java_org_megamix_launcher_TrialGame_thermalLimit(JNIEnv *env,jclass cls,jboolean warm){
    (void)env; (void)cls;
    atomic_store(&diva_warm, warm != 0);
}"""),
        ("    return atomic_load(&g_adapt) && !atomic_load(&g_game_mode_performance);",
         "    return atomic_load(&diva_warm) || (atomic_load(&g_adapt) && !atomic_load(&g_game_mode_performance));"),
        ("int v = dm_pacing_pin();","int v = atomic_load(&diva_warm) ? 30 : dm_pacing_pin();"),
        ("if (H.increase && over >= 3", "if (!atomic_load(&diva_warm) && H.increase && over >= 3"),
    ])
    # The NDK 31 host also runs on API 29. A strong reference would prevent
    # Android 10 from loading the whole library, even before the first frame.
    perf = android / "perf_android.c"
    text = perf.read_text(encoding="utf-8")
    if 'dlsym(RTLD_DEFAULT, "ANativeWindow_setFrameRate")' not in text:
        anchor = '    int r = ANativeWindow_setFrameRate(w, (float)fps, ANATIVEWINDOW_FRAME_RATE_COMPATIBILITY_FIXED_SOURCE);'
        extra = '' if 'getenv("DIVAMIX_REFRESH")' in text else """    const char *request = getenv("DIVAMIX_REFRESH");
    if(request && !atomic_load(&diva_warm)) fps=atoi(request);
"""
        patch(perf, [(anchor,extra+"""    typedef int32_t (*diva_set_rate)(ANativeWindow *,float,int8_t);
    diva_set_rate set_rate=(diva_set_rate)dlsym(RTLD_DEFAULT, "ANativeWindow_setFrameRate");
    if(!set_rate)return;
    int r=set_rate(w,(float)fps,ANATIVEWINDOW_FRAME_RATE_COMPATIBILITY_FIXED_SOURCE);""")])

    # Update engines which already have the first pad remap applied.
    front=android / "front_android.c"
    remap="    b=diva_remap(p,b,pad_labels(),&lx,&ly,&rx,&ry);\n"
    current=front.read_text(encoding="utf-8")
    # Normalize old test hosts with duplicate mapping, then install one pass.
    if remap in current:
        clean=current.replace(remap,"")
        if "diva_pv_input(1," in clean:
            clean=clean.replace("    if(!p){\n        ly=-ly;ry=-ry;",remap+"    if(!p){\n        ly=-ly;ry=-ry;")
        if current!=clean:front.write_text(clean,encoding="utf-8",newline="\n")
    (android / "diva_gamepad.inc").write_bytes((source / "trial/gamepad.inc").read_bytes())
    patch(android / "front_android.c",[
        ("static void pad_publish(int p) {", '#include "diva_gamepad.inc"\nstatic void pad_publish(int p) {'),
        ("    dm_pad_set_player(p, b, lx, -ly, rx, -ry);", """    b=diva_remap(p,b,pad_labels(),&lx,&ly,&rx,&ry);
    if(!p){
        ly=-ly;ry=-ry;
        diva_pv_input(1,&b,&lx,&ly,&rx,&ry);
        ly=-ly;ry=-ry;
    }
    dm_pad_set_player(p, b, lx, -ly, rx, -ry);"""),
        ("    g_noslot[i] = g_noslot[--g_nnoslot];   // (it holds a slot now)", """    diva_pad_attach(p,key);
    g_noslot[i] = g_noslot[--g_nnoslot];   // (it holds a slot now)""")
    ])

    patch(front,[
        ('#include "diva_gamepad.inc"', '''extern int diva_pv_clean(void);
extern void diva_pv_reset_input(void);
extern void diva_pv_toggle(int);
extern void diva_pv_input(int,uint64_t*,int32_t*,int32_t*,int32_t*,int32_t*);
#include "diva_gamepad.inc"'''),
        ("    dm_input_set(btn, lx, ly, rx, ry);", """    diva_pv_input(0,&btn,&lx,&ly,&rx,&ry);
    dm_input_set(btn, lx, ly, rx, ry);"""),
        ("    else if (item == OVM_AUDIO) {", """    else if (item == OVM_CAMERA || item == OVM_PV_CLEAN) {
        diva_pv_toggle(item==OVM_PV_CLEAN); return;
    }
    else if (item == OVM_AUDIO) {"""),
        ("int dm_overlay_visible(void) { return", "int dm_overlay_visible(void) { if(diva_pv_clean())return 2; return"),
        ("int dm_overlay_fps(void) { return", "int dm_overlay_fps(void) { if(diva_pv_clean())return 0; return"),
        ("    atomic_store(&g_menu_hi, hi); atomic_store(&g_menu_scroll, 0);", "    diva_pv_reset_input();\n    atomic_store(&g_menu_hi, hi); atomic_store(&g_menu_scroll, 0);")
    ])
    patch(android / "gfx_vk_present.c",[
        ('    case OVM_DIVA_HOME: return "Return to main menu";', '''    case OVM_CAMERA: return "PV Freecam";
    case OVM_PV_CLEAN: return "Clean PV view";
    case OVM_DIVA_HOME: return "Return to main menu";'''),
        ('    case OVM_DIVA_HOME: return "Exit";', '''    case OVM_CAMERA: case OVM_PV_CLEAN: {
        extern int diva_pv_status(int);
        int state=diva_pv_status(it==OVM_PV_CLEAN);
        return state<0?"PV only":state?"On":"Off";
    }
    case OVM_DIVA_HOME: return "Exit";''')
    ])

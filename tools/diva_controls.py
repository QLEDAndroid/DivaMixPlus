"""Connect the DivaMix+ editor to nx2android v0.5.0 input and presentation."""
from pathlib import Path

from mali_present import patch


def configure_controls(android):
    header = android / "overlay_layout.h"
    # Upgrade existing .12 hosts as well as a fresh nx2android checkout.
    present = android / "gfx_vk_present.c"
    legacy = [
        ("if(index==4){b[0]=.086f*H;b[1]=.266f*H;}", "if(index==4){b[0]=W-.415f*H;b[1]=.099f*H;}"),
        ("c->btn==DM_BTN_A?3:-1;", "c->btn==DM_BTN_A?3:c->btn==DM_BTN_L?4:c->btn==DM_BTN_R?5:c->btn==DM_BTN_PLUS?6:-1;"),
        ("b[1]=H*(0.255f+index*0.165f);", """b[1]=H*(0.255f+index*0.165f);
        if(index==4){b[0]=W-.415f*H;b[1]=.099f*H;}
        if(index==5){b[0]=W-.25f*H;b[1]=.099f*H;}
        if(index==6)b[1]=.915f*H;"""),
        ("SP_DIVA_A, SP_DIVA_UP,", "SP_DIVA_A, SP_DIVA_L, SP_DIVA_R, SP_DIVA_PLUS, SP_DIVA_UP,"),
        ('{"X","Y","B","A"};', '{"X","Y","B","A","L","R","+"};')
    ]
    for file in (header, present):
        contents=file.read_text(encoding="utf-8")
        patch(file, [(a,b) for a,b in legacy if a in contents])
    patch(header, [
        ("#define OV_N DM_AOV_N", """#define OV_N DM_AOV_N
int diva_touch_faces(void);
static inline int diva_face_box(const ov_ctl *c,float W,float H,float b[4]) {
    if(c->kind!=OV_BUTTON)return -1;
    int index=c->btn==DM_BTN_X?0:c->btn==DM_BTN_Y?1:c->btn==DM_BTN_B?2:c->btn==DM_BTN_A?3:c->btn==DM_BTN_L?4:c->btn==DM_BTN_R?5:c->btn==DM_BTN_PLUS?6:-1;
    if(index>=0){
        b[0]=W-H*0.086f; b[1]=H*(0.255f+index*0.165f);
        if(index==4){b[0]=W-.415f*H;b[1]=.099f*H;}
        if(index==5){b[0]=W-.25f*H;b[1]=.099f*H;}
        if(index==6)b[1]=.915f*H;
        b[2]=b[3]=H*0.066f;
    }
    return index;
}"""),
        ("static inline void ov_box(", """int diva_box(int index, float out[5]);
static inline void diva_responsive_box(const ov_ctl *L, int n, int idx, float W, float H, int dpi, float out[5]) {
    if (W <= 0 || H <= 0 || idx < 0 || idx >= n || n > 32) {
        out[0] = out[1] = 0.5f; out[2] = out[3] = 0.05f; out[4] = 1.0f; return;
    }
    float short_side = fminf(W, H);
    float face_ref = 0.1f;
    for (int i = 0; i < n; i++) {
        if (L[i].kind == OV_BUTTON && L[i].btn == DM_BTN_A) { face_ref = L[i].w; break; }
    }
    float raw_face = face_ref * short_side;
    float target_face = raw_face;
    int tablet_aspect = (W / H <= 1.75f);
    if (dpi > 0 && dpi < 0xfffe) {
        float min_px = (tablet_aspect ? 18.0f : 10.0f) * (float)dpi / 25.4f;
        float max_px = (tablet_aspect ? 19.5f : 13.0f) * (float)dpi / 25.4f;
        target_face = fminf(max_px, fmaxf(min_px, raw_face));
    }
    float s = target_face / (face_ref * short_side);
    float top_strip = 0.0f;
    for (int i = 0; i < n; i++) if (L[i].ax == 0.5f) top_strip = fmaxf(top_strip, L[i].y + L[i].h * 0.5f);

    float cx[32], cy[32], hw[32], hh[32];
    float min_gap = fmaxf(tablet_aspect ? 6.0f : 4.0f, (tablet_aspect ? 0.014f : 0.008f) * short_side);
    float edge_pad = fmaxf(tablet_aspect ? 8.0f : 2.0f, (tablet_aspect ? 0.016f : 0.004f) * short_side);

    for (int pass = 0; pass < 8; pass++) {
        float unit = s * short_side;
        float left_r = 0.0f, right_l = W, menu_l = W * 0.5f, menu_r = W * 0.5f, menu_b = 0.0f;
        float over_scale = 1.0f;
        for (int i = 0; i < n; i++) {
            const ov_ctl *c = &L[i];
            float cw = c->w, ch = c->h;
            if (tablet_aspect) {
                if (c->kind == OV_STICK_L || c->kind == OV_STICK_R) cw = ch = 1.72f * face_ref;
                else if (c->kind == OV_DPAD) cw = ch = 2.85f * face_ref;
            }
            hw[i] = cw * unit * 0.5f;
            hh[i] = ch * unit * 0.5f;
            cx[i] = c->ax * W + c->x * unit;
            int is_top = (c->ax == 0.5f) || (c->y - c->h * 0.5f < top_strip);
            cy[i] = is_top ? (c->y * unit) : (H - (1.0f - c->y) * unit);
            if (c->ax == 0.0f) {
                if (cx[i] + hw[i] > left_r) left_r = cx[i] + hw[i];
                if (cx[i] - hw[i] < edge_pad) {
                    over_scale = fminf(over_scale, (cx[i] - edge_pad) / fmaxf(1.0f, hw[i]));
                }
            } else if (c->ax == 1.0f) {
                if (cx[i] - hw[i] < right_l) right_l = cx[i] - hw[i];
            } else {
                menu_l = fminf(menu_l, cx[i] - hw[i]);
                menu_r = fmaxf(menu_r, cx[i] + hw[i]);
                menu_b = fmaxf(menu_b, cy[i] + hh[i]);
            }
        }
        if (left_r + min_gap > right_l) {
            float used = left_r + (W - right_l);
            float avail = W - min_gap - 2.0f * edge_pad;
            if (used > 0 && avail > 0) over_scale = fminf(over_scale, avail / used * 0.99f);
        }
        for (int i = 0; i < n; i++) {
            const ov_ctl *c = &L[i];
            if (c->ax == 0.5f) continue;
            int is_top = (c->y - c->h * 0.5f < top_strip);
            if (!is_top) {
                int hits_menu = (cx[i] + hw[i] + min_gap > menu_l) && (cx[i] - hw[i] - min_gap < menu_r);
                float top_limit = hits_menu ? (menu_b + min_gap) : edge_pad;
                if (cy[i] - hh[i] < top_limit) {
                    float up = (1.0f - c->y + c->h * 0.5f) * unit + top_limit;
                    if (up > 0) over_scale = fminf(over_scale, (H - edge_pad) / up * 0.99f);
                }
            } else {
                if (c->ax == 0.0f && cx[i] + hw[i] + min_gap > menu_l) {
                    float need = cx[i] + hw[i] + min_gap;
                    if (need > 0) over_scale = fminf(over_scale, menu_l / need * 0.99f);
                }
                if (c->ax == 1.0f && cx[i] - hw[i] - min_gap < menu_r) {
                    float need = W - (cx[i] - hw[i] - min_gap);
                    if (need > 0) over_scale = fminf(over_scale, (W - menu_r) / need * 0.99f);
                }
            }
            if (cy[i] + hh[i] > H - edge_pad) {
                over_scale = fminf(over_scale, (H - edge_pad) / (cy[i] + hh[i]) * 0.99f);
            }
            if (cy[i] - hh[i] < edge_pad) {
                over_scale = fminf(over_scale, (H - edge_pad) / (H - (cy[i] - hh[i])) * 0.99f);
            }
        }
        if (over_scale >= 0.999f) break;
        s *= fmaxf(0.25f, over_scale);
    }

    for (int iter = 0; iter < 6; iter++) {
        int moved = 0;
        for (int i = 0; i < n; i++) {
            for (int j = i + 1; j < n; j++) {
                float ox = (hw[i] + hw[j] + min_gap * 0.5f) - fabsf(cx[i] - cx[j]);
                float oy = (hh[i] + hh[j] + min_gap * 0.5f) - fabsf(cy[i] - cy[j]);
                if (ox > 0.0f && oy > 0.0f) {
                    moved = 1;
                    if (ox < oy) {
                        float push = ox * 0.5f + 0.5f;
                        if (cx[i] <= cx[j]) { cx[i] -= push; cx[j] += push; }
                        else { cx[i] += push; cx[j] -= push; }
                    } else {
                        float push = oy * 0.5f + 0.5f;
                        if (cy[i] <= cy[j]) { cy[i] -= push; cy[j] += push; }
                        else { cy[i] += push; cy[j] -= push; }
                    }
                }
            }
        }
        for (int i = 0; i < n; i++) {
            float lo_x = hw[i] + edge_pad, hi_x = W - hw[i] - edge_pad;
            float lo_y = hh[i] + edge_pad, hi_y = H - hh[i] - edge_pad;
            if (cx[i] < lo_x) cx[i] = lo_x;
            if (cx[i] > hi_x) cx[i] = hi_x;
            if (cy[i] < lo_y) cy[i] = lo_y;
            if (cy[i] > hi_y) cy[i] = hi_y;
        }
        if (!moved) break;
    }

    out[0] = cx[idx] / W;
    out[1] = cy[idx] / H;
    out[2] = (2.0f * hw[idx]) / W;
    out[3] = (2.0f * hh[idx]) / H;
    out[4] = 1.0f;
}
static inline void ov_box("""),
        ("b[1] += y0;", """b[1] += y0;
    float custom[5];
    if (diva_box(i, custom)) {
        b[2] = W * custom[2] / 2; b[3] = H * custom[3] / 2;
        b[0] = fminf(W-b[2], fmaxf(b[2], custom[0]*W));
        b[1] = y0 + fminf(H-b[3], fmaxf(b[3], custom[1]*H));
    } else if (!dm_overlay_custom(l, i, &mx, &my, &cs)) {
        diva_responsive_box(OV_LAYOUTS[l], OV_N, i, W, H, dm_overlay_dpi(), custom);
        b[0] = custom[0] * W;
        b[1] = y0 + custom[1] * H;
        b[2] = custom[2] * W * 0.5f * cs;
        b[3] = custom[3] * H * 0.5f * cs;
    }"""),
        ("#define OV_MENU_PAD 0.03f", "#define OV_MENU_PAD 0.03f\n#define DIVA_TITLE 0.055f"),
    ])
    code = header.read_text(encoding="utf-8")
    if "OVM_VIEW_ROWS * OV_MENU_ROW + 2 * OV_MENU_PAD + DIVA_TITLE" not in code:
        before = "OVM_VIEW_ROWS * OV_MENU_ROW + 2 * OV_MENU_PAD"
        if code.count(before) != 3:
            raise RuntimeError("Unexpected menu geometry")
        code = code.replace(before, before + " + DIVA_TITLE")
        header.write_text(code, encoding="utf-8", newline="\n")
    patch(header, [("(OV_MENU_PAD + slot * OV_MENU_ROW)", "(DIVA_TITLE + OV_MENU_PAD + slot * OV_MENU_ROW)")])

    native = Path(__file__).resolve().parents[1] / "trial/controls.inc"
    (android / "diva_controls.inc").write_bytes(native.read_bytes())
    front = android / "front_android.c"
    patch(front, [
        ("    if (!vis) return -1;", """    if(vis==3 && !atomic_load(&g_menu) && diva_touch_faces()) {
        for(int i=0;i<OV_N;i++){
            float box[4];
            if(diva_face_box(&OV_CTLS[i],W,H,box)<0)continue;
            if(fabsf(x-box[0])<=box[2] && fabsf(y-box[1])<=box[3])return i;
        }
    }
    if(vis==3 && !atomic_load(&g_menu) && diva_touch_faces() && diva_arrow_hit(x,y,W,H)){
        for(int i=0;i<OV_N;i++)if(OV_CTLS[i].kind==OV_DPAD)return i;
    }
    if (!vis) return -1;"""),
        ("if (k->kind == OV_BUTTON) btn |= ov_button_bits(OV_CTLS, k, x, y, W, H);", """if (k->kind == OV_BUTTON && atomic_load(&g_set_touch)) {
            if(diva_touch_faces() && diva_face_box(k,W,H,b)>=0 &&
               fabsf(x-b[0])<=b[2] && fabsf(y-b[1])<=b[3])btn|=k->btn;
        } else if (k->kind == OV_BUTTON) btn |= ov_button_bits(OV_CTLS, k, x, y, W, H);"""),
        ("static _Atomic int g_set_touch;", """static int diva_restore_docked = -1;
static _Atomic int g_set_touch;"""),
        ("    // A profile DM_TOUCH turns Touch input", """    const char *input_mode=getenv("DIVAMIX_TOUCH_MODE");
    if (input_mode) {
        int direct=atoi(input_mode)==1;
        atomic_store(&g_set_touch,direct);
        atomic_store(&g_set_overlay,!direct);
        seen_touch=1;
    }
    if (atomic_load(&g_set_touch)) {
        const char *old_mode=getenv("DM_OPMODE");
        diva_restore_docked=old_mode && atoi(old_mode);
        setenv("DM_OPMODE","0",1);
    }
    // A profile DM_TOUCH turns Touch input"""),
        ("atomic_load(&g_set_rumble), dm_opmode() != 0,", "atomic_load(&g_set_rumble), diva_restore_docked>=0 ? diva_restore_docked : dm_opmode()!=0,"),
        ("if (on) atomic_store(&g_set_touch, 0);", """if (on) {
            atomic_store(&g_set_touch, 0);
            if(diva_restore_docked>=0){dm_set_opmode(diva_restore_docked);diva_restore_docked=-1;}
        }"""),
        ("atomic_store(&g_set_touch, on); atomic_store(&g_set_overlay, !on);", """if(on){diva_restore_docked=dm_opmode();dm_set_opmode(0);}
        else if(diva_restore_docked>=0){dm_set_opmode(diva_restore_docked);diva_restore_docked=-1;}
        atomic_store(&g_set_touch, on); atomic_store(&g_set_overlay, !on);"""),
        ("else if (item == OVM_MODE) { dm_set_opmode", "else if (item == OVM_MODE) { if(atomic_load(&g_set_touch))return; dm_set_opmode"),
        ("static _Atomic int g_set_opacity = 60;", "static _Atomic int g_set_opacity = 50;"),
        ("act->externalDataPath ? act->externalDataPath : act->internalDataPath);\n    char p[700];",
         """getenv("DIVAMIX_CONTENT_DIR") ? getenv("DIVAMIX_CONTENT_DIR") : (act->externalDataPath ? act->externalDataPath : act->internalDataPath));
    char p[700];"""),
        ("static void menu_java(", '#include "diva_controls.inc"\nstatic void menu_java('),
        ('if (activity_class) g_audio_menu_method =', '''if (activity_class) diva_editor_method = (*env)->GetMethodID(env, activity_class, "openControlEditor", "()V");
    if ((*env)->ExceptionCheck(env)) (*env)->ExceptionClear(env);
    if (activity_class) g_audio_menu_method ='''),
        ("dm_haptics_android_tap(); ed_open(); return;", '''dm_haptics_android_tap();
        if (diva_editor_method) menu_java(diva_editor_method, "touch editor"); else ed_open();
        return;'''),
        ("dy = (y - b[1]) / b[2]", "dy = (y - b[1]) / b[3]"),
        ("g_ptr_origin[id][1], b[2]), H - b[2]", "g_ptr_origin[id][1], b[3]), H - b[3]"),
        ("ov_touch_stick(x - ox, y - oy, b[2]", "ov_touch_stick(x - ox, (y - oy) * b[2] / b[3], b[2]"),
    ])
    present = android / "gfx_vk_present.c"
    patch(present, [
        ("SP_RED, SP_GREY, SP_N", "SP_RED, SP_GREY, SP_DIVA_X, SP_DIVA_Y, SP_DIVA_B, SP_DIVA_A, SP_DIVA_L, SP_DIVA_R, SP_DIVA_ZL, SP_DIVA_ZR, SP_DIVA_PLUS, SP_DIVA_UP, SP_DIVA_DOWN, SP_DIVA_LEFT, SP_DIVA_RIGHT, SP_N"),
        ("i == SP_DISC ? disc : 6;", "i == SP_DISC ? disc : i>=SP_DIVA_X ? 64 : 6;"),
        ("g_ov.sp[i][2] = hw; g_ov.sp[i][3] = hh;", """if (i >= SP_DIVA_L && i <= SP_DIVA_ZR) hh = 36;
        g_ov.sp[i][2] = hw; g_ov.sp[i][3] = hh;"""),
        ("        if (i == SP_DISC) cv_disc", """        if(i>=SP_DIVA_X){
            static const uint8_t edge[4]={18,18,18,255}, shadow[4]={97,97,97,255},
                face[4]={206,206,206,255}, navy[4]={0,0,100,255},
                ps_bg[4]={28,32,44,235}, ps_pill_rim[4]={110,120,148,255},
                ps_green[4]={56,217,169,255}, ps_pink[4]={247,131,172,255},
                ps_blue[4]={92,179,255,255}, ps_red[4]={255,92,124,255};
            static int ps_layout=-1;
            if(ps_layout<0){const char *e=getenv("DIVAMIX_PS_LAYOUT");ps_layout=e && atoi(e)==1;}
            const char *names[]={"X","Y","B","A","L","R","ZL","ZR","+"};
            const char *ps_names[]={"","","","","L1","R1","L2","R2","+"};
            const char *label=i<SP_DIVA_UP?(ps_layout?ps_names[i-SP_DIVA_X]:names[i-SP_DIVA_X]):NULL;
            int is_ps_face=ps_layout && i>=SP_DIVA_X && i<=SP_DIVA_A;
            int is_ps_shld=ps_layout && i>=SP_DIVA_L && i<=SP_DIVA_ZR;
            if(is_ps_face){
                const uint8_t *col=i==SP_DIVA_X?ps_green:i==SP_DIVA_Y?ps_pink:i==SP_DIVA_B?ps_blue:ps_red;
                cv_disc(&strip,x,y,r-2,ps_bg);
                cv_ring(&strip,x,y,r-2,3.0f,col);
            }else if(is_ps_shld){
                float ph=g_ov.sp[i][3]-2;
                cv_rrect(&strip,x-r+2,y-ph,x+r-2,y+ph,ph*0.45f,ps_pill_rim);
                cv_rrect(&strip,x-r+4,y-ph+2,x+r-4,y+ph-2,ph*0.40f,ps_bg);
            }else{
                cv_rrect(&strip,x-r,y-r,x+r,y+r,0,edge);
                cv_rrect(&strip,x-r+2,y-r+2,x+r-3,y+r-3,0,C_WHITE);
                cv_rrect(&strip,x-r+6,y-r+6,x+r-3,y+r-3,0,shadow);
                cv_rrect(&strip,x-r+6,y-r+6,x+r-7,y+r-7,0,face);
            }
            int scale=52/PF_CAP;
            if(ps_layout && i==SP_DIVA_X){
                for(int k=-14;k<=14;k++){
                    float t=(k+14)/28.0f;
                    float ty=(y-r*0.38f)+t*(r*0.74f);
                    float hw=t*(r*0.40f);
                    cv_rrect(&strip,x-hw-2.5f,ty-2.5f,x-hw+2.5f,ty+2.5f,1,ps_green);
                    cv_rrect(&strip,x+hw-2.5f,ty-2.5f,x+hw+2.5f,ty+2.5f,1,ps_green);
                }
                cv_rrect(&strip,x-r*0.40f,y+r*0.32f,x+r*0.40f,y+r*0.39f,1,ps_green);
            }else if(ps_layout && i==SP_DIVA_Y){
                float s=r*0.36f;
                cv_rrect(&strip,x-s,y-s,x+s,y-s+5,1,ps_pink);
                cv_rrect(&strip,x-s,y+s-5,x+s,y+s,1,ps_pink);
                cv_rrect(&strip,x-s,y-s,x-s+5,y+s,1,ps_pink);
                cv_rrect(&strip,x+s-5,y-s,x+s,y+s,1,ps_pink);
            }else if(ps_layout && i==SP_DIVA_B){
                for(int k=-14;k<=14;k++){
                    float d=k*(r*0.36f)/14.0f;
                    cv_rrect(&strip,x+d-2.5f,y+d-2.5f,x+d+2.5f,y+d+2.5f,1,ps_blue);
                    cv_rrect(&strip,x+d-2.5f,y-d-2.5f,x+d+2.5f,y-d+2.5f,1,ps_blue);
                }
            }else if(ps_layout && i==SP_DIVA_A){
                cv_ring(&strip,x,y,r*0.40f,5.0f,ps_red);
            }else if(label && *label){
                cv_text(&strip,x-cv_text_w(label,scale)*0.5f,y,label,scale,is_ps_shld?C_WHITE:navy);
            }else for(int a=-3;a<=3;a++)for(int d=-3;d<=3;d++){
                int dx=i>=SP_DIVA_LEFT?d:a;
                int dy=i>=SP_DIVA_LEFT?a:d;
                if(i==SP_DIVA_RIGHT || i==SP_DIVA_DOWN)dy=-dy;
                if((dy<=0 && abs(dx)<=dy+3) || (dy>0 && abs(dx)<=1))
                    cv_rrect(&strip,x+a*8-4,y+d*8-4,x+a*8+4,y+d*8+4,0,navy);
            }
        } else if (i == SP_DISC) cv_disc"""),
        ("    const ov_theme *th = g_tt[g_ov.lay].ready", """    if(menu<0 && mode==3 && diva_touch_faces()){
        const uint64_t arrows[4]={DM_BTN_UP,DM_BTN_DOWN,DM_BTN_LEFT,DM_BTN_RIGHT};
        for(int row=0;row<4;row++){
            float box[4];diva_arrow_box(row,W,H,box);
            float press=0;
            for(int i=0;i<OV_N;i++)if(OV_CTLS[i].kind==OV_DPAD)press=ov_glow(dm_overlay_pressed(i,arrows[row]),now);
            ov_sprite(cb,SP_DIVA_UP+row,box[0],box[1],box[2]*(1-.09f*press),fminf(1,fmaxf(.66f,op)+.25f*press));
        }
        for(int i=0;i<OV_N;i++){
            float box[4];int index=diva_face_box(&OV_CTLS[i],W,H,box);
            if(index<0)continue;
            float press=ov_glow(dm_overlay_pressed(i,0),now);
            ov_sprite(cb,SP_DIVA_X+index,box[0],box[1],box[2]*(1-.09f*press),fminf(1,fmaxf(.66f,op)+.25f*press));
        }
    }
    const ov_theme *th = g_tt[g_ov.lay].ready"""),
        ("float W = (float)g_sext.width, H = (float)g_sext.height, x0 = cx + s->ox * k, y0 = cy + s->oy * k, x1 = x0 + s->w / t->scale * k, y1 = y0 + s->h / t->scale * k;",
         """float W = (float)g_sext.width, H = (float)g_sext.height, kx = k, ky = k, shape[5];
    const ov_ctl *ctl = &OV_LAYOUTS[t->layout][s->ctl];
    float y0_band = 0, bh = H; ov_band(W, H, &y0_band, &bh);
    int has_box = diva_box(s->ctl, shape);
    if (!has_box) {
        float mx, my, cs = 1;
        if (!dm_overlay_custom(t->layout, s->ctl, &mx, &my, &cs)) {
            diva_responsive_box(OV_LAYOUTS[t->layout], OV_N, s->ctl, W, bh, dm_overlay_dpi(), shape);
            shape[2] *= cs; shape[3] *= cs;
            has_box = 1;
        }
    }
    if (has_box) {
        kx = shape[2] * W / (ctl->w * t->dh);
        ky = shape[3] * bh / (ctl->h * t->dh);
        alpha *= shape[4];
    }
    if (getenv("DIVAMIX_PS_LAYOUT") && ctl->kind == OV_BUTTON &&
        (ctl->btn & (DM_BTN_X|DM_BTN_Y|DM_BTN_B|DM_BTN_A|DM_BTN_L|DM_BTN_R|DM_BTN_ZL|DM_BTN_ZR))) {
        return;
    }
    float x0 = cx + s->ox * kx, y0 = cy + s->oy * ky;
    float x1 = x0 + s->w / t->scale * kx, y1 = y0 + s->h / t->scale * ky;"""),
        ("if (tbound) vkCmdBindDescriptorSets(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, g_ov.layout, 0, 1, &g_ov.set, 0, NULL);",
         """if (tbound) vkCmdBindDescriptorSets(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, g_ov.layout, 0, 1, &g_ov.set, 0, NULL);
    if ((menu < 0 || edit) && mode == 1 && th && getenv("DIVAMIX_PS_LAYOUT")) {
        for (int i = 0; i < OV_N; i++) {
            const ov_ctl *c = &OV_LAYOUTS[th->layout][i];
            if (c->kind != OV_BUTTON || ov_off(c)) continue;
            int ps_idx = c->btn == DM_BTN_X ? 0 : c->btn == DM_BTN_Y ? 1 : c->btn == DM_BTN_B ? 2 : c->btn == DM_BTN_A ? 3 :
                         c->btn == DM_BTN_L ? 4 : c->btn == DM_BTN_R ? 5 : c->btn == DM_BTN_ZL ? 6 : c->btn == DM_BTN_ZR ? 7 : -1;
            if (ps_idx < 0) continue;
            float b[4], press = ov_glow(dm_overlay_pressed(i, 0), now);
            ov_box(c, W, H, b);
            ov_sprite(cb, SP_DIVA_X + ps_idx, b[0], b[1], b[2] * (1.0f - 0.09f * press), fminf(1.0f, op + 0.25f * press));
        }
    }"""),
        ("kx *= t->travel * kc; ky *= t->travel * kc;", """kx *= t->travel * (2*b[2]) / (c->w*t->dh);
            ky *= t->travel * (2*b[3]) / (c->h*t->dh);"""),
    ])
    patch(header, [
        ("#define OV_N DM_AOV_N", """int diva_round(void);
void diva_toggle_faces(void);
#define OV_N DM_AOV_N"""),
    ])
    patch(front, [
        ("        int c = ctl_at(tx, ty, W, H);", """        int c = ctl_at(tx, ty, W, H);
        if(atomic_load(&g_set_touch) && diva_round() && tx>=W-.155f*H && ty<=.16f*H) {
            diva_toggle_faces();g_menu_reveal_ptr=id;g_ptr_ctl[id]=0;
            dm_haptics_android_tap();return;
        }"""),
    ])
    patch(present, [
        ("    float bx = g_ov.sp[SP_BLACK][0], by = g_ov.sp[SP_BLACK][1];", """    float bx = g_ov.sp[SP_BLACK][0], by = g_ov.sp[SP_BLACK][1];
    if(menu<0 && mode==3 && diva_round())
        ov_sprite(cb,diva_touch_faces()?SP_DIVA_RIGHT:SP_DIVA_LEFT,W-.086f*H,.085f*H,.05f*H,.72f);"""),
    ])
    skin_pause(present)


    # A single stock d-pad maps to four independent menu hitboxes. The
    # visible keys share their exact geometry with the touch dispatcher.
    patch(header, [
        ("static const uint64_t OV_DPAD_BITS[4] =", """static inline void diva_arrow_box(int row,float W,float H,float b[4]) {
    b[0]=H*.086f; b[1]=H*(.427f+row*.151f);
    b[2]=b[3]=H*.066f;
}
static inline uint64_t diva_arrow_hit(float x,float y,float W,float H){
    const uint64_t bits[4]={DM_BTN_UP,DM_BTN_DOWN,DM_BTN_LEFT,DM_BTN_RIGHT};
    for(int row=0;row<4;row++){
        float b[4];diva_arrow_box(row,W,H,b);
        if(fabsf(x-b[0])<=b[2] && fabsf(y-b[1])<=b[3])return bits[row];
    }
    return 0;
}
static const uint64_t OV_DPAD_BITS[4] ="""),
    ])
    patch(front, [
        ("        else if (k->kind == OV_DPAD) {", """        else if (k->kind == OV_DPAD && atomic_load(&g_set_touch)) {
            if(diva_touch_faces())btn|=diva_arrow_hit(x,y,W,H);
        } else if (k->kind == OV_DPAD) {"""),
    ])

    # A horizontal fold gets equal halves. Share the geometry with hit testing.
    patch(header, [
        ("    if (!ov_split_on() || dm_external_active()", """    if (getenv("DIVAMIX_HALVES") && !dm_external_active() && W>0 && H>0) {
        *y0 = *bh = H * .5f;
        return 1;
    }
    if (!ov_split_on() || dm_external_active()""")
    ])
    patch(front, [
        ("int dm_overlay_display(void) { return atomic_load(&g_set_display); }", """int dm_overlay_display(void) {
    const char *mode = getenv("DIVAMIX_FIT");
    if (mode) return atoi(mode)==1 ? OV_FILL : atoi(mode)==2 ? OV_STRETCH : OV_FIT;
    return atomic_load(&g_set_display);
}""")
    ])

    # Galaxy Z Fold cover windows are narrow even when rotated. The large
    # inner panel is close to square. Re-evaluate the current surface on resize.
    patch(header, [
        ('    if (getenv("DIVAMIX_HALVES")', '''    if (getenv("DIVAMIX_BOOK_FOLD") && (W > 1.65f*H || H > 1.65f*W)) return 0;
    if (getenv("DIVAMIX_HALVES")''')
    ])

def skin_pause(path):
    code = path.read_text(encoding="utf-8")
    if "/* DivaMix+ Pause Menu */" in code:
        return
    start = code.index("static void ov_menu_panel(")
    end = code.index("\n}", start) + 2
    menu = code[start:end]
    menu = menu.replace("C_WHITE", "ink").replace("C_DIM", "ink").replace("C_ACCENT", "navy")
    menu = menu.replace("C_HI", "light").replace("C_OFF", "shade").replace("C_LINE", "shade")
    menu = menu.replace("k == tab ? ink : ink", "k == tab ? C_WHITE : ink")
    menu = menu.replace("k == cur ? ink : ink", "k == cur ? C_WHITE : ink")
    menu = menu.replace("row == sel ? ink : ink", "ink")
    menu = menu.replace("static void ov_menu_panel(", "/* DivaMix+ Pause Menu */\nstatic void ov_menu_panel(")
    menu = menu.replace("    float p[4]", """    static const uint8_t face[4]={192,192,192,255}, shade[4]={128,128,128,255},
        ink[4]={0,0,0,255}, navy[4]={0,0,128,255}, light[4]={224,224,224,255};
    float p[4]""")
    menu = menu.replace("cv_rrect(cv, 0, 0, p[2], p[3], rh * 0.18f, C_BG);", """cv_rrect(cv, 0, 0, p[2], p[3], 0, ink);
    cv_rrect(cv, 0, 0, p[2]-2, p[3]-2, 0, C_WHITE);
    cv_rrect(cv, 2, 2, p[2]-2, p[3]-2, 0, face);
    float title_h = r[1]-2;
    cv_rrect(cv, 4, 4, p[2]-4, title_h, 0, navy);
    int title_scale = (int)fmaxf(1, (title_h-6) / (PF_CAP+3));
    cv_text(cv, 9, (4+title_h)/2, "Pause Menu", title_scale, C_WHITE);""")
    # cv_button is shared with the keyboard. Give pause actions their own raised face.
    menu = menu.replace("cv_button(target, b, btn, 0, 0);", """cv_rrect(target,b[0],b[1],b[0]+b[2],b[1]+b[3],0,ink);
            cv_rrect(target,b[0],b[1],b[0]+b[2]-1,b[1]+b[3]-1,0,C_WHITE);
            cv_rrect(target,b[0]+2,b[1]+2,b[0]+b[2]-2,b[1]+b[3]-2,0,face);
            cv_text(target,b[0]+(bw-cv_text_w(btn,is))/2,cy,btn,is,ink);""")
    path.write_text(code[:start] + menu + code[end:], encoding="utf-8", newline="\n")

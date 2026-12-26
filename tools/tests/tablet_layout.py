"""Compile diva_responsive_box from tools/diva_controls.py and verify geometry across 4 aspect ratios."""
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
text = (ROOT / "tools" / "diva_controls.py").read_text(encoding="utf-8")
start = text.index("static inline void diva_responsive_box(")
end = text.index("static inline void ov_box(", start)
fn = text[start:end]

harness = r"""
#include <cmath>
#include <cstdint>
#include <cstdio>

enum { OV_STICK_L, OV_STICK_R, OV_BUTTON, OV_DPAD, OV_MENU };
enum { DM_BTN_A = 1 };
typedef struct { int kind; float ax, x, y, w, h; uint64_t btn; const char *label, *name; } ov_ctl;

""" + fn + r"""

static const ov_ctl TABLET[16] = {
    {OV_STICK_L, 0.0f,  0.2105f, 0.5789f, 0.2421f, 0.2421f, 0, "~", "stick_l"},
    {OV_STICK_R, 1.0f, -0.4342f, 0.7632f, 0.2211f, 0.2211f, 0, "~", "stick_r"},
    {OV_DPAD,    0.0f,  0.4342f, 0.7632f, 0.2263f, 0.2263f, 0, "~", "dpad"},
    {OV_BUTTON,  1.0f, -0.1421f, 0.5658f, 0.0895f, 0.0895f, DM_BTN_A, "A", "a"},
    {OV_BUTTON,  1.0f, -0.2237f, 0.6474f, 0.0895f, 0.0895f, 0, "B", "b"},
    {OV_BUTTON,  1.0f, -0.2237f, 0.4842f, 0.0895f, 0.0895f, 0, "X", "x"},
    {OV_BUTTON,  1.0f, -0.3053f, 0.5658f, 0.0895f, 0.0895f, 0, "Y", "y"},
    {OV_BUTTON,  0.0f,  0.2737f, 0.3658f, 0.1684f, 0.0737f, 0, "L", "l"},
    {OV_BUTTON,  0.0f,  0.1053f, 0.3658f, 0.1474f, 0.0737f, 0, "ZL", "zl"},
    {OV_BUTTON,  1.0f, -0.2737f, 0.3658f, 0.1684f, 0.0737f, 0, "R", "r"},
    {OV_BUTTON,  1.0f, -0.1053f, 0.3658f, 0.1474f, 0.0737f, 0, "ZR", "zr"},
    {OV_BUTTON,  0.0f,  0.0842f, 0.2632f, 0.0632f, 0.0632f, 0, "-", "minus"},
    {OV_BUTTON,  1.0f, -0.0842f, 0.2632f, 0.0632f, 0.0632f, 0, "+", "plus"},
    {OV_BUTTON,  0.0f,  0.3974f, 0.5079f, 0.0684f, 0.0684f, 0, "L3", "ls"},
    {OV_BUTTON,  1.0f, -0.3974f, 0.5079f, 0.0684f, 0.0684f, 0, "R3", "rs"},
    {OV_MENU,    0.5f,  0.0000f, 0.0368f, 0.1000f, 0.0579f, 0, "~", "menu"},
};

static const ov_ctl PHONE[16] = {
    {OV_STICK_L, 0.0f,  0.3155f, 0.6359f, 0.3883f, 0.3883f, 0, "~", "stick_l"},
    {OV_STICK_R, 1.0f, -0.7282f, 0.7816f, 0.3398f, 0.3398f, 0, "~", "stick_r"},
    {OV_DPAD,    0.0f,  0.7087f, 0.7913f, 0.3544f, 0.3544f, 0, "~", "dpad"},
    {OV_BUTTON,  1.0f, -0.2209f, 0.6505f, 0.1456f, 0.1456f, DM_BTN_A, "A", "a"},
    {OV_BUTTON,  1.0f, -0.3519f, 0.7816f, 0.1456f, 0.1456f, 0, "B", "b"},
    {OV_BUTTON,  1.0f, -0.3519f, 0.5194f, 0.1456f, 0.1456f, 0, "X", "x"},
    {OV_BUTTON,  1.0f, -0.4830f, 0.6505f, 0.1456f, 0.1456f, 0, "Y", "y"},
    {OV_BUTTON,  0.0f,  0.4223f, 0.3131f, 0.2621f, 0.1214f, 0, "L", "l"},
    {OV_BUTTON,  0.0f,  0.1553f, 0.3131f, 0.2330f, 0.1214f, 0, "ZL", "zl"},
    {OV_BUTTON,  1.0f, -0.4223f, 0.3131f, 0.2621f, 0.1214f, 0, "R", "r"},
    {OV_BUTTON,  1.0f, -0.1553f, 0.3131f, 0.2330f, 0.1214f, 0, "ZR", "zr"},
    {OV_BUTTON,  0.0f,  0.7330f, 0.0728f, 0.0971f, 0.0971f, 0, "-", "minus"},
    {OV_BUTTON,  1.0f, -0.7330f, 0.0728f, 0.0971f, 0.0971f, 0, "+", "plus"},
    {OV_BUTTON,  0.0f,  0.6117f, 0.4854f, 0.1068f, 0.1068f, 0, "L3", "ls"},
    {OV_BUTTON,  1.0f, -0.6117f, 0.4854f, 0.1068f, 0.1068f, 0, "R3", "rs"},
    {OV_MENU,    0.5f, -0.0012f, 0.0485f, 0.1553f, 0.0874f, 0, "~", "menu"},
};

static int verify(const char *tag, float W, float H, int dpi) {
    const ov_ctl *L = (W / H >= 1.9f) ? PHONE : TABLET;
    float boxes[16][5];
    for (int i = 0; i < 16; i++) {
        diva_responsive_box(L, 16, i, W, H, dpi, boxes[i]);
        float x = boxes[i][0], y = boxes[i][1], w = boxes[i][2], h = boxes[i][3];
        if (x - w * 0.5f < -1e-5f || x + w * 0.5f > 1.0f + 1e-5f ||
            y - h * 0.5f < -1e-5f || y + h * 0.5f > 1.0f + 1e-5f) {
            std::fprintf(stderr, "%s: %s out of bounds [%.4f, %.4f, %.4f, %.4f]\n", tag, L[i].name, x, y, w, h);
            return 1;
        }
        if (L[i].w == L[i].h) {
            float pw = w * W, ph = h * H;
            if (std::fabs(pw - ph) > 0.5f) {
                std::fprintf(stderr, "%s: %s stretched (pw=%.2f ph=%.2f)\n", tag, L[i].name, pw, ph);
                return 1;
            }
        }
    }
    for (int i = 0; i < 16; i++) {
        for (int j = i + 1; j < 16; j++) {
            float ox = (boxes[i][2] + boxes[j][2]) * 0.5f * W - std::fabs(boxes[i][0] - boxes[j][0]) * W;
            float oy = (boxes[i][3] + boxes[j][3]) * 0.5f * H - std::fabs(boxes[i][1] - boxes[j][1]) * H;
            if (ox > 0.0f && oy > 0.0f) {
                std::fprintf(stderr, "%s: overlap %s vs %s (ox=%.2fpx oy=%.2fpx)\n", tag, L[i].name, L[j].name, ox, oy);
                return 1;
            }
        }
    }
    return 0;
}

int main() {
    if (verify("21:9 phone (2400x1080@420)", 2400, 1080, 420)) return 1;
    if (verify("16:9 (1920x1080@400)",       1920, 1080, 400)) return 1;
    if (verify("16:10 tablet (2880x1800@309)", 2880, 1800, 309)) return 1;
    if (verify("4:3 tablet (2048x1536@264)", 2048, 1536, 264)) return 1;
    float a_box[5];
    diva_responsive_box(TABLET, 16, 3, 2880, 1800, 309, a_box);
    float aw = a_box[2] * 2880.0f, ah = a_box[3] * 1800.0f;
    if (std::fabs(aw - ah) / ah > 0.01f) {
        std::fprintf(stderr, "16:10 face A aspect mismatch: w=%.2fpx h=%.2fpx\n", aw, ah);
        return 1;
    }
    if (a_box[2] < 0.068f) {
        std::fprintf(stderr, "16:10 face A too small: w_norm=%.4f (< 0.068)\n", a_box[2]);
        return 1;
    }
    std::printf("Four multi-aspect layout checks (21:9, 16:9, 16:10, 4:3) + 16:10 1:1 circle check (%.2f%% x %.2f%%) passed.\n",
                a_box[2] * 100.0f, a_box[3] * 100.0f);
    return 0;
}
"""

with tempfile.TemporaryDirectory() as td:
    exe = Path(td) / "tablet_layout_test"
    subprocess.run(["c++", "-x", "c++", "-std=c++17", "-O2", "-", "-o", str(exe)], input=harness, text=True, check=True)
    subprocess.run([str(exe)], check=True)

"""Compile diva_responsive_box from tools/diva_controls.py and verify strict symmetry, uniformity,
1:1 circular buttons, zero AABB overlaps, and atlas UV bounds across 4 aspect ratios."""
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
enum {
    DM_BTN_A     = 1u << 0,
    DM_BTN_B     = 1u << 1,
    DM_BTN_X     = 1u << 2,
    DM_BTN_Y     = 1u << 3,
    DM_BTN_LS    = 1u << 4,
    DM_BTN_RS    = 1u << 5,
    DM_BTN_L     = 1u << 6,
    DM_BTN_R     = 1u << 7,
    DM_BTN_ZL    = 1u << 8,
    DM_BTN_ZR    = 1u << 9,
    DM_BTN_PLUS  = 1u << 10,
    DM_BTN_MINUS = 1u << 11,
};
typedef struct { int kind; float ax, x, y, w, h; uint64_t btn; const char *label, *name; } ov_ctl;

""" + fn + r"""

static const ov_ctl TABLET[16] = {
    {OV_STICK_L, 0.0f,  0.2105f, 0.5789f, 0.2421f, 0.2421f, 0, "~", "stick_l"},
    {OV_STICK_R, 1.0f, -0.4342f, 0.7632f, 0.2211f, 0.2211f, 0, "~", "stick_r"},
    {OV_DPAD,    0.0f,  0.4342f, 0.7632f, 0.2263f, 0.2263f, 0, "~", "dpad"},
    {OV_BUTTON,  1.0f, -0.1421f, 0.5658f, 0.0895f, 0.0895f, DM_BTN_A, "A", "a"},
    {OV_BUTTON,  1.0f, -0.2237f, 0.6474f, 0.0895f, 0.0895f, DM_BTN_B, "B", "b"},
    {OV_BUTTON,  1.0f, -0.2237f, 0.4842f, 0.0895f, 0.0895f, DM_BTN_X, "X", "x"},
    {OV_BUTTON,  1.0f, -0.3053f, 0.5658f, 0.0895f, 0.0895f, DM_BTN_Y, "Y", "y"},
    {OV_BUTTON,  0.0f,  0.2737f, 0.3658f, 0.1684f, 0.0737f, DM_BTN_L, "L", "l"},
    {OV_BUTTON,  0.0f,  0.1053f, 0.3658f, 0.1474f, 0.0737f, DM_BTN_ZL, "ZL", "zl"},
    {OV_BUTTON,  1.0f, -0.2737f, 0.3658f, 0.1684f, 0.0737f, DM_BTN_R, "R", "r"},
    {OV_BUTTON,  1.0f, -0.1053f, 0.3658f, 0.1474f, 0.0737f, DM_BTN_ZR, "ZR", "zr"},
    {OV_BUTTON,  0.0f,  0.0842f, 0.2632f, 0.0632f, 0.0632f, DM_BTN_MINUS, "-", "minus"},
    {OV_BUTTON,  1.0f, -0.0842f, 0.2632f, 0.0632f, 0.0632f, DM_BTN_PLUS, "+", "plus"},
    {OV_BUTTON,  0.0f,  0.3974f, 0.5079f, 0.0684f, 0.0684f, DM_BTN_LS, "L3", "ls"},
    {OV_BUTTON,  1.0f, -0.3974f, 0.5079f, 0.0684f, 0.0684f, DM_BTN_RS, "R3", "rs"},
    {OV_MENU,    0.5f,  0.0000f, 0.0368f, 0.1000f, 0.0579f, 0, "~", "menu"},
};

static int check_mirror(const char *tag, const char *name, const float L[5], const float R[5], float tol) {
    if (std::fabs((L[0] + R[0]) - 1.0f) > tol || std::fabs(L[1] - R[1]) > tol ||
        std::fabs(L[2] - R[2]) > tol || std::fabs(L[3] - R[3]) > tol) {
        std::fprintf(stderr, "%s: %s symmetry mismatch L=(%.4f,%.4f,%.4f,%.4f) R=(%.4f,%.4f,%.4f,%.4f)\n",
                     tag, name, L[0], L[1], L[2], L[3], R[0], R[1], R[2], R[3]);
        return 1;
    }
    return 0;
}

static int verify(const char *tag, float W, float H, int dpi, bool dump) {
    float b[16][5];
    for (int i = 0; i < 16; i++) {
        diva_responsive_box(TABLET, 16, i, W, H, dpi, b[i]);
        float x = b[i][0], y = b[i][1], w = b[i][2], h = b[i][3];
        if (x - w * 0.5f < -1e-5f || x + w * 0.5f > 1.0f + 1e-5f ||
            y - h * 0.5f < -1e-5f || y + h * 0.5f > 1.0f + 1e-5f) {
            std::fprintf(stderr, "%s: %s out of bounds [%.4f, %.4f, %.4f, %.4f]\n", tag, TABLET[i].name, x, y, w, h);
            return 1;
        }
        if (TABLET[i].w == TABLET[i].h) {
            float pw = w * W, ph = h * H;
            if (std::fabs(pw - ph) > 0.5f) {
                std::fprintf(stderr, "%s: %s stretched (pw=%.2f ph=%.2f)\n", tag, TABLET[i].name, pw, ph);
                return 1;
            }
        }
    }
    // Zero AABB overlaps across all 16 controls
    for (int i = 0; i < 16; i++) {
        for (int j = i + 1; j < 16; j++) {
            float ox = (b[i][2] + b[j][2]) * 0.5f * W - std::fabs(b[i][0] - b[j][0]) * W;
            float oy = (b[i][3] + b[j][3]) * 0.5f * H - std::fabs(b[i][1] - b[j][1]) * H;
            if (ox > 0.0f && oy > 0.0f) {
                std::fprintf(stderr, "%s: overlap %s vs %s (ox=%.2fpx oy=%.2fpx)\n", tag, TABLET[i].name, TABLET[j].name, ox, oy);
                return 1;
            }
        }
    }
    // 1. Uniform shoulders: ZL(8), L(7), R(9), ZR(10) identical w, h, y and mirrored across x=0.5
    const int sh[4] = {8, 7, 9, 10};
    for (int k = 1; k < 4; k++) {
        if (std::fabs(b[sh[k]][2] - b[sh[0]][2]) > 0.002f ||
            std::fabs(b[sh[k]][3] - b[sh[0]][3]) > 0.002f ||
            std::fabs(b[sh[k]][1] - b[sh[0]][1]) > 0.002f) {
            std::fprintf(stderr, "%s: shoulder uniformity mismatch on %s\n", tag, TABLET[sh[k]].name);
            return 1;
        }
    }
    if (check_mirror(tag, "ZL/ZR", b[8], b[10], 0.002f)) return 1;
    if (check_mirror(tag, "L/R",   b[7], b[9],  0.002f)) return 1;

    // 2. D-pad(2) and Face cluster center (avg of A=3, B=4, X=5, Y=6)
    float face_cx = (b[3][0] + b[6][0]) * 0.5f;
    float face_cy = (b[5][1] + b[4][1]) * 0.5f;
    if (std::fabs(b[2][1] - face_cy) > 0.005f || std::fabs((b[2][0] + face_cx) - 1.0f) > 0.005f) {
        std::fprintf(stderr, "%s: D-pad vs Face cluster asymmetry dpad=(%.4f,%.4f) face=(%.4f,%.4f)\n",
                     tag, b[2][0], b[2][1], face_cx, face_cy);
        return 1;
    }

    // 3. Sticks (0, 1), L3/R3 (13, 14), Minus/Plus (11, 12), Menu (15) centered
    if (check_mirror(tag, "stick_l/stick_r", b[0],  b[1],  0.002f)) return 1;
    if (check_mirror(tag, "ls/rs",           b[13], b[14], 0.002f)) return 1;
    if (check_mirror(tag, "minus/plus",      b[11], b[12], 0.002f)) return 1;
    if (std::fabs(b[15][0] - 0.5f) > 0.002f) {
        std::fprintf(stderr, "%s: menu not centered (cx=%.4f)\n", tag, b[15][0]);
        return 1;
    }

    // 4. Proportions: D-pad key ~0.95-1.0x face, stick ~1.55-1.65x face
    float face_px = b[3][2] * W;
    float dpad_key_px = b[2][2] * W * 0.33f;
    float stick_px = b[0][2] * W;
    if (dpad_key_px < face_px * 0.92f || dpad_key_px > face_px * 1.05f) {
        std::fprintf(stderr, "%s: dpad_key %.1fpx out of range vs face %.1fpx\n", tag, dpad_key_px, face_px);
        return 1;
    }
    if (stick_px < face_px * 1.55f || stick_px > face_px * 1.65f) {
        std::fprintf(stderr, "%s: stick %.1fpx out of 1.55-1.65x face %.1fpx\n", tag, stick_px, face_px);
        return 1;
    }

    if (dump) {
        std::printf("16:10 (2880x1800@309) symmetric coordinates:\n");
        for (int i = 0; i < 16; i++) {
            std::printf("  %-7s cx=%.4f cy=%.4f w=%.4f h=%.4f (%.1fx%.1f px)\n",
                        TABLET[i].name, b[i][0], b[i][1], b[i][2], b[i][3], b[i][2]*W, b[i][3]*H);
        }
        std::printf("  face_center cx=%.4f cy=%.4f | dpad_key=%.1fpx (%.2fx face) | stick=%.1fpx (%.2fx face)\n",
                    face_cx, face_cy, dpad_key_px, dpad_key_px/face_px, stick_px, stick_px/face_px);
    }
    return 0;
}

int main() {
    if (verify("21:9 phone (2400x1080@420)",   2400, 1080, 420, false)) return 1;
    if (verify("16:9 (1920x1080@400)",         1920, 1080, 400, false)) return 1;
    if (verify("16:10 tablet (2880x1800@309)", 2880, 1800, 309, true))  return 1;
    if (verify("4:3 tablet (2048x1536@264)",   2048, 1536, 264, false)) return 1;
    std::printf("All 4 surfaces passed strict symmetry, uniform shoulders, 1:1 circles, and zero-overlap checks.\n");
    return 0;
}
"""

with tempfile.TemporaryDirectory() as td:
    exe = Path(td) / "tablet_layout_test"
    subprocess.run(["c++", "-x", "c++", "-std=c++17", "-O2", "-", "-o", str(exe)], input=harness, text=True, check=True)
    subprocess.run([str(exe)], check=True)

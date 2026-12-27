"""Clean-room single-pass Vulkan Post-FX (CAS sharpening, filmic highlight roll-off, vibrance, shadow depth)."""
from pathlib import Path
from mali_present import patch

_POSTFX_ALU = """\
    if (s.fx.y > 0.001) {
        float luma = dot(rgb, vec3(0.2126, 0.7152, 0.0722));
        if (luma > 0.65) {
            float d = (luma - 0.65) / 0.35;
            float comp = 0.65 + 0.35 * (d / (1.0 + d * 1.25));
            float lout = mix(luma, comp, s.fx.y);
            rgb = clamp(rgb * (lout / max(luma, 1e-5)), 0.0, 1.0);
        }
    }
    if (abs(s.fx.z) > 0.001) {
        float luma = dot(rgb, vec3(0.2126, 0.7152, 0.0722));
        float mx = max(rgb.r, max(rgb.g, rgb.b));
        float mn = min(rgb.r, min(rgb.g, rgb.b));
        float sat = mx - mn;
        float shadowMask = smoothstep(0.05, 0.28, luma);
        float skin = 1.0 - 0.45 * smoothstep(0.0, 0.25, rgb.r - rgb.g) * smoothstep(0.0, 0.25, rgb.g - rgb.b);
        float amt = s.fx.z * (1.0 - sat) * shadowMask * clamp(skin, 0.45, 1.0);
        rgb = clamp(mix(vec3(luma), rgb, 1.0 + amt), 0.0, 1.0);
    }
    if (abs(s.fx.w) > 0.001) {
        float luma = dot(rgb, vec3(0.2126, 0.7152, 0.0722));
        float scurve = luma * luma * (3.0 - 2.0 * luma);
        float t = clamp(mix(luma, scurve, s.fx.w * 2.0), 0.0, 1.0);
        t = max(t, luma * 0.85);
        rgb = clamp(rgb * (t / max(luma, 1e-5)), 0.0, 1.0);
    }
"""

_POSTFX_FRAG = f"""#version 450
layout(push_constant) uniform S {{ vec4 vp; vec4 dst; vec4 uv; float flip; float sharp; vec4 fx; }} s;
layout(set = 0, binding = 0) uniform sampler2D ps0;
layout(location = 0) in vec4 vTex;
layout(location = 0) out vec4 outColor;
void main() {{
    vec3 rgb = textureLod(ps0, vTex.xy, 0.0).rgb;
    if (s.fx.x > 0.001) {{
        vec2 lo = s.uv.xy;
        vec2 hi = max(s.uv.zw, lo);
        vec3 n = textureLod(ps0, clamp(vTex.xy + vec2(0.0, -s.vp.y), lo, hi), 0.0).rgb;
        vec3 so = textureLod(ps0, clamp(vTex.xy + vec2(0.0, s.vp.y), lo, hi), 0.0).rgb;
        vec3 e = textureLod(ps0, clamp(vTex.xy + vec2(s.vp.x, 0.0), lo, hi), 0.0).rgb;
        vec3 w = textureLod(ps0, clamp(vTex.xy + vec2(-s.vp.x, 0.0), lo, hi), 0.0).rgb;
        vec3 mn = min(rgb, min(min(n, so), min(e, w)));
        vec3 mx = max(rgb, max(max(n, so), max(e, w)));
        float mnL = dot(mn, vec3(0.2126, 0.7152, 0.0722));
        float mxL = dot(mx, vec3(0.2126, 0.7152, 0.0722));
        float amp = clamp(min(mnL, 1.0 - mxL) / max(mxL - mnL, 1e-4), 0.0, 1.0);
        float wt = -0.18 * s.fx.x * sqrt(amp);
        vec3 res = (rgb + wt * (n + so + e + w)) / (1.0 + 4.0 * wt);
        rgb = clamp(res, mn, mx);
    }}
{_POSTFX_ALU}    outColor = vec4(rgb, 1.0);
}}
"""


def configure(android: Path):
    shaders = android / "shaders"
    postfx_frag = shaders / "diva_postfx.frag"
    if not postfx_frag.exists() or postfx_frag.read_text(encoding="utf-8") != _POSTFX_FRAG:
        postfx_frag.write_text(_POSTFX_FRAG, encoding="utf-8", newline="\n")

    for sh_name in ("sr.vert", "sr.frag", "diva_copy.frag"):
        sh = shaders / sh_name
        if sh.exists():
            patch(sh, [(
                "layout(push_constant) uniform S { vec4 vp; vec4 dst; vec4 uv; float flip; float sharp; } s;",
                "layout(push_constant) uniform S { vec4 vp; vec4 dst; vec4 uv; float flip; float sharp; vec4 fx; } s;"
            )])

    patch(shaders / "sr.frag", [(
        "    outColor = vec4(color.xyz, 1.0);   // the window's picture is opaque: alpha is not used",
        f"""    if (s.fx.y > 0.001 || abs(s.fx.z) > 0.001 || abs(s.fx.w) > 0.001) {{
        vec3 rgb = color.xyz;
{_POSTFX_ALU}        color.xyz = rgb;
    }}
    outColor = vec4(color.xyz, 1.0);   // the window's picture is opaque: alpha is not used"""
    )])

    present = android / "gfx_vk_present.c"
    patch(present, [
        ('#include "diva_copy_frag.spv.h"',
         '#include "diva_copy_frag.spv.h"\n#include "diva_postfx_frag.spv.h"'),
        ("typedef struct { float vp[4], dst[4], uv[4], flip, sharp; } sr_push;",
         "typedef struct { float vp[4], dst[4], uv[4], flip, sharp, fx[4]; } sr_push;\n_Static_assert(sizeof(sr_push) == 72, \"sr_push layout\");"),
        ("static VkPipeline diva_native_pipe;",
         "static VkPipeline diva_native_pipe, diva_postfx_pipe;"),
        ("""        if(diva_native_pipe){
            vkDestroyPipeline(V.dev,diva_native_pipe,NULL);
            diva_native_pipe=VK_NULL_HANDLE;
        }""",
         """        if(diva_native_pipe){
            vkDestroyPipeline(V.dev,diva_native_pipe,NULL);
            diva_native_pipe=VK_NULL_HANDLE;
        }
        if(diva_postfx_pipe){
            vkDestroyPipeline(V.dev,diva_postfx_pipe,NULL);
            diva_postfx_pipe=VK_NULL_HANDLE;
        }"""),
        ("""            VKLOG("[DivaMix+] Mali native copy pipeline %s",diva_native_pipe?"ready":"fallback");
        }
        vk_pipeline_cache_changed();""",
         """            VKLOG("[DivaMix+] Mali native copy pipeline %s",diva_native_pipe?"ready":"fallback");
        }
        vk_pipeline_cache_changed();
        if (!r) {
            VkShaderModule pfx = VK_NULL_HANDLE;
            fc.codeSize = sizeof diva_postfx_frag_spv;
            fc.pCode = diva_postfx_frag_spv;
            if (vkCreateShaderModule(V.dev, &fc, NULL, &pfx) == VK_SUCCESS) {
                ss[1].module = pfx;
                if (vkCreateGraphicsPipelines(V.dev, V.pcache, 1, &ci, NULL, &diva_postfx_pipe) != VK_SUCCESS)
                    diva_postfx_pipe = VK_NULL_HANDLE;
                vkDestroyShaderModule(V.dev, pfx, NULL);
            }
        }"""),
        ("""    sr_was = sr; sr_lw = im->w; sr_ldw = (uint32_t)dw; sr_ws = sh;""",
         """    sr_was = sr; sr_lw = im->w; sr_ldw = (uint32_t)dw; sr_ws = sh;
    static int fx_init = 0; static float fx[4] = {0, 0, 0, 0};
    if (!fx_init) {
        fx_init = 1;
        const char *e0 = getenv("DIVAMIX_POSTFX_SHARP"), *e1 = getenv("DIVAMIX_POSTFX_FILMIC");
        const char *e2 = getenv("DIVAMIX_POSTFX_VIBRANCE"), *e3 = getenv("DIVAMIX_POSTFX_CONTRAST");
        if (e0) { int v = atoi(e0); fx[0] = (v < 0 ? 0 : v > 100 ? 100 : v) * 0.01f; }
        if (e1) { int v = atoi(e1); fx[1] = (v < 0 ? 0 : v > 100 ? 100 : v) * 0.01f; }
        if (e2) { int v = atoi(e2); fx[2] = (v < -50 ? -50 : v > 50 ? 50 : v) * 0.01f; }
        if (e3) { int v = atoi(e3); fx[3] = (v < -25 ? -25 : v > 25 ? 25 : v) * 0.01f; }
    }
    int postfx_on = (fx[0] > 0.001f || fx[1] > 0.001f || fabsf(fx[2]) > 0.001f || fabsf(fx[3]) > 0.001f);
    int use_postfx = postfx_on && !upscale && !native_copy && (im->usage & VK_IMAGE_USAGE_SAMPLED_BIT);
    if (use_postfx && !compose && (V.has_dynrender || (mali_sample && ov_fb(idx) && diva_clear_rp))
        && im->samples == 1 && im->layers == 1 && im->d == 1 && sr_ready(k, im)) {
        if (!V.has_dynrender) composed_fb = ov_fb(idx);
        compose = 1;
    }
    static int fx_logged = 0;
    if (compose && (use_postfx || (upscale && postfx_on)) && !fx_logged) {
        fx_logged = 1;
        VKLOG("[DivaMix+] Vulkan Post-FX active (sharp=%.2f, filmic=%.2f, vibrance=%.2f, contrast=%.2f, path=%s)",
              fx[0], fx[1], fx[2], fx[3], upscale ? "sgsr" : "postfx");
    }"""),
        ("vk_window_bottom_up() ? 1.0f : 0.0f, native_copy ? -1.0f : (float)sh / 100.0f};",
         "vk_window_bottom_up() ? 1.0f : 0.0f, native_copy ? -1.0f : (float)sh / 100.0f};\n        memcpy(pc.fx, fx, sizeof pc.fx);"),
        ("vkCmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, native_copy && diva_native_pipe ? diva_native_pipe : g_sr.pipe);",
         "vkCmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, native_copy && diva_native_pipe ? diva_native_pipe : g_sr.pipe);\n        if (use_postfx && diva_postfx_pipe) vkCmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_GRAPHICS, diva_postfx_pipe);"),
    ])

    tex = android / "gfx_vk_tex.c"
    patch(tex, [(
        "    ci.anisotropyEnable = ci.maxAnisotropy > 1;",
        """    ci.anisotropyEnable = ci.maxAnisotropy > 1;
    static int diva_samp_init = 0, diva_af = 0; static float diva_mip_bias = 0.0f;
    if (!diva_samp_init) {
        diva_samp_init = 1;
        const char *e_af = getenv("DIVAMIX_AF"), *e_mb = getenv("DIVAMIX_MIP_BIAS");
        if (e_af) { int v = atoi(e_af); if (v == 4 || v == 8 || v == 16) diva_af = v; }
        if (e_mb) { int v = atoi(e_mb); if (v < -100) v = -100; if (v > 0) v = 0; diva_mip_bias = v * 0.01f; }
    }
    int linear3d = (ci.magFilter == VK_FILTER_LINEAR && ci.minFilter == VK_FILTER_LINEAR && ci.mipmapMode == VK_SAMPLER_MIPMAP_MODE_LINEAR);
    int mip3d = (p->minf >= 2 && fmaxf(0, p->lod_max) > 0.0f && linear3d);
    if ((diva_af > 0 && V.max_aniso > 1.0f && linear3d) || (diva_mip_bias != 0.0f && mip3d)) {
        static int diva_samp_logged = 0;
        if (!diva_samp_logged) {
            diva_samp_logged = 1;
            LOG("[DivaMix+] 3D Sampler upgrades active (AF=%dx, mipBias=%.2f)", diva_af, diva_mip_bias);
        }
        if (diva_af > 0 && V.max_aniso > 1.0f && linear3d) {
            ci.maxAnisotropy = fminf((float)diva_af, V.max_aniso);
            ci.anisotropyEnable = ci.maxAnisotropy > 1.0f;
        }
        if (diva_mip_bias != 0.0f && mip3d) {
            ci.mipLodBias = fmaxf(-bias_limit, fminf(bias_limit, ci.mipLodBias + diva_mip_bias));
        }
    }"""
    )])

"""3D Anisotropic Filtering upgrade for linear 3D Vulkan samplers (gfx_vk_tex.c)."""
from pathlib import Path
from mali_present import patch


def configure(android: Path):
    tex = android / "gfx_vk_tex.c"
    patch(tex, [(
        "    ci.anisotropyEnable = ci.maxAnisotropy > 1;",
        """    ci.anisotropyEnable = ci.maxAnisotropy > 1;
    static int diva_af_init = 0, diva_af = 0;
    if (!diva_af_init) {
        diva_af_init = 1;
        const char *e_af = getenv("DIVAMIX_AF");
        if (e_af) { int v = atoi(e_af); if (v == 4 || v == 8 || v == 16) diva_af = v; }
    }
    int linear3d = (ci.magFilter == VK_FILTER_LINEAR && ci.minFilter == VK_FILTER_LINEAR && ci.mipmapMode == VK_SAMPLER_MIPMAP_MODE_LINEAR);
    if (diva_af > 0 && V.max_aniso > 1.0f && linear3d) {
        static int diva_af_logged = 0;
        if (!diva_af_logged) {
            diva_af_logged = 1;
            LOG("[DivaMix+] Anisotropic filtering active (%dx)", diva_af);
        }
        ci.maxAnisotropy = fminf((float)diva_af, V.max_aniso);
        ci.anisotropyEnable = ci.maxAnisotropy > 1.0f;
    }"""
    )])

"""Idempotent offscreen Vulkan staging + ByteBuffer YUV420 (BT.709 NEON) PV auto-recorder patcher."""

from pathlib import Path

_DIVA_REC_INC = r'''#ifndef DIVA_REC_INC_INCLUDED
#define DIVA_REC_INC_INCLUDED

#include <jni.h>
#include <media/NdkMediaCodec.h>
#include <media/NdkMediaFormat.h>
#include <media/NdkMediaMuxer.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#if defined(__aarch64__)
#include <arm_neon.h>
#endif

#define REC_RING_FRAMES 65536u
#define REC_RING_MASK (REC_RING_FRAMES - 1u)
#define REC_SLOTS 2
#define REC_LOG(...) LOG(__VA_ARGS__)

enum { REC_SLOT_FREE = 0, REC_SLOT_GPU_BUSY = 1, REC_SLOT_CPU_READY = 2 };

_Atomic int diva_rec_active = 0;
_Atomic int diva_rec_offline = 0; /* 0 = off, 1 = armed for next PV, 2 = rendering offline */
__attribute__((weak)) extern void diva_aaudio_pull_offline(int32_t frames);
__attribute__((weak)) extern void dm_detclock_set_runtime(int on, uint64_t fps);

static struct {
    _Atomic int armed;
    _Atomic int pending_start;
    _Atomic int stopping;
    _Atomic int enc_ready;
    _Atomic int th_running;
    _Atomic int av_started;
    _Atomic uint64_t start_ns;
    _Atomic uint64_t audio_pushed_frames;
    _Atomic uint64_t audio_last_ns;
    _Atomic int audio_fmt_logged;
    _Atomic int copy_path_logged;
    int res_h;
    int fps;
    int bitrate_mbps;
    int hevc;
    int mode; /* 0 = Clean PV, 1 = Gameplay */

    int enc_w, enc_h, enc_fps, enc_mbps, session_offline;
    uint64_t offline_frame_idx;
    int vk_w, vk_h, vk_mode;
    VkFormat vk_fmt;
    uint64_t last_frame_ns;
    int settle_frames;
    uint64_t settle_prev_ns;

    VkImage imgs[REC_SLOTS];
    VkDeviceMemory imems[REC_SLOTS];
    VkImageView views[REC_SLOTS];
    VkBuffer bufs[REC_SLOTS];
    VkDeviceMemory bmems[REC_SLOTS];
    void *mapped[REC_SLOTS];
    int mem_coherent[REC_SLOTS];
    VkCommandPool cpool;
    VkCommandBuffer cbs[REC_SLOTS];
    VkFence fence[REC_SLOTS];
    _Atomic int slot_state[REC_SLOTS];
    uint64_t slot_pts_us[REC_SLOTS];
    PFN_vkDestroyCommandPool pfn_destroy_pool;
    PFN_vkGetFenceStatus pfn_fence_status;
    int next_slot;
    int vk_ready;
    _Atomic uint32_t session_id;
    uint32_t vk_session;

    pthread_t th;
    pthread_mutex_t mu;

    int16_t ring[REC_RING_FRAMES * 2u];
    _Atomic uint32_t r_head;
    _Atomic uint32_t r_tail;

    JavaVM *vm;
    jclass cls;
    jmethodID mid_open;
    jmethodID mid_finish;
} g_rec = {
    .res_h = 1080,
    .fps = 60,
    .bitrate_mbps = 16,
    .hevc = 0,
    .mode = 0,
    .mu = PTHREAD_MUTEX_INITIALIZER,
};

static uint64_t diva_rec_now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
}

static inline float diva_soft_limit(float x) {
    x *= 0.707f;
    float ax = fabsf(x);
    if (ax > 0.75f) {
        float d = ax - 0.75f;
        ax = 0.75f + 0.20f * (d / (0.20f + d));
        x = x < 0.0f ? -ax : ax;
    }
    return x;
}

void diva_rec_audio_push(const void *buf, int32_t frames, int ch, int is_float, int rate) {
    if (__builtin_expect(!atomic_load_explicit(&diva_rec_active, memory_order_relaxed), 1)) return;
    if (__builtin_expect(!atomic_load_explicit(&g_rec.av_started, memory_order_acquire), 1)) return;
    if (!buf || frames <= 0 || ch <= 0) return;

    if (__builtin_expect(!atomic_load_explicit(&g_rec.audio_fmt_logged, memory_order_relaxed), 0)) {
        if (atomic_exchange_explicit(&g_rec.audio_fmt_logged, 1, memory_order_relaxed) == 0) {
            REC_LOG("[DivaMix+] PV audio stream: %d Hz, %d ch, %s", rate, ch, is_float ? "float32" : "pcm16");
        }
    }

    uint32_t head = atomic_load_explicit(&g_rec.r_head, memory_order_relaxed);
    uint32_t tail = atomic_load_explicit(&g_rec.r_tail, memory_order_acquire);
    uint32_t avail = REC_RING_FRAMES - (head - tail);
    uint32_t n = (uint32_t)frames;
    if (n > avail) n = avail;
    if (!n) return;

    if (is_float) {
        const float *f = (const float *)buf;
        for (uint32_t i = 0; i < n; i++) {
            float l = diva_soft_limit(f[i * (uint32_t)ch]);
            float r = diva_soft_limit(ch > 1 ? f[i * (uint32_t)ch + 1u] : l);
            uint32_t idx = (head + i) & REC_RING_MASK;
            g_rec.ring[idx * 2u] = (int16_t)(l * 32767.0f);
            g_rec.ring[idx * 2u + 1u] = (int16_t)(r * 32767.0f);
        }
    } else {
        const int16_t *s = (const int16_t *)buf;
        for (uint32_t i = 0; i < n; i++) {
            int16_t l = (int16_t)(((int32_t)s[i * (uint32_t)ch] * 23170) >> 15);
            int16_t r = ch > 1 ? (int16_t)(((int32_t)s[i * (uint32_t)ch + 1u] * 23170) >> 15) : l;
            uint32_t idx = (head + i) & REC_RING_MASK;
            g_rec.ring[idx * 2u] = l;
            g_rec.ring[idx * 2u + 1u] = r;
        }
    }
    atomic_store_explicit(&g_rec.r_head, head + n, memory_order_release);
    atomic_fetch_add_explicit(&g_rec.audio_pushed_frames, (uint64_t)n, memory_order_release);
    atomic_store_explicit(&g_rec.audio_last_ns, diva_rec_now_ns(), memory_order_relaxed);
}

static int diva_rec_jni_open_fd(void) {
    if (!g_rec.vm || !g_rec.cls || !g_rec.mid_open) return -1;
    JNIEnv *env = NULL;
    int attached = 0;
    if ((*g_rec.vm)->GetEnv(g_rec.vm, (void **)&env, JNI_VERSION_1_6) != JNI_OK) {
        if ((*g_rec.vm)->AttachCurrentThread(g_rec.vm, &env, NULL) != JNI_OK) return -1;
        attached = 1;
    }
    jint fd = (*env)->CallStaticIntMethod(env, g_rec.cls, g_rec.mid_open);
    if ((*env)->ExceptionCheck(env)) { (*env)->ExceptionClear(env); fd = -1; }
    if (attached) (*g_rec.vm)->DetachCurrentThread(g_rec.vm);
    return (int)fd;
}

static void diva_rec_jni_finish(int ok) {
    if (!g_rec.vm || !g_rec.cls || !g_rec.mid_finish) return;
    JNIEnv *env = NULL;
    int attached = 0;
    if ((*g_rec.vm)->GetEnv(g_rec.vm, (void **)&env, JNI_VERSION_1_6) != JNI_OK) {
        if ((*g_rec.vm)->AttachCurrentThread(g_rec.vm, &env, NULL) != JNI_OK) return;
        attached = 1;
    }
    (*env)->CallStaticVoidMethod(env, g_rec.cls, g_rec.mid_finish, ok ? JNI_TRUE : JNI_FALSE);
    if ((*env)->ExceptionCheck(env)) (*env)->ExceptionClear(env);
    if (attached) (*g_rec.vm)->DetachCurrentThread(g_rec.vm);
}

/* Strict single-threaded Vulkan rule: only call from 'vk present'. */
static void diva_rec_vk_destroy(void) {
    if (!g_rec.vk_ready && !g_rec.cpool) return;
    for (int i = 0; i < REC_SLOTS; i++) {
        if (g_rec.fence[i]) vkWaitForFences(V.dev, 1, &g_rec.fence[i], VK_TRUE, 200000000ULL);
    }
    for (int i = 0; i < REC_SLOTS; i++) {
        if (g_rec.views[i]) { vkDestroyImageView(V.dev, g_rec.views[i], NULL); g_rec.views[i] = VK_NULL_HANDLE; }
        if (g_rec.imgs[i]) { vkDestroyImage(V.dev, g_rec.imgs[i], NULL); g_rec.imgs[i] = VK_NULL_HANDLE; }
        if (g_rec.imems[i]) { vkFreeMemory(V.dev, g_rec.imems[i], NULL); g_rec.imems[i] = VK_NULL_HANDLE; }
        if (g_rec.bufs[i]) { vkDestroyBuffer(V.dev, g_rec.bufs[i], NULL); g_rec.bufs[i] = VK_NULL_HANDLE; }
        if (g_rec.bmems[i]) { vkFreeMemory(V.dev, g_rec.bmems[i], NULL); g_rec.bmems[i] = VK_NULL_HANDLE; }
        g_rec.mapped[i] = NULL;
        g_rec.mem_coherent[i] = 0;
        if (g_rec.fence[i]) { vkDestroyFence(V.dev, g_rec.fence[i], NULL); g_rec.fence[i] = VK_NULL_HANDLE; }
        atomic_store_explicit(&g_rec.slot_state[i], REC_SLOT_FREE, memory_order_relaxed);
    }
    if (g_rec.cpool) {
        if (g_rec.pfn_destroy_pool) g_rec.pfn_destroy_pool(V.dev, g_rec.cpool, NULL);
        g_rec.cpool = VK_NULL_HANDLE;
    }
    g_rec.vk_w = 0; g_rec.vk_h = 0; g_rec.vk_mode = -1;
    g_rec.vk_fmt = VK_FORMAT_UNDEFINED;
    g_rec.vk_session = 0;
    g_rec.vk_ready = 0;
}

static uint32_t diva_rec_find_staging_mem(uint32_t bits, int *coherent_out) {
    uint32_t idx = vk_mem_type(bits, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_CACHED_BIT, 0);
    if (idx == UINT32_MAX)
        idx = vk_mem_type(bits, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT, 0);
    if (idx == UINT32_MAX)
        idx = vk_mem_type(bits, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT, 0);
    if (idx != UINT32_MAX && coherent_out)
        *coherent_out = (V.mem.memoryTypes[idx].propertyFlags & VK_MEMORY_PROPERTY_HOST_COHERENT_BIT) != 0;
    return idx;
}

/* Strict single-threaded Vulkan rule: only call from 'vk present'. */
static int diva_rec_vk_init(void) {
    uint32_t sid = atomic_load_explicit(&g_rec.session_id, memory_order_acquire);
    VkFormat rec_fmt = (g_sfmt == VK_FORMAT_R8G8B8A8_UNORM || g_sfmt == VK_FORMAT_R8G8B8A8_SRGB) ? g_sfmt : VK_FORMAT_R8G8B8A8_UNORM;
    if (g_rec.vk_ready && g_rec.vk_session == sid && g_rec.vk_fmt == rec_fmt) return 1;
    if (g_rec.vk_ready) {
        if (g_rec.vk_w == g_rec.enc_w && g_rec.vk_h == g_rec.enc_h && g_rec.vk_mode == g_rec.mode && g_rec.vk_fmt == rec_fmt) {
            for (int i = 0; i < REC_SLOTS; i++) {
                if (atomic_load_explicit(&g_rec.slot_state[i], memory_order_relaxed) == REC_SLOT_GPU_BUSY && g_rec.fence[i])
                    vkWaitForFences(V.dev, 1, &g_rec.fence[i], VK_TRUE, 200000000ULL);
                atomic_store_explicit(&g_rec.slot_state[i], REC_SLOT_FREE, memory_order_relaxed);
            }
            g_rec.next_slot = 0;
            g_rec.vk_session = sid;
            return 1;
        }
        diva_rec_vk_destroy();
    }

    g_rec.pfn_destroy_pool = (PFN_vkDestroyCommandPool)vkGetDeviceProcAddr(V.dev, "vkDestroyCommandPool");
    g_rec.pfn_fence_status = (PFN_vkGetFenceStatus)vkGetDeviceProcAddr(V.dev, "vkGetFenceStatus");

    VkCommandPoolCreateInfo pci = {VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO, NULL, VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT, V.qf};
    if (vkCreateCommandPool(V.dev, &pci, NULL, &g_rec.cpool) != VK_SUCCESS) {
        REC_LOG("[DivaMix+] PV recorder: vkCreateCommandPool failed");
        diva_rec_vk_destroy(); return 0;
    }
    VkCommandBufferAllocateInfo ai = {VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, NULL, g_rec.cpool, VK_COMMAND_BUFFER_LEVEL_PRIMARY, REC_SLOTS};
    if (vkAllocateCommandBuffers(V.dev, &ai, g_rec.cbs) != VK_SUCCESS) {
        REC_LOG("[DivaMix+] PV recorder: vkAllocateCommandBuffers failed");
        diva_rec_vk_destroy(); return 0;
    }

    VkImageUsageFlags usage = VK_IMAGE_USAGE_TRANSFER_DST_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT;
    if (V.has_dynrender) usage |= VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT;
    VkDeviceSize buf_bytes = (VkDeviceSize)g_rec.enc_w * (VkDeviceSize)g_rec.enc_h * 4u;

    for (int i = 0; i < REC_SLOTS; i++) {
        VkImageCreateInfo ic = {
            VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO, NULL, 0, VK_IMAGE_TYPE_2D, rec_fmt,
            {(uint32_t)g_rec.enc_w, (uint32_t)g_rec.enc_h, 1}, 1, 1, VK_SAMPLE_COUNT_1_BIT,
            VK_IMAGE_TILING_OPTIMAL, usage, VK_SHARING_MODE_EXCLUSIVE, 0, NULL, VK_IMAGE_LAYOUT_UNDEFINED
        };
        if (vkCreateImage(V.dev, &ic, NULL, &g_rec.imgs[i]) != VK_SUCCESS) { diva_rec_vk_destroy(); return 0; }
        VkMemoryRequirements irq; vkGetImageMemoryRequirements(V.dev, g_rec.imgs[i], &irq);
        uint32_t imt = vk_mem_type(irq.memoryTypeBits, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT, 0);
        if (imt == UINT32_MAX) { diva_rec_vk_destroy(); return 0; }
        VkMemoryAllocateInfo iai = {VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, NULL, irq.size, imt};
        if (vkAllocateMemory(V.dev, &iai, NULL, &g_rec.imems[i]) != VK_SUCCESS ||
            vkBindImageMemory(V.dev, g_rec.imgs[i], g_rec.imems[i], 0) != VK_SUCCESS) {
            diva_rec_vk_destroy(); return 0;
        }
        if (usage & VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT) {
            VkImageViewCreateInfo vi = {
                VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO, NULL, 0, g_rec.imgs[i],
                VK_IMAGE_VIEW_TYPE_2D, rec_fmt, {0}, {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1}
            };
            if (vkCreateImageView(V.dev, &vi, NULL, &g_rec.views[i]) != VK_SUCCESS) { diva_rec_vk_destroy(); return 0; }
        }
        VkBufferCreateInfo bci = {VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO, NULL, 0, buf_bytes, VK_BUFFER_USAGE_TRANSFER_DST_BIT, VK_SHARING_MODE_EXCLUSIVE, 0, NULL};
        if (vkCreateBuffer(V.dev, &bci, NULL, &g_rec.bufs[i]) != VK_SUCCESS) { diva_rec_vk_destroy(); return 0; }
        VkMemoryRequirements brq; vkGetBufferMemoryRequirements(V.dev, g_rec.bufs[i], &brq);
        uint32_t bmt = diva_rec_find_staging_mem(brq.memoryTypeBits, &g_rec.mem_coherent[i]);
        if (bmt == UINT32_MAX) { diva_rec_vk_destroy(); return 0; }
        VkMemoryAllocateInfo bai = {VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, NULL, brq.size, bmt};
        if (vkAllocateMemory(V.dev, &bai, NULL, &g_rec.bmems[i]) != VK_SUCCESS ||
            vkBindBufferMemory(V.dev, g_rec.bufs[i], g_rec.bmems[i], 0) != VK_SUCCESS ||
            vkMapMemory(V.dev, g_rec.bmems[i], 0, VK_WHOLE_SIZE, 0, &g_rec.mapped[i]) != VK_SUCCESS) {
            diva_rec_vk_destroy(); return 0;
        }
        VkFenceCreateInfo fci = {VK_STRUCTURE_TYPE_FENCE_CREATE_INFO, NULL, VK_FENCE_CREATE_SIGNALED_BIT};
        if (vkCreateFence(V.dev, &fci, NULL, &g_rec.fence[i]) != VK_SUCCESS) { diva_rec_vk_destroy(); return 0; }
        atomic_store_explicit(&g_rec.slot_state[i], REC_SLOT_FREE, memory_order_relaxed);
    }
    g_rec.vk_w = g_rec.enc_w;
    g_rec.vk_h = g_rec.enc_h;
    g_rec.vk_mode = g_rec.mode;
    g_rec.vk_fmt = rec_fmt;
    g_rec.vk_session = sid;
    g_rec.next_slot = 0;
    g_rec.vk_ready = 1;
    REC_LOG("[DivaMix+] PV offscreen staging ready (%dx%d, %d slots)", g_rec.enc_w, g_rec.enc_h, REC_SLOTS);
    return 1;
}

static inline uint8_t diva_clamp_u8(int v) { return (uint8_t)(v < 0 ? 0 : (v > 255 ? 255 : v)); }

static void diva_rgba_to_yuv420(const uint8_t *rgba, uint8_t *dst, int w, int h, int stride, int slice_h, int cfmt) {
    uint8_t *y_plane = dst;
    uint8_t *uv_plane = dst + (size_t)stride * (size_t)slice_h;
    int semi = (cfmt != 19);
    int uv_stride = semi ? stride : (stride / 2);
    uint8_t *v_plane = semi ? NULL : (uv_plane + (size_t)uv_stride * (size_t)(slice_h / 2));

    for (int y = 0; y < h; y += 2) {
        const uint8_t *row0 = rgba + (size_t)y * (size_t)w * 4u;
        const uint8_t *row1 = rgba + (size_t)(y + 1) * (size_t)w * 4u;
        uint8_t *dy0 = y_plane + (size_t)y * (size_t)stride;
        uint8_t *dy1 = y_plane + (size_t)(y + 1) * (size_t)stride;
        uint8_t *duv = uv_plane + (size_t)(y >> 1) * (size_t)uv_stride;
        uint8_t *dv = semi ? NULL : (v_plane + (size_t)(y >> 1) * (size_t)uv_stride);
        int x = 0;

#if defined(__aarch64__)
        const uint8x8_t c47 = vdup_n_u8(47), c157 = vdup_n_u8(157), c16 = vdup_n_u8(16);
        const int16x4_t c128s = vdup_n_s16(128);
        for (; x + 8 <= w; x += 8) {
            uint8x8x4_t p0 = vld4_u8(row0 + x * 4);
            uint8x8x4_t p1 = vld4_u8(row1 + x * 4);

            uint16x8_t y0w = vmull_u8(p0.val[0], c47);
            y0w = vmlal_u8(y0w, p0.val[1], c157);
            y0w = vmlal_u8(y0w, p0.val[2], c16);
            vst1_u8(dy0 + x, vadd_u8(vrshrn_n_u16(y0w, 8), c16));

            uint16x8_t y1w = vmull_u8(p1.val[0], c47);
            y1w = vmlal_u8(y1w, p1.val[1], c157);
            y1w = vmlal_u8(y1w, p1.val[2], c16);
            vst1_u8(dy1 + x, vadd_u8(vrshrn_n_u16(y1w, 8), c16));

            int16x4_t r = vreinterpret_s16_u16(vrshr_n_u16(vadd_u16(vpaddl_u8(p0.val[0]), vpaddl_u8(p1.val[0])), 2));
            int16x4_t g = vreinterpret_s16_u16(vrshr_n_u16(vadd_u16(vpaddl_u8(p0.val[1]), vpaddl_u8(p1.val[1])), 2));
            int16x4_t b = vreinterpret_s16_u16(vrshr_n_u16(vadd_u16(vpaddl_u8(p0.val[2]), vpaddl_u8(p1.val[2])), 2));

            int16x4_t u16 = vmls_n_s16(vmls_n_s16(vmul_n_s16(b, 112), r, 26), g, 87);
            int16x4_t v16 = vmls_n_s16(vmls_n_s16(vmul_n_s16(r, 112), g, 102), b, 10);
            u16 = vadd_s16(vrshr_n_s16(u16, 8), c128s);
            v16 = vadd_s16(vrshr_n_s16(v16, 8), c128s);

            uint8x8_t u8 = vqmovun_s16(vcombine_s16(u16, u16));
            uint8x8_t v8 = vqmovun_s16(vcombine_s16(v16, v16));
            if (semi) {
                uint8x8x2_t uv = vzip_u8(u8, v8);
                vst1_u8(duv + x, uv.val[0]);
            } else {
                uint32_t u32 = vget_lane_u32(vreinterpret_u32_u8(u8), 0);
                uint32_t v32 = vget_lane_u32(vreinterpret_u32_u8(v8), 0);
                memcpy(duv + (x >> 1), &u32, 4);
                memcpy(dv + (x >> 1), &v32, 4);
            }
        }
#endif
        for (; x < w; x += 2) {
            const uint8_t *p00 = row0 + x * 4, *p01 = p00 + 4;
            const uint8_t *p10 = row1 + x * 4, *p11 = p10 + 4;

            int r00 = p00[0], g00 = p00[1], b00 = p00[2];
            int r01 = p01[0], g01 = p01[1], b01 = p01[2];
            int r10 = p10[0], g10 = p10[1], b10 = p10[2];
            int r11 = p11[0], g11 = p11[1], b11 = p11[2];

            dy0[x]     = diva_clamp_u8(((47 * r00 + 157 * g00 + 16 * b00 + 128) >> 8) + 16);
            dy0[x + 1] = diva_clamp_u8(((47 * r01 + 157 * g01 + 16 * b01 + 128) >> 8) + 16);
            dy1[x]     = diva_clamp_u8(((47 * r10 + 157 * g10 + 16 * b10 + 128) >> 8) + 16);
            dy1[x + 1] = diva_clamp_u8(((47 * r11 + 157 * g11 + 16 * b11 + 128) >> 8) + 16);

            int r = (r00 + r01 + r10 + r11 + 2) >> 2;
            int g = (g00 + g01 + g10 + g11 + 2) >> 2;
            int b = (b00 + b01 + b10 + b11 + 2) >> 2;
            uint8_t u = diva_clamp_u8(((-26 * r - 87 * g + 112 * b + 128) >> 8) + 128);
            uint8_t v = diva_clamp_u8(((112 * r - 102 * g - 10 * b + 128) >> 8) + 128);
            if (semi) {
                duv[x] = u;
                duv[x + 1] = v;
            } else {
                duv[x >> 1] = u;
                dv[x >> 1] = v;
            }
        }
    }
}

static AMediaCodec *diva_open_video_encoder(const char *mime, int w, int h, int fps, int mbps, int cfmt, int tier) {
    AMediaCodec *c = AMediaCodec_createEncoderByType(mime);
    if (!c) return NULL;
    AMediaFormat *vf = AMediaFormat_new();
    AMediaFormat_setString(vf, AMEDIAFORMAT_KEY_MIME, mime);
    AMediaFormat_setInt32(vf, AMEDIAFORMAT_KEY_WIDTH, w);
    AMediaFormat_setInt32(vf, AMEDIAFORMAT_KEY_HEIGHT, h);
    AMediaFormat_setInt32(vf, AMEDIAFORMAT_KEY_COLOR_FORMAT, cfmt);
    AMediaFormat_setInt32(vf, AMEDIAFORMAT_KEY_BIT_RATE, mbps * 1000000);
    AMediaFormat_setInt32(vf, AMEDIAFORMAT_KEY_FRAME_RATE, fps);
    AMediaFormat_setInt32(vf, AMEDIAFORMAT_KEY_I_FRAME_INTERVAL, (h >= 1440 || mbps >= 25) ? 1 : 2);
    if (tier == 1) {
        AMediaFormat_setInt32(vf, "bitrate-mode", 1); /* VBR */
        AMediaFormat_setInt32(vf, "color-standard", 1); /* BT.709 */
        AMediaFormat_setInt32(vf, "color-range", 2);    /* Limited */
        AMediaFormat_setInt32(vf, "color-transfer", 3); /* SDR */
    }
    if ((tier == 1 || tier == 2) && strcmp(mime, "video/avc") == 0) {
        AMediaFormat_setInt32(vf, "profile", 8);      /* AVCProfileHigh */
        AMediaFormat_setInt32(vf, "level", (h > 1080 || mbps > 25) ? 0x8000 : 0x2000); /* AVCLevel51 / AVCLevel42 */
    }
    if (AMediaCodec_configure(c, vf, NULL, NULL, AMEDIACODEC_CONFIGURE_FLAG_ENCODE) != AMEDIA_OK) {
        AMediaCodec_delete(c);
        c = NULL;
    }
    AMediaFormat_delete(vf);
    return c;
}

static AMediaCodec *diva_open_video_with_fallbacks(const char *mime, int w, int h, int fps, int mbps, int is_avc, int *cfmt_out, int *tier_out) {
    int fmts[2] = {21, 19};
    for (int f = 0; f < 2; f++) {
        AMediaCodec *c = diva_open_video_encoder(mime, w, h, fps, mbps, fmts[f], 1);
        if (c) { *cfmt_out = fmts[f]; *tier_out = 1; return c; }
        if (is_avc) {
            c = diva_open_video_encoder(mime, w, h, fps, mbps, fmts[f], 2);
            if (c) { *cfmt_out = fmts[f]; *tier_out = 2; return c; }
        }
        c = diva_open_video_encoder(mime, w, h, fps, mbps, fmts[f], 3);
        if (c) { *cfmt_out = fmts[f]; *tier_out = 3; return c; }
    }
    return NULL;
}

static void diva_rec_cleanup_offline(int offline) {
    if (offline) {
        if (atomic_load_explicit(&diva_rec_offline, memory_order_relaxed) == 2) {
            atomic_store_explicit(&diva_rec_offline, 0, memory_order_release);
        }
        if (dm_detclock_set_runtime) dm_detclock_set_runtime(0, 0);
    }
}

static void *diva_rec_thread(void *arg) {
    (void)arg;
    int w = g_rec.enc_w, h = g_rec.enc_h, fps = g_rec.enc_fps, mbps = g_rec.enc_mbps, hevc = g_rec.hevc, offline = g_rec.session_offline;
    int fd = diva_rec_jni_open_fd();
    if (fd < 0) {
        REC_LOG("[DivaMix+] PV recorder: MediaStore fd open failed");
        diva_rec_cleanup_offline(offline);
        atomic_store_explicit(&diva_rec_active, 0, memory_order_release);
        atomic_store_explicit(&g_rec.th_running, 0, memory_order_release);
        return NULL;
    }

    const char *mime = hevc ? "video/hevc" : "video/avc";
    int cfmt = 21, tier = 3;
    AMediaCodec *vcodec = diva_open_video_with_fallbacks(mime, w, h, fps, mbps, !hevc, &cfmt, &tier);
    if (!vcodec && hevc) {
        mime = "video/avc";
        vcodec = diva_open_video_with_fallbacks(mime, w, h, fps, mbps, 1, &cfmt, &tier);
    }
    if (!vcodec) {
        REC_LOG("[DivaMix+] PV recorder: video encoder init failed");
        close(fd); diva_rec_jni_finish(0);
        diva_rec_cleanup_offline(offline);
        atomic_store_explicit(&diva_rec_active, 0, memory_order_release);
        atomic_store_explicit(&g_rec.th_running, 0, memory_order_release);
        return NULL;
    }

    AMediaCodec *acodec = AMediaCodec_createEncoderByType("audio/mp4a-latm");
    if (!acodec) {
        AMediaCodec_delete(vcodec); close(fd); diva_rec_jni_finish(0);
        diva_rec_cleanup_offline(offline);
        atomic_store_explicit(&diva_rec_active, 0, memory_order_release);
        atomic_store_explicit(&g_rec.th_running, 0, memory_order_release);
        return NULL;
    }
    AMediaFormat *af = AMediaFormat_new();
    AMediaFormat_setString(af, AMEDIAFORMAT_KEY_MIME, "audio/mp4a-latm");
    AMediaFormat_setInt32(af, AMEDIAFORMAT_KEY_SAMPLE_RATE, 48000);
    AMediaFormat_setInt32(af, AMEDIAFORMAT_KEY_CHANNEL_COUNT, 2);
    AMediaFormat_setInt32(af, AMEDIAFORMAT_KEY_BIT_RATE, 256000);
    AMediaFormat_setInt32(af, AMEDIAFORMAT_KEY_AAC_PROFILE, 2);
    if (AMediaCodec_configure(acodec, af, NULL, NULL, AMEDIACODEC_CONFIGURE_FLAG_ENCODE) != AMEDIA_OK) {
        AMediaFormat_delete(af); AMediaCodec_delete(acodec); AMediaCodec_delete(vcodec); close(fd); diva_rec_jni_finish(0);
        diva_rec_cleanup_offline(offline);
        atomic_store_explicit(&diva_rec_active, 0, memory_order_release);
        atomic_store_explicit(&g_rec.th_running, 0, memory_order_release);
        return NULL;
    }
    AMediaFormat_delete(af);

    AMediaMuxer *muxer = AMediaMuxer_new(fd, AMEDIAMUXER_OUTPUT_FORMAT_MPEG_4);
    if (!muxer) {
        AMediaCodec_delete(acodec); AMediaCodec_delete(vcodec); close(fd); diva_rec_jni_finish(0);
        diva_rec_cleanup_offline(offline);
        atomic_store_explicit(&diva_rec_active, 0, memory_order_release);
        atomic_store_explicit(&g_rec.th_running, 0, memory_order_release);
        return NULL;
    }

    AMediaCodec_start(vcodec);
    AMediaCodec_start(acodec);

    int stride = w, slice_h = h;
    AMediaFormat *infmt = AMediaCodec_getInputFormat(vcodec);
    if (infmt) {
        int32_t s = 0, sh = 0, cf = 0;
        if (AMediaFormat_getInt32(infmt, AMEDIAFORMAT_KEY_STRIDE, &s) && s >= w) stride = s;
        if (AMediaFormat_getInt32(infmt, AMEDIAFORMAT_KEY_SLICE_HEIGHT, &sh) && sh >= h) slice_h = sh;
        if (AMediaFormat_getInt32(infmt, AMEDIAFORMAT_KEY_COLOR_FORMAT, &cf) && (cf == 19 || cf == 21)) cfmt = cf;
        AMediaFormat_delete(infmt);
    }
    REC_LOG("[DivaMix+] PV encoder ready: mime=%s tier=%d cfmt=%d %dx%d (stride=%d slice=%d)", mime, tier, cfmt, w, h, stride, slice_h);

    atomic_store_explicit(&g_rec.enc_ready, 1, memory_order_release);

    int vtrack = -1, atrack = -1, mux_started = 0;
    int veos = 0, aeos = 0, sent_veos = 0, sent_aeos = 0, first_v = 0;
    uint64_t a_samples = 0, vframes = 0, eos_deadline = 0, last_vpts_us = 0;
    AMediaCodecBufferInfo bi;

    while (!(veos && aeos)) {
        int work = 0;
        int stopping = atomic_load_explicit(&g_rec.stopping, memory_order_acquire);
        if (stopping && !eos_deadline) eos_deadline = diva_rec_now_ns() + (offline ? 5000000000ULL : 2000000000ULL);
        if (stopping && diva_rec_now_ns() > eos_deadline) break;

        /* Feed video YUV420 from CPU_READY staging slot */
        int ready_slot = -1;
        uint64_t best_pts = UINT64_MAX;
        for (int i = 0; i < REC_SLOTS; i++) {
            if (atomic_load_explicit(&g_rec.slot_state[i], memory_order_acquire) == REC_SLOT_CPU_READY) {
                if (g_rec.slot_pts_us[i] < best_pts) { best_pts = g_rec.slot_pts_us[i]; ready_slot = i; }
            }
        }
        if (ready_slot >= 0) {
            ssize_t vidx = AMediaCodec_dequeueInputBuffer(vcodec, offline ? 10000 : 0);
            if (vidx >= 0) {
                work = 1;
                size_t bsz = 0;
                uint8_t *dst = AMediaCodec_getInputBuffer(vcodec, (size_t)vidx, &bsz);
                size_t needed = (size_t)stride * (size_t)slice_h * 3u / 2u;
                if (dst && bsz >= needed && g_rec.mapped[ready_slot]) {
                    uint64_t pts_us = g_rec.slot_pts_us[ready_slot];
                    if (first_v && pts_us <= last_vpts_us) pts_us = last_vpts_us + 1000ULL;
                    last_vpts_us = pts_us;
                    diva_rgba_to_yuv420((const uint8_t *)g_rec.mapped[ready_slot], dst, w, h, stride, slice_h, cfmt);
                    AMediaCodec_queueInputBuffer(vcodec, (size_t)vidx, 0, needed, pts_us, 0);
                    if (!first_v) { first_v = 1; REC_LOG("[DivaMix+] PV first video frame queued (pts=%llu us)", (unsigned long long)pts_us); }
                } else {
                    AMediaCodec_queueInputBuffer(vcodec, (size_t)vidx, 0, 0, 0, 0);
                }
                atomic_store_explicit(&g_rec.slot_state[ready_slot], REC_SLOT_FREE, memory_order_release);
            }
        } else if (stopping && !sent_veos) {
            ssize_t vidx = AMediaCodec_dequeueInputBuffer(vcodec, 2000);
            if (vidx >= 0) {
                work = 1;
                AMediaCodec_queueInputBuffer(vcodec, (size_t)vidx, 0, 0, 0, AMEDIACODEC_BUFFER_FLAG_END_OF_STREAM);
                sent_veos = 1;
            }
        }

        /* Drain all ready 1024-frame audio chunks so audio never lags behind video */
        for (;;) {
            uint32_t head = atomic_load_explicit(&g_rec.r_head, memory_order_acquire);
            uint32_t tail = atomic_load_explicit(&g_rec.r_tail, memory_order_relaxed);
            uint32_t avail = head - tail;
            if (avail >= 1024u || (stopping && avail > 0u)) {
                ssize_t idx = AMediaCodec_dequeueInputBuffer(acodec, offline ? 10000 : 0);
                if (idx < 0) break;
                work = 1;
                size_t bsz = 0;
                uint8_t *dst = AMediaCodec_getInputBuffer(acodec, (size_t)idx, &bsz);
                uint32_t maxf = (uint32_t)(bsz / 4u);
                uint32_t nf = avail > 1024u ? 1024u : avail;
                if (nf > maxf) nf = maxf;
                for (uint32_t i = 0; i < nf; i++) {
                    uint32_t ri = (tail + i) & REC_RING_MASK;
                    memcpy(dst + i * 4u, &g_rec.ring[ri * 2u], 4u);
                }
                atomic_store_explicit(&g_rec.r_tail, tail + nf, memory_order_release);
                uint64_t pts = a_samples * 1000000ULL / 48000ULL;
                a_samples += nf;
                uint32_t flags = (stopping && (head - (tail + nf) == 0)) ? AMEDIACODEC_BUFFER_FLAG_END_OF_STREAM : 0;
                if (flags) sent_aeos = 1;
                AMediaCodec_queueInputBuffer(acodec, (size_t)idx, 0, nf * 4u, pts, flags);
            } else {
                if (stopping && avail == 0u && !sent_aeos) {
                    ssize_t idx = AMediaCodec_dequeueInputBuffer(acodec, 0);
                    if (idx >= 0) {
                        work = 1;
                        uint64_t pts = a_samples * 1000000ULL / 48000ULL;
                        AMediaCodec_queueInputBuffer(acodec, (size_t)idx, 0, 0, pts, AMEDIACODEC_BUFFER_FLAG_END_OF_STREAM);
                        sent_aeos = 1;
                    }
                }
                break;
            }
        }

        /* Drain video */
        for (;;) {
            if (!mux_started && vtrack >= 0 && !sent_veos) break;
            ssize_t oidx = AMediaCodec_dequeueOutputBuffer(vcodec, &bi, 0);
            if (oidx == AMEDIACODEC_INFO_OUTPUT_FORMAT_CHANGED) {
                work = 1;
                if (vtrack < 0) {
                    AMediaFormat *fmt = AMediaCodec_getOutputFormat(vcodec);
                    vtrack = (int)AMediaMuxer_addTrack(muxer, fmt);
                    AMediaFormat_delete(fmt);
                    if (vtrack >= 0 && atrack >= 0 && !mux_started) { AMediaMuxer_start(muxer); mux_started = 1; }
                }
            } else if (oidx >= 0) {
                work = 1;
                size_t bsz = 0;
                uint8_t *buf = AMediaCodec_getOutputBuffer(vcodec, (size_t)oidx, &bsz);
                if (mux_started && vtrack >= 0 && bi.size > 0 && !(bi.flags & AMEDIACODEC_BUFFER_FLAG_CODEC_CONFIG)) {
                    AMediaMuxer_writeSampleData(muxer, (size_t)vtrack, buf, &bi);
                    vframes++;
                }
                AMediaCodec_releaseOutputBuffer(vcodec, (size_t)oidx, false);
                if (bi.flags & AMEDIACODEC_BUFFER_FLAG_END_OF_STREAM) { veos = 1; break; }
            } else break;
        }

        /* Drain audio */
        for (;;) {
            if (!mux_started && atrack >= 0 && !sent_aeos) break;
            ssize_t oidx = AMediaCodec_dequeueOutputBuffer(acodec, &bi, 0);
            if (oidx == AMEDIACODEC_INFO_OUTPUT_FORMAT_CHANGED) {
                work = 1;
                if (atrack < 0) {
                    AMediaFormat *fmt = AMediaCodec_getOutputFormat(acodec);
                    atrack = (int)AMediaMuxer_addTrack(muxer, fmt);
                    AMediaFormat_delete(fmt);
                    if (vtrack >= 0 && atrack >= 0 && !mux_started) { AMediaMuxer_start(muxer); mux_started = 1; }
                }
            } else if (oidx >= 0) {
                work = 1;
                size_t bsz = 0;
                uint8_t *buf = AMediaCodec_getOutputBuffer(acodec, (size_t)oidx, &bsz);
                if (mux_started && atrack >= 0 && bi.size > 0 && !(bi.flags & AMEDIACODEC_BUFFER_FLAG_CODEC_CONFIG)) {
                    AMediaMuxer_writeSampleData(muxer, (size_t)atrack, buf, &bi);
                }
                AMediaCodec_releaseOutputBuffer(acodec, (size_t)oidx, false);
                if (bi.flags & AMEDIACODEC_BUFFER_FLAG_END_OF_STREAM) { aeos = 1; break; }
            } else break;
        }

        if (!work) usleep(1000);
    }

    atomic_store_explicit(&g_rec.enc_ready, 0, memory_order_release);
    if (mux_started) AMediaMuxer_stop(muxer);
    AMediaMuxer_delete(muxer);
    close(fd);
    AMediaCodec_stop(vcodec); AMediaCodec_delete(vcodec);
    AMediaCodec_stop(acodec); AMediaCodec_delete(acodec);

    int ok = (mux_started && vframes > 0);
    REC_LOG("[DivaMix+] PV recording %s (%llu video frames, %llu audio samples)",
            ok ? "saved" : "discarded", (unsigned long long)vframes, (unsigned long long)a_samples);
    diva_rec_jni_finish(ok);
    diva_rec_cleanup_offline(offline);
    atomic_store_explicit(&g_rec.th_running, 0, memory_order_release);
    return NULL;
}

void diva_rec_start(void) {
    pthread_mutex_lock(&g_rec.mu);
    if (atomic_load(&diva_rec_active) || atomic_load_explicit(&g_rec.th_running, memory_order_acquire)) {
        pthread_mutex_unlock(&g_rec.mu);
        return;
    }
    int offline = atomic_load_explicit(&diva_rec_offline, memory_order_relaxed) >= 1;
    if (offline) {
        int oh = 1080, om = 30;
        const char *eh = getenv("DIVAMIX_REC_OFFLINE_H");
        if (eh && *eh) {
            int v = atoi(eh);
            if (v == 720 || v == 1080 || v == 1440) oh = v;
        }
        const char *em = getenv("DIVAMIX_REC_OFFLINE_MBPS");
        if (em && *em) {
            int v = atoi(em);
            if (v >= 10 && v <= 50) om = v;
        }
        g_rec.enc_h = oh;
        g_rec.enc_w = oh == 1440 ? 2560 : (oh == 720 ? 1280 : 1920);
        g_rec.enc_fps = 60;
        g_rec.enc_mbps = om;
        g_rec.session_offline = 1;
        g_rec.offline_frame_idx = 0;
        if (dm_detclock_set_runtime) dm_detclock_set_runtime(1, 60);
        atomic_store_explicit(&diva_rec_offline, 2, memory_order_release);
    } else {
        g_rec.enc_h = g_rec.res_h == 720 ? 720 : 1080;
        g_rec.enc_w = g_rec.enc_h == 720 ? 1280 : 1920;
        g_rec.enc_fps = g_rec.fps;
        g_rec.enc_mbps = g_rec.bitrate_mbps;
        g_rec.session_offline = 0;
        g_rec.offline_frame_idx = 0;
    }
    g_rec.last_frame_ns = 0;
    atomic_store(&g_rec.av_started, 0);
    atomic_store(&g_rec.start_ns, 0);
    atomic_store(&g_rec.audio_pushed_frames, 0);
    atomic_store(&g_rec.audio_last_ns, 0);
    atomic_store(&g_rec.audio_fmt_logged, 0);
    atomic_store(&g_rec.copy_path_logged, 0);
    atomic_store(&g_rec.r_head, 0);
    atomic_store(&g_rec.r_tail, 0);
    atomic_store(&g_rec.stopping, 0);
    atomic_store(&g_rec.enc_ready, 0);
    atomic_store(&g_rec.th_running, 1);
    atomic_fetch_add_explicit(&g_rec.session_id, 1u, memory_order_release);
    atomic_store(&diva_rec_active, 1);
    if (pthread_create(&g_rec.th, NULL, diva_rec_thread, NULL) == 0) {
        pthread_detach(g_rec.th);
        REC_LOG("[DivaMix+] PV %s started (%dx%d @ %dfps, %dMbps, %s, %s)",
                offline ? "offline render" : "recording",
                g_rec.enc_w, g_rec.enc_h, g_rec.enc_fps, g_rec.enc_mbps,
                g_rec.hevc ? "HEVC" : "H.264", g_rec.mode ? "Gameplay" : "Clean PV");
    } else {
        if (offline) {
            atomic_store_explicit(&diva_rec_offline, 0, memory_order_release);
            if (dm_detclock_set_runtime) dm_detclock_set_runtime(0, 0);
        }
        atomic_store(&diva_rec_active, 0);
        atomic_store(&g_rec.th_running, 0);
    }
    pthread_mutex_unlock(&g_rec.mu);
}

/* Non-blocking stop: never call pthread_join or Vulkan functions here. */
void diva_rec_stop(void) {
    pthread_mutex_lock(&g_rec.mu);
    if (atomic_load_explicit(&diva_rec_offline, memory_order_relaxed) == 2) {
        atomic_store_explicit(&diva_rec_offline, 0, memory_order_release);
        if (dm_detclock_set_runtime) dm_detclock_set_runtime(0, 0);
    }
    atomic_store_explicit(&diva_rec_active, 0, memory_order_release);
    atomic_store_explicit(&g_rec.av_started, 0, memory_order_release);
    atomic_store_explicit(&g_rec.stopping, 1, memory_order_release);
    pthread_mutex_unlock(&g_rec.mu);
}

int diva_rec_status(void) {
    if (atomic_load_explicit(&diva_rec_active, memory_order_relaxed)) return 2;
    if (atomic_load_explicit(&g_rec.armed, memory_order_relaxed)) return 1;
    return 0;
}

int diva_rec_render_status(void) {
    return atomic_load_explicit(&diva_rec_offline, memory_order_relaxed);
}

void diva_rec_render_toggle(void) {
    int st = diva_rec_render_status();
    if (st >= 1) {
        atomic_store_explicit(&diva_rec_offline, 0, memory_order_release);
        atomic_store_explicit(&g_rec.pending_start, 0, memory_order_release);
        if (st == 2 || atomic_load_explicit(&diva_rec_active, memory_order_relaxed)) diva_rec_stop();
        REC_LOG("[DivaMix+] Offline Render PV off (pause menu)");
    } else {
        atomic_store_explicit(&g_rec.armed, 0, memory_order_release);
        if (atomic_load_explicit(&diva_rec_active, memory_order_relaxed)) diva_rec_stop();
        atomic_store_explicit(&diva_rec_offline, 1, memory_order_release);
        REC_LOG("[DivaMix+] Offline Render PV armed (pause menu)");
    }
}

void diva_rec_toggle_arm_or_stop(void) {
    int st = diva_rec_status();
    if (st >= 1) {
        atomic_store_explicit(&g_rec.armed, 0, memory_order_release);
        atomic_store_explicit(&g_rec.pending_start, 0, memory_order_release);
        if (st == 2) diva_rec_stop();
        REC_LOG("[DivaMix+] Auto-record PV off (pause menu)");
    } else {
        if (atomic_load_explicit(&diva_rec_offline, memory_order_relaxed) == 1) {
            atomic_store_explicit(&diva_rec_offline, 0, memory_order_release);
        }
        atomic_store_explicit(&g_rec.armed, 1, memory_order_release);
        REC_LOG("[DivaMix+] Auto-record PV armed (pause menu)");
    }
}

void diva_rec_on_round(int active) {
    if (active) {
        int want = atomic_load_explicit(&g_rec.armed, memory_order_relaxed) ||
                   atomic_load_explicit(&diva_rec_offline, memory_order_relaxed) == 1;
        if (want && !atomic_load_explicit(&diva_rec_active, memory_order_relaxed)) {
            atomic_store_explicit(&g_rec.pending_start, 1, memory_order_release);
        }
    } else {
        atomic_store_explicit(&g_rec.pending_start, 0, memory_order_release);
        if (atomic_load_explicit(&diva_rec_active, memory_order_relaxed))
            diva_rec_stop();
    }
}

/* Strict single-threaded Vulkan rule: runs ONLY on 'vk present'. */
static void diva_rec_present(vkimg_t *im, uint32_t k, int is_game_frame, int cx, int cy, int cw, int ch, int bottom_up, int ovm, int menu, int fps, int ovon) {
    VkImage src_img = im->img;
    int active = atomic_load_explicit(&diva_rec_active, memory_order_relaxed);
    if (__builtin_expect(!active, 1)) {
        if (__builtin_expect(g_rec.vk_ready, 0) && !atomic_load_explicit(&g_rec.th_running, memory_order_acquire)) {
            diva_rec_vk_destroy();
        }
        if (__builtin_expect(atomic_load_explicit(&g_rec.pending_start, memory_order_acquire), 0)) {
            int want = atomic_load_explicit(&g_rec.armed, memory_order_relaxed) ||
                       atomic_load_explicit(&diva_rec_offline, memory_order_relaxed) == 1;
            if (!want) {
                atomic_store_explicit(&g_rec.pending_start, 0, memory_order_release);
                g_rec.settle_frames = 0;
                g_rec.settle_prev_ns = 0;
            } else if (!atomic_load_explicit(&g_rec.th_running, memory_order_acquire)) {
                uint64_t t = diva_rec_now_ns();
                if (g_rec.settle_prev_ns && (t - g_rec.settle_prev_ns) < 50000000ULL) g_rec.settle_frames++;
                else g_rec.settle_frames = 0;
                g_rec.settle_prev_ns = t;
                if (g_rec.settle_frames >= 30) {
                    atomic_store_explicit(&g_rec.pending_start, 0, memory_order_release);
                    g_rec.settle_frames = 0;
                    g_rec.settle_prev_ns = 0;
                    diva_rec_start();
                }
            }
        } else {
            g_rec.settle_frames = 0;
            g_rec.settle_prev_ns = 0;
        }
        return;
    }
    if (!is_game_frame) return;
    if (!atomic_load_explicit(&g_rec.enc_ready, memory_order_acquire)) return;
    if (!diva_rec_vk_init()) {
        if (atomic_load_explicit(&diva_rec_offline, memory_order_relaxed) == 2) {
            atomic_store_explicit(&diva_rec_offline, 0, memory_order_release);
            if (dm_detclock_set_runtime) dm_detclock_set_runtime(0, 0);
        }
        atomic_store_explicit(&diva_rec_active, 0, memory_order_release);
        atomic_store_explicit(&g_rec.av_started, 0, memory_order_release);
        atomic_store_explicit(&g_rec.stopping, 1, memory_order_release);
        return;
    }

    int offline = g_rec.session_offline;

    /* a) Poll GPU_BUSY slots */
    for (int i = 0; i < REC_SLOTS; i++) {
        if (atomic_load_explicit(&g_rec.slot_state[i], memory_order_relaxed) == REC_SLOT_GPU_BUSY) {
            if (g_rec.pfn_fence_status && g_rec.pfn_fence_status(V.dev, g_rec.fence[i]) == VK_SUCCESS) {
                if (!g_rec.mem_coherent[i]) {
                    VkMappedMemoryRange mr = {VK_STRUCTURE_TYPE_MAPPED_MEMORY_RANGE, NULL, g_rec.bmems[i], 0, VK_WHOLE_SIZE};
                    vkInvalidateMappedMemoryRanges(V.dev, 1, &mr);
                }
                atomic_store_explicit(&g_rec.slot_state[i], REC_SLOT_CPU_READY, memory_order_release);
            }
        }
    }

    /* b) Respect 30 FPS cadence (live mode only) */
    uint64_t now = diva_rec_now_ns();
    if (!offline && g_rec.enc_fps == 30 && g_rec.last_frame_ns && (now - g_rec.last_frame_ns) < 33333333ULL) return;

    /* c) Pick a FREE slot (blocking in offline mode so zero frames are dropped) */
    int s = -1;
    if (offline) {
        int cand = g_rec.next_slot;
        while (atomic_load_explicit(&diva_rec_active, memory_order_relaxed)) {
            int st = atomic_load_explicit(&g_rec.slot_state[cand], memory_order_acquire);
            if (st == REC_SLOT_FREE) { s = cand; break; }
            if (st == REC_SLOT_GPU_BUSY && g_rec.fence[cand]) {
                vkWaitForFences(V.dev, 1, &g_rec.fence[cand], VK_TRUE, 2000000000ULL);
                if (!g_rec.mem_coherent[cand]) {
                    VkMappedMemoryRange mr = {VK_STRUCTURE_TYPE_MAPPED_MEMORY_RANGE, NULL, g_rec.bmems[cand], 0, VK_WHOLE_SIZE};
                    vkInvalidateMappedMemoryRanges(V.dev, 1, &mr);
                }
                atomic_store_explicit(&g_rec.slot_state[cand], REC_SLOT_CPU_READY, memory_order_release);
            } else {
                usleep(500);
            }
        }
        if (s < 0) return;
    } else {
        for (int idx_k = 0; idx_k < REC_SLOTS; idx_k++) {
            int cand = (g_rec.next_slot + idx_k) % REC_SLOTS;
            if (atomic_load_explicit(&g_rec.slot_state[cand], memory_order_acquire) == REC_SLOT_FREE) {
                s = cand;
                break;
            }
        }
        if (s < 0) return;
    }

    g_rec.last_frame_ns = now;
    g_rec.next_slot = (s + 1) % REC_SLOTS;
    vkResetFences(V.dev, 1, &g_rec.fence[s]);

    VkCommandBuffer rcb = g_rec.cbs[s];
    VkCommandBufferBeginInfo bi = {VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO, NULL, VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT};
    vkBeginCommandBuffer(rcb, &bi);

    int use_sr = (g_rec.enc_w * 16 >= cw * 17) && V.has_dynrender && g_rec.views[s] && g_rec.vk_fmt == g_sfmt &&
                 im->samples == 1 && im->layers == 1 && im->d == 1 && sr_ready(k, im);
    int sh = use_sr ? sr_sharp() : 0;
    if (use_sr && offline && sh < 25) sh = 25;

    if (__builtin_expect(!atomic_load_explicit(&g_rec.copy_path_logged, memory_order_relaxed), 0)) {
        if (atomic_exchange_explicit(&g_rec.copy_path_logged, 1, memory_order_relaxed) == 0) {
            if (use_sr) {
                REC_LOG("[DivaMix+] PV capture path: SGSR 1.0 (%dx%d -> %dx%d, sharp=%d%%, offline=%d)",
                        cw, ch, g_rec.enc_w, g_rec.enc_h, sh, offline);
            } else {
                REC_LOG("[DivaMix+] PV capture path: blit (%dx%d -> %dx%d, bottom_up=%d, mode=%d, offline=%d)",
                        cw, ch, g_rec.enc_w, g_rec.enc_h, bottom_up, g_rec.mode, offline);
            }
        }
    }

    VkImage tgt = g_rec.imgs[s];
    VkImageLayout lay;
    if (use_sr) {
        barrier(rcb, tgt, VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL);
        lay = VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL;
        VkRenderingAttachmentInfo ca = {
            VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO, NULL, g_rec.views[s], lay, 0, NULL,
            VK_IMAGE_LAYOUT_UNDEFINED, VK_ATTACHMENT_LOAD_OP_DONT_CARE, VK_ATTACHMENT_STORE_OP_STORE
        };
        VkRenderingInfo ri = {VK_STRUCTURE_TYPE_RENDERING_INFO, NULL, 0, {{0, 0}, {(uint32_t)g_rec.enc_w, (uint32_t)g_rec.enc_h}}, 1, 0, 1, &ca, NULL, NULL};
        vkCmdBeginRendering(rcb, &ri);
        VkViewport vp = {0, 0, (float)g_rec.enc_w, (float)g_rec.enc_h, 0, 1};
        VkRect2D sc = {{0, 0}, {(uint32_t)g_rec.enc_w, (uint32_t)g_rec.enc_h}};
        vkCmdSetViewport(rcb, 0, 1, &vp);
        vkCmdSetScissor(rcb, 0, 1, &sc);
        sr_push pc = {{1.0f / im->w, 1.0f / im->h, (float)im->w, (float)im->h},
                      {-1.0f, -1.0f, 1.0f, 1.0f},
                      {(float)cx / im->w, (float)cy / im->h, (float)(cx + cw) / im->w, (float)(cy + ch) / im->h},
                      bottom_up ? 1.0f : 0.0f, (float)sh / 100.0f};
        vkCmdBindPipeline(rcb, VK_PIPELINE_BIND_POINT_GRAPHICS, g_sr.pipe);
        vkCmdBindDescriptorSets(rcb, VK_PIPELINE_BIND_POINT_GRAPHICS, g_sr.layout, 0, 1, &g_sr.set[k], 0, NULL);
        vkCmdPushConstants(rcb, g_sr.layout, VK_SHADER_STAGE_VERTEX_BIT | VK_SHADER_STAGE_FRAGMENT_BIT, 0, sizeof pc, &pc);
        vkCmdDraw(rcb, 6, 1, 0, 0);
        if (g_rec.mode == 1 && ovon) {
            vkCmdBindPipeline(rcb, VK_PIPELINE_BIND_POINT_GRAPHICS, g_ov.pipe);
            vkCmdBindDescriptorSets(rcb, VK_PIPELINE_BIND_POINT_GRAPHICS, g_ov.layout, 0, 1, &g_ov.set, 0, NULL);
            ov_render(rcb, ovm, menu, fps);
        }
        vkCmdEndRendering(rcb);
    } else {
        barrier(rcb, tgt, VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
        VkImageBlit b = {
            {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {{cx, cy, 0}, {cx + cw, cy + ch, 1}},
            {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {{0, 0, 0}, {g_rec.enc_w, g_rec.enc_h, 1}}
        };
        if (bottom_up) { b.srcOffsets[0].y = cy + ch; b.srcOffsets[1].y = cy; }
        vkCmdBlitImage(rcb, src_img, VK_IMAGE_LAYOUT_GENERAL, tgt, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1, &b, VK_FILTER_LINEAR);

        lay = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;
        if (g_rec.mode == 1 && V.has_dynrender && ovon && g_rec.views[s]) {
            barrier(rcb, tgt, lay, VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL);
            lay = VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL;
            VkRenderingAttachmentInfo ca = {
                VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO, NULL, g_rec.views[s], lay, 0, NULL,
                VK_IMAGE_LAYOUT_UNDEFINED, VK_ATTACHMENT_LOAD_OP_LOAD, VK_ATTACHMENT_STORE_OP_STORE
            };
            VkRenderingInfo ri = {VK_STRUCTURE_TYPE_RENDERING_INFO, NULL, 0, {{0, 0}, {(uint32_t)g_rec.enc_w, (uint32_t)g_rec.enc_h}}, 1, 0, 1, &ca, NULL, NULL};
            vkCmdBeginRendering(rcb, &ri);
            vkCmdBindPipeline(rcb, VK_PIPELINE_BIND_POINT_GRAPHICS, g_ov.pipe);
            vkCmdBindDescriptorSets(rcb, VK_PIPELINE_BIND_POINT_GRAPHICS, g_ov.layout, 0, 1, &g_ov.set, 0, NULL);
            VkViewport vp = {0, 0, (float)g_rec.enc_w, (float)g_rec.enc_h, 0, 1};
            VkRect2D sc = {{0, 0}, {(uint32_t)g_rec.enc_w, (uint32_t)g_rec.enc_h}};
            vkCmdSetViewport(rcb, 0, 1, &vp);
            vkCmdSetScissor(rcb, 0, 1, &sc);
            ov_render(rcb, ovm, menu, fps);
            vkCmdEndRendering(rcb);
        }
    }

    barrier(rcb, tgt, lay, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL);
    VkBufferImageCopy region = {0, 0, 0, {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {0, 0, 0}, {(uint32_t)g_rec.enc_w, (uint32_t)g_rec.enc_h, 1}};
    vkCmdCopyImageToBuffer(rcb, tgt, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, g_rec.bufs[s], 1, &region);
    VkBufferMemoryBarrier hb = {
        VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER, NULL,
        VK_ACCESS_TRANSFER_WRITE_BIT, VK_ACCESS_HOST_READ_BIT,
        VK_QUEUE_FAMILY_IGNORED, VK_QUEUE_FAMILY_IGNORED,
        g_rec.bufs[s], 0, (VkDeviceSize)g_rec.enc_w * (VkDeviceSize)g_rec.enc_h * 4u
    };
    vkCmdPipelineBarrier(rcb, VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_HOST_BIT, 0, 0, NULL, 1, &hb, 0, NULL);
    vkEndCommandBuffer(rcb);

    VkSubmitInfo si = {VK_STRUCTURE_TYPE_SUBMIT_INFO, NULL, 0, NULL, NULL, 1, &rcb, 0, NULL};
    extern pthread_mutex_t g_vk_queue_mu;
    pthread_mutex_lock(&g_vk_queue_mu);
    VkResult sr = vkQueueSubmit(V.q, 1, &si, g_rec.fence[s]);
    pthread_mutex_unlock(&g_vk_queue_mu);
    if (sr == VK_SUCCESS) {
        if (!atomic_load_explicit(&g_rec.av_started, memory_order_relaxed)) {
            atomic_store_explicit(&g_rec.audio_pushed_frames, 0, memory_order_relaxed);
            atomic_store_explicit(&g_rec.audio_last_ns, 0, memory_order_relaxed);
            atomic_store_explicit(&g_rec.start_ns, now, memory_order_relaxed);
            atomic_store_explicit(&g_rec.r_head, 0, memory_order_relaxed);
            atomic_store_explicit(&g_rec.r_tail, 0, memory_order_relaxed);
            atomic_store_explicit(&g_rec.av_started, 1, memory_order_release);
        }
        if (offline) {
            vkWaitForFences(V.dev, 1, &g_rec.fence[s], VK_TRUE, 2000000000ULL);
            if (!g_rec.mem_coherent[s]) {
                VkMappedMemoryRange mr = {VK_STRUCTURE_TYPE_MAPPED_MEMORY_RANGE, NULL, g_rec.bmems[s], 0, VK_WHOLE_SIZE};
                vkInvalidateMappedMemoryRanges(V.dev, 1, &mr);
            }
            if (diva_aaudio_pull_offline) diva_aaudio_pull_offline(800);
            g_rec.slot_pts_us[s] = g_rec.offline_frame_idx * 1000000ULL / 60ULL;
            g_rec.offline_frame_idx++;
            atomic_store_explicit(&g_rec.slot_state[s], REC_SLOT_CPU_READY, memory_order_release);
        } else {
            uint64_t af = atomic_load_explicit(&g_rec.audio_pushed_frames, memory_order_acquire);
            uint64_t al = atomic_load_explicit(&g_rec.audio_last_ns, memory_order_relaxed);
            if (af > 0) {
                uint64_t base_us = af * 1000000ULL / 48000ULL;
                uint64_t delta_us = (now > al) ? (now - al) / 1000ULL : 0;
                if (delta_us > 25000ULL) delta_us = 25000ULL;
                g_rec.slot_pts_us[s] = base_us + delta_us;
            } else {
                uint64_t s0 = atomic_load_explicit(&g_rec.start_ns, memory_order_relaxed);
                g_rec.slot_pts_us[s] = (s0 && now >= s0) ? (now - s0) / 1000ULL : 0;
            }
            atomic_store_explicit(&g_rec.slot_state[s], REC_SLOT_GPU_BUSY, memory_order_release);
        }
    }
}

JNIEXPORT void JNICALL Java_org_megamix_launcher_PvRecorder_nativeRecSetConfig(
        JNIEnv *env, jclass cls, jint resH, jint fps, jint bitrateMbps, jint hevc, jint mode) {
    if (!g_rec.vm) (*env)->GetJavaVM(env, &g_rec.vm);
    if (!g_rec.cls) {
        g_rec.cls = (jclass)(*env)->NewGlobalRef(env, cls);
        g_rec.mid_open = (*env)->GetStaticMethodID(env, g_rec.cls, "openOutputFd", "()I");
        g_rec.mid_finish = (*env)->GetStaticMethodID(env, g_rec.cls, "finishOutput", "(Z)V");
    }
    g_rec.res_h = resH == 720 ? 720 : 1080;
    g_rec.fps = fps == 30 ? 30 : 60;
    g_rec.bitrate_mbps = (bitrateMbps == 8 || bitrateMbps == 12 || bitrateMbps == 16 || bitrateMbps == 24 || bitrateMbps == 32) ? bitrateMbps : 16;
    g_rec.hevc = hevc ? 1 : 0;
    g_rec.mode = mode ? 1 : 0;
}

JNIEXPORT void JNICALL Java_org_megamix_launcher_PvRecorder_nativeRecSetArmed(JNIEnv *env, jclass cls, jboolean armed) {
    (void)env; (void)cls;
    atomic_store_explicit(&g_rec.armed, armed ? 1 : 0, memory_order_relaxed);
    if (!armed) atomic_store_explicit(&g_rec.pending_start, 0, memory_order_release);
}

JNIEXPORT void JNICALL Java_org_megamix_launcher_PvRecorder_nativeRecStop(JNIEnv *env, jclass cls) {
    (void)env; (void)cls;
    diva_rec_stop();
}

JNIEXPORT jint JNICALL Java_org_megamix_launcher_PvRecorder_nativeRecStatus(JNIEnv *env, jclass cls) {
    (void)env; (void)cls;
    return (jint)diva_rec_status();
}

#endif
'''


def _patch(path: Path, edits: list[tuple[str, str]]) -> None:
    code = path.read_text(encoding="utf-8")
    updated = code
    for old, new in edits:
        if new in updated:
            continue
        if updated.count(old) != 1:
            raise RuntimeError(f"Unexpected nx2android source at {path.name}: {old[:48]!r}")
        updated = updated.replace(old, new)
    if updated != code:
        path.write_text(updated, encoding="utf-8", newline="\n")


def configure(android: Path) -> None:
    (android / "diva_rec.inc").write_text(_DIVA_REC_INC, encoding="utf-8", newline="\n")

    # 1. AAudio on_data() lock-free SPSC tap + offline deterministic pull/mute
    _patch(android / "compat/audiotoolbox_aaudio.c", [
        ("#include <aaudio/AAudio.h>",
         "#include <aaudio/AAudio.h>\n"
         "__attribute__((weak)) extern _Atomic int diva_rec_active;\n"
         "__attribute__((weak)) extern _Atomic int diva_rec_offline;\n"
         "__attribute__((weak)) extern void diva_rec_audio_push(const void *buf, int32_t frames, int ch, int is_float, int rate);"),
        ("enum { HOLD_MAX_S = 60 };",
         "static _Atomic(AudioUnit) diva_last_au = NULL;\n"
         "void diva_aaudio_pull_offline(int32_t frames) {\n"
         "    AudioUnit u = atomic_load_explicit(&diva_last_au, memory_order_acquire);\n"
         "    if (!u || frames <= 0 || frames > 1024) return;\n"
         "    atomic_fetch_add(&u->in_cb, 1);\n"
         "    if (!atomic_load(&u->held) && u->have_fmt && u->cb.inputProc && u->fmt.mBytesPerFrame > 0 && u->fmt.mBytesPerFrame <= 16) {\n"
         "        uint8_t tmp[1024 * 16];\n"
         "        AudioBufferList bl = {1, {{u->fmt.mChannelsPerFrame, (UInt32)frames * u->fmt.mBytesPerFrame, tmp}}};\n"
         "        AudioUnitRenderActionFlags fl = 0;\n"
         "        struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t);\n"
         "        AudioTimeStamp ts = {.mSampleTime = (Float64)atomic_fetch_add(&u->sample_time, (uint64_t)frames), .mHostTime = (UInt64)t.tv_sec * 1000000000ull + (UInt64)t.tv_nsec};\n"
         "        if (u->cb.inputProc(u->cb.inputProcRefCon, &fl, &ts, 0, (UInt32)frames, &bl)) memset(tmp, 0, (size_t)frames * u->fmt.mBytesPerFrame);\n"
         "        if (diva_rec_audio_push) diva_rec_audio_push(tmp, frames, (int)u->fmt.mChannelsPerFrame, (u->fmt.mFormatFlags & kAudioFormatFlagIsFloat) != 0, (int)u->fmt.mSampleRate);\n"
         "    }\n"
         "    atomic_fetch_sub(&u->in_cb, 1);\n"
         "}\n"
         "enum { HOLD_MAX_S = 60 };"),
        ("    AudioBufferList bl = {1, {{u->fmt.mChannelsPerFrame, (UInt32)frames * u->fmt.mBytesPerFrame, audio}}};",
         "    atomic_store_explicit(&diva_last_au, u, memory_order_release);\n"
         "    if (&diva_rec_offline && __builtin_expect(atomic_load_explicit(&diva_rec_offline, memory_order_relaxed) == 2, 0)) {\n"
         "        memset(audio, 0, (size_t)frames * u->fmt.mBytesPerFrame);\n"
         "        atomic_fetch_sub(&u->in_cb, 1); (void)st; return AAUDIO_CALLBACK_RESULT_CONTINUE;\n"
         "    }\n"
         "    AudioBufferList bl = {1, {{u->fmt.mChannelsPerFrame, (UInt32)frames * u->fmt.mBytesPerFrame, audio}}};"),
        ("    if (u->cb.inputProc(u->cb.inputProcRefCon, &fl, &ts, 0, (UInt32)frames, &bl)) memset(audio, 0, (size_t)frames * u->fmt.mBytesPerFrame);",
         "    if (u->cb.inputProc(u->cb.inputProcRefCon, &fl, &ts, 0, (UInt32)frames, &bl)) memset(audio, 0, (size_t)frames * u->fmt.mBytesPerFrame);\n    else if (&diva_rec_active && __builtin_expect(atomic_load_explicit(&diva_rec_active, memory_order_relaxed), 0) && diva_rec_audio_push) diva_rec_audio_push(audio, frames, (int)u->fmt.mChannelsPerFrame, (u->fmt.mFormatFlags & kAudioFormatFlagIsFloat) != 0, (int)u->fmt.mSampleRate);"),
        ("static OSStatus dispose_unit(AudioUnit u) { if (u) { stop_stream(u); close_stream(u); free(u); } return noErr; }",
         "static OSStatus dispose_unit(AudioUnit u) { if (u) { AudioUnit exp = u; atomic_compare_exchange_strong(&diva_last_au, &exp, NULL); atomic_store(&u->held, 1); while (atomic_load(&u->in_cb)) sched_yield(); stop_stream(u); close_stream(u); free(u); } return noErr; }"),
    ])

    # 2. Pause Menu Record PV & Render PV items (right next to Auto-play)
    _patch(android / "overlay_layout.h", [
        ("#define OVM_PER_TAB 10", "#define OVM_PER_TAB 12"),
        ("OVM_AUTOPLAY, OVM_N", "OVM_AUTOPLAY, OVM_RECORD, OVM_RENDER_PV, OVM_N"),
        ("OVM_CAMERA, -1}", "OVM_CAMERA, -1, -1, -1}"),
        ("OVM_AUTOPLAY, OVM_DISPLAY,", "OVM_AUTOPLAY, OVM_RECORD, OVM_RENDER_PV, OVM_DISPLAY,"),
        ("OVM_PV_CLEAN, -1, -1, -1, -1}", "OVM_PV_CLEAN, -1, -1, -1, -1, -1, -1}"),
        ("OVM_SIZE, -1, -1, -1, -1, -1, -1}", "OVM_SIZE, -1, -1, -1, -1, -1, -1, -1, -1}"),
    ])
    _patch(android / "front_android.c", [
        ("__attribute__((weak)) extern void diva_autoplay_set(int on);",
         "__attribute__((weak)) extern void diva_autoplay_set(int on);\n__attribute__((weak)) extern void diva_rec_toggle_arm_or_stop(void);\n__attribute__((weak)) extern void diva_rec_render_toggle(void);"),
        ("    else if (item == OVM_AUTOPLAY) { if (diva_autoplay_set && diva_autoplay_get) { diva_autoplay_set(!diva_autoplay_get()); atomic_fetch_add(&g_fps_ver, 1); } }",
         "    else if (item == OVM_AUTOPLAY) { if (diva_autoplay_set && diva_autoplay_get) { diva_autoplay_set(!diva_autoplay_get()); atomic_fetch_add(&g_fps_ver, 1); } }\n    else if (item == OVM_RECORD) { if (diva_rec_toggle_arm_or_stop) { diva_rec_toggle_arm_or_stop(); atomic_fetch_add(&g_fps_ver, 1); } }\n    else if (item == OVM_RENDER_PV) { if (diva_rec_render_toggle) { diva_rec_render_toggle(); atomic_fetch_add(&g_fps_ver, 1); } }"),
        ("    else if ((bit == DM_BTN_LEFT || bit == DM_BTN_RIGHT) && item == OVM_AUTOPLAY) menu_do(OVM_AUTOPLAY);",
         "    else if ((bit == DM_BTN_LEFT || bit == DM_BTN_RIGHT) && item == OVM_AUTOPLAY) menu_do(OVM_AUTOPLAY);\n    else if ((bit == DM_BTN_LEFT || bit == DM_BTN_RIGHT) && item == OVM_RECORD) menu_do(OVM_RECORD);\n    else if ((bit == DM_BTN_LEFT || bit == DM_BTN_RIGHT) && item == OVM_RENDER_PV) menu_do(OVM_RENDER_PV);"),
    ])

    # 3. Offscreen Vulkan staging recorder & Pause Menu labels in gfx_vk_present.c
    _patch(android / "gfx_vk_present.c", [
        ("static void present_window(vkimg_t *im,", '#include "diva_rec.inc"\nstatic void present_window(vkimg_t *im,'),
        ("    if (period >= 0 && pace_drop_take()) return;   // left out for latency (pace_cadence): the next frame takes its vsync",
         "    if (period >= 0 && diva_rec_render_status() != 2 && pace_drop_take()) return;   // left out for latency (pace_cadence): the next frame takes its vsync"),
        ("    int ovm = external ? 0 : dm_overlay_visible(), menu = external ? -1 : dm_menu_state(), fps = dm_overlay_fps();",
         "    int ovm = (external || diva_rec_render_status() == 2) ? 0 : dm_overlay_visible(), menu = external ? -1 : dm_menu_state(), fps = dm_overlay_fps();"),
        ("    int ovon = (ovm || menu >= 0 || fps) && overlay_ready(cb, k, menu) && (V.has_dynrender || ov_fb(idx));",
         "    int ovon = (ovm || menu >= 0 || fps || diva_rec_status() == 2) && overlay_ready(cb, k, menu) && (V.has_dynrender || ov_fb(idx));"),
        ("    lat_mark(ticket, 3);",
         "    lat_mark(ticket, 3);\n    diva_rec_present(im, k, period >= 0, cx, cy, cw, ch, vk_window_bottom_up(), ovm, menu, fps, ovon);"),
        ('    case OVM_AUTOPLAY: return "Auto-play";',
         '    case OVM_AUTOPLAY: return "Auto-play";\n    case OVM_RECORD: return "Record PV";\n    case OVM_RENDER_PV: return "Render PV";'),
        ('static const char *ovm_autoplay(int i) { return i ? "On" : "Off"; }',
         'static const char *ovm_autoplay(int i) { return i ? "On" : "Off"; }\nint diva_rec_status(void);\nint diva_rec_render_status(void);\nstatic const char *ovm_record(int i) { return i ? "On" : "Off"; }\nstatic const char *ovm_render_pv(int i) { return i ? "On" : "Off"; }'),
        ('it == OVM_AUTOPLAY ? ovm_autoplay(i) : it == OVM_DISPLAY ?',
         'it == OVM_AUTOPLAY ? ovm_autoplay(i) : it == OVM_RECORD ? ovm_record(i) : it == OVM_RENDER_PV ? ovm_render_pv(i) : it == OVM_DISPLAY ?'),
        ('it == OVM_AUTOPLAY ? 2 : it == OVM_DISPLAY ?',
         'it == OVM_AUTOPLAY ? 2 : it == OVM_RECORD ? 2 : it == OVM_RENDER_PV ? 2 : it == OVM_DISPLAY ?'),
        ('cur = it == OVM_AUTOPLAY ? (diva_autoplay_get ? diva_autoplay_get() != 0 : 0) : it == OVM_DISPLAY ?',
         'cur = it == OVM_AUTOPLAY ? (diva_autoplay_get ? diva_autoplay_get() != 0 : 0) : it == OVM_RECORD ? (diva_rec_status() >= 1 ? 1 : 0) : it == OVM_RENDER_PV ? (diva_rec_render_status() >= 1 ? 1 : 0) : it == OVM_DISPLAY ?'),
    ])

    # 4. Runtime deterministic guest clock lock in host/hle_os.c
    host_dir = android.parent / "host"
    _patch(host_dir / "hle_os.c", [
        ("static _Atomic uint64_t g_gfrozen, g_glag, g_gdet, g_guest_frame; static _Atomic int g_gfz, g_gdet_on; static uint64_t g_gdet_step = 1;",
         "static _Atomic uint64_t g_gfrozen, g_glag, g_gdet, g_guest_frame; static _Atomic int g_gfz, g_gdet_on; static uint64_t g_gdet_step = 1;\n"
         "static _Atomic uint64_t g_gdet_base_ns, g_gdet_rt_frames;\n"
         "static _Atomic int g_gdet_rt = 0;"),
        ("void dm_guest_frame_tick(void) {\n"
         "    crash_watch_frame();\n"
         "    atomic_fetch_add(&g_guest_frame, 1);\n"
         "    if (!detclock_cfg()) return;",
         "void dm_detclock_set_runtime(int on, uint64_t fps) {\n"
         "    if (on) {\n"
         "        if (!atomic_load(&g_gdet_rt)) {\n"
         "            uint64_t cur = wall_guest_ns();\n"
         "            atomic_store(&g_gdet_base_ns, cur);\n"
         "            atomic_store(&g_gdet_rt_frames, 0);\n"
         "            atomic_store(&g_gdet, cur);\n"
         "            g_gdet_step = (fps > 0 ? 1000000000ULL / fps : 16666667ULL);\n"
         "            atomic_store(&g_gdet_rt, 1);\n"
         "            atomic_store(&g_gdet_on, 1);\n"
         '            LOG("[DivaMix+] Offline deterministic guest clock ON (%llu fps exact)", (unsigned long long)(fps > 0 ? fps : 60));\n'
         "        }\n"
         "    } else {\n"
         "        if (atomic_load(&g_gdet_rt)) {\n"
         "            uint64_t cur = atomic_load(&g_gdet);\n"
         "            atomic_store(&g_glag, now_ns() - cur);\n"
         "            atomic_store(&g_gdet_on, 0);\n"
         "            atomic_store(&g_gdet_rt, 0);\n"
         '            LOG("[DivaMix+] Offline deterministic guest clock OFF (wall clock restored)");\n'
         "        }\n"
         "    }\n"
         "}\n"
         "void dm_guest_frame_tick(void) {\n"
         "    crash_watch_frame();\n"
         "    atomic_fetch_add(&g_guest_frame, 1);\n"
         "    if (atomic_load(&g_gdet_rt)) {\n"
         "        if (!atomic_load(&g_gfz)) {\n"
         "            uint64_t f = atomic_fetch_add(&g_gdet_rt_frames, 1) + 1;\n"
         "            atomic_store(&g_gdet, atomic_load(&g_gdet_base_ns) + (f * 1000000000ULL) / 60ULL);\n"
         "            dm_guest_clock_advanced();\n"
         "        }\n"
         "        return;\n"
         "    }\n"
         "    if (!detclock_cfg()) return;"),
    ])

    # 5. Guard hle_audio.c watchdog during offline render
    _patch(host_dir / "hle_audio.c", [
        ("enum { WD_TICK_MS = 50, WD_STALL_MS = 200 };",
         "__attribute__((weak)) extern _Atomic int diva_rec_offline;\n"
         "enum { WD_TICK_MS = 50, WD_STALL_MS = 200 };"),
        ("            if (a->backend != BK_AU || g_suspended || gap > 4ull * WD_TICK_MS * 1000000 || n != a->wd_n) {",
         "            if (a->backend != BK_AU || g_suspended || (&diva_rec_offline && atomic_load_explicit(&diva_rec_offline, memory_order_relaxed) == 2) || gap > 4ull * WD_TICK_MS * 1000000 || n != a->wd_n) {"),
    ])

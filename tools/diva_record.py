"""Idempotent native Vulkan + AAudio PV auto-recorder patcher for nx2android."""

from pathlib import Path

_DIVA_REC_INC = r'''#ifndef DIVA_REC_INC_INCLUDED
#define DIVA_REC_INC_INCLUDED

#include <android/native_window.h>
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

#define REC_RING_FRAMES 65536u
#define REC_RING_MASK (REC_RING_FRAMES - 1u)
#define REC_SLOTS 3

_Atomic int diva_rec_active = 0;

static struct {
    _Atomic int armed;
    _Atomic int stopping;
    _Atomic int enc_ready;
    int res_h;
    int fps;
    int bitrate_mbps;
    int hevc;
    int mode; /* 0 = Clean PV, 1 = Gameplay */

    int enc_w, enc_h;
    uint64_t last_frame_ns;

    ANativeWindow *win;
    VkSurfaceKHR surf;
    VkSwapchainKHR swap;
    VkImage imgs[8];
    VkImageView views[8];
    uint32_t nimgs;
    VkFormat fmt;
    VkCommandPool cpool;
    VkCommandBuffer cbs[REC_SLOTS];
    VkSemaphore acq[REC_SLOTS];
    VkSemaphore done[REC_SLOTS];
    VkFence fence[REC_SLOTS];
    PFN_vkDestroySemaphore pfn_destroy_sem;
    PFN_vkDestroyCommandPool pfn_destroy_pool;
    PFN_vkGetFenceStatus pfn_fence_status;
    int slot;
    int vk_ready;

    pthread_t th;
    int th_started;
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
    .bitrate_mbps = 12,
    .hevc = 0,
    .mode = 0,
    .mu = PTHREAD_MUTEX_INITIALIZER,
};

static uint64_t diva_rec_now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
}

void diva_rec_audio_push(const void *buf, int32_t frames, int ch, int is_float, int rate) {
    (void)rate;
    if (__builtin_expect(!atomic_load_explicit(&diva_rec_active, memory_order_relaxed), 1)) return;
    if (!buf || frames <= 0 || ch <= 0) return;

    uint32_t head = atomic_load_explicit(&g_rec.r_head, memory_order_relaxed);
    uint32_t tail = atomic_load_explicit(&g_rec.r_tail, memory_order_acquire);
    uint32_t avail = REC_RING_FRAMES - (head - tail);
    uint32_t n = (uint32_t)frames;
    if (n > avail) n = avail;
    if (!n) return;

    if (is_float) {
        const float *f = (const float *)buf;
        for (uint32_t i = 0; i < n; i++) {
            float l = f[i * (uint32_t)ch];
            float r = ch > 1 ? f[i * (uint32_t)ch + 1u] : l;
            if (l > 1.0f) l = 1.0f; else if (l < -1.0f) l = -1.0f;
            if (r > 1.0f) r = 1.0f; else if (r < -1.0f) r = -1.0f;
            uint32_t idx = (head + i) & REC_RING_MASK;
            g_rec.ring[idx * 2u] = (int16_t)(l * 32767.0f);
            g_rec.ring[idx * 2u + 1u] = (int16_t)(r * 32767.0f);
        }
    } else {
        const int16_t *s = (const int16_t *)buf;
        for (uint32_t i = 0; i < n; i++) {
            int16_t l = s[i * (uint32_t)ch];
            int16_t r = ch > 1 ? s[i * (uint32_t)ch + 1u] : l;
            uint32_t idx = (head + i) & REC_RING_MASK;
            g_rec.ring[idx * 2u] = l;
            g_rec.ring[idx * 2u + 1u] = r;
        }
    }
    atomic_store_explicit(&g_rec.r_head, head + n, memory_order_release);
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

static void diva_rec_vk_destroy(void) {
    if (!g_rec.vk_ready && !g_rec.swap && !g_rec.surf) return;
    for (int i = 0; i < REC_SLOTS; i++) {
        if (g_rec.fence[i]) vkWaitForFences(V.dev, 1, &g_rec.fence[i], VK_TRUE, 200000000ULL);
    }
    for (uint32_t i = 0; i < g_rec.nimgs; i++) {
        if (g_rec.views[i]) { vkDestroyImageView(V.dev, g_rec.views[i], NULL); g_rec.views[i] = VK_NULL_HANDLE; }
    }
    g_rec.nimgs = 0;
    if (g_rec.swap) { vkDestroySwapchainKHR(V.dev, g_rec.swap, NULL); g_rec.swap = VK_NULL_HANDLE; }
    if (g_rec.surf) { vkDestroySurfaceKHR(V.inst, g_rec.surf, NULL); g_rec.surf = VK_NULL_HANDLE; }
    for (int i = 0; i < REC_SLOTS; i++) {
        if (g_rec.acq[i]) { if (g_rec.pfn_destroy_sem) g_rec.pfn_destroy_sem(V.dev, g_rec.acq[i], NULL); g_rec.acq[i] = VK_NULL_HANDLE; }
        if (g_rec.done[i]) { if (g_rec.pfn_destroy_sem) g_rec.pfn_destroy_sem(V.dev, g_rec.done[i], NULL); g_rec.done[i] = VK_NULL_HANDLE; }
        if (g_rec.fence[i]) { vkDestroyFence(V.dev, g_rec.fence[i], NULL); g_rec.fence[i] = VK_NULL_HANDLE; }
    }
    if (g_rec.cpool) { if (g_rec.pfn_destroy_pool) g_rec.pfn_destroy_pool(V.dev, g_rec.cpool, NULL); g_rec.cpool = VK_NULL_HANDLE; }
    g_rec.vk_ready = 0;
}

static int diva_rec_vk_init(void) {
    if (g_rec.vk_ready) return 1;
    ANativeWindow *win = g_rec.win;
    if (!win) return 0;

    VkAndroidSurfaceCreateInfoKHR si = {VK_STRUCTURE_TYPE_ANDROID_SURFACE_CREATE_INFO_KHR, NULL, 0, win};
    if (vkCreateAndroidSurfaceKHR(V.inst, &si, NULL, &g_rec.surf) != VK_SUCCESS) return 0;

    VkSurfaceCapabilitiesKHR caps;
    if (vkGetPhysicalDeviceSurfaceCapabilitiesKHR(V.pd, g_rec.surf, &caps) != VK_SUCCESS) { diva_rec_vk_destroy(); return 0; }
    uint32_t nf = 0;
    vkGetPhysicalDeviceSurfaceFormatsKHR(V.pd, g_rec.surf, &nf, NULL);
    VkSurfaceFormatKHR sf[32];
    if (nf > 32) nf = 32;
    if (nf) vkGetPhysicalDeviceSurfaceFormatsKHR(V.pd, g_rec.surf, &nf, sf);
    VkFormat fmt = VK_FORMAT_R8G8B8A8_UNORM;
    VkColorSpaceKHR cs = VK_COLOR_SPACE_SRGB_NONLINEAR_KHR;
    for (uint32_t i = 0; i < nf; i++) {
        if (sf[i].format == VK_FORMAT_R8G8B8A8_UNORM || sf[i].format == VK_FORMAT_B8G8R8A8_UNORM) {
            fmt = sf[i].format; cs = sf[i].colorSpace; break;
        }
    }
    g_rec.fmt = fmt;

    uint32_t nimg = caps.minImageCount < 3 ? 3 : caps.minImageCount;
    if (caps.maxImageCount && nimg > caps.maxImageCount) nimg = caps.maxImageCount;

    VkImageUsageFlags usage = VK_IMAGE_USAGE_TRANSFER_DST_BIT;
    if (g_rec.mode == 1 && V.has_dynrender && (caps.supportedUsageFlags & VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT))
        usage |= VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT;

    VkSwapchainCreateInfoKHR ci = {
        VK_STRUCTURE_TYPE_SWAPCHAIN_CREATE_INFO_KHR, NULL, 0, g_rec.surf, nimg, fmt, cs,
        {(uint32_t)g_rec.enc_w, (uint32_t)g_rec.enc_h}, 1, usage,
        VK_SHARING_MODE_EXCLUSIVE, 0, NULL, VK_SURFACE_TRANSFORM_IDENTITY_BIT_KHR,
        VK_COMPOSITE_ALPHA_OPAQUE_BIT_KHR, VK_PRESENT_MODE_FIFO_KHR, VK_TRUE, VK_NULL_HANDLE
    };
    if (vkCreateSwapchainKHR(V.dev, &ci, NULL, &g_rec.swap) != VK_SUCCESS) { diva_rec_vk_destroy(); return 0; }
    g_rec.nimgs = 8;
    vkGetSwapchainImagesKHR(V.dev, g_rec.swap, &g_rec.nimgs, g_rec.imgs);
    if (usage & VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT) {
        for (uint32_t i = 0; i < g_rec.nimgs; i++) {
            VkImageViewCreateInfo vi = {
                VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO, NULL, 0, g_rec.imgs[i],
                VK_IMAGE_VIEW_TYPE_2D, fmt, {0}, {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1}
            };
            if (vkCreateImageView(V.dev, &vi, NULL, &g_rec.views[i]) != VK_SUCCESS) { diva_rec_vk_destroy(); return 0; }
        }
    }
    VkCommandPoolCreateInfo pci = {VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO, NULL, VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT, V.qf};
    if (vkCreateCommandPool(V.dev, &pci, NULL, &g_rec.cpool) != VK_SUCCESS) { diva_rec_vk_destroy(); return 0; }
    VkCommandBufferAllocateInfo ai = {VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, NULL, g_rec.cpool, VK_COMMAND_BUFFER_LEVEL_PRIMARY, REC_SLOTS};
    if (vkAllocateCommandBuffers(V.dev, &ai, g_rec.cbs) != VK_SUCCESS) { diva_rec_vk_destroy(); return 0; }
    for (int i = 0; i < REC_SLOTS; i++) {
        VkSemaphoreCreateInfo smi = {VK_STRUCTURE_TYPE_SEMAPHORE_CREATE_INFO};
        VkFenceCreateInfo fci = {VK_STRUCTURE_TYPE_FENCE_CREATE_INFO, NULL, VK_FENCE_CREATE_SIGNALED_BIT};
        if (vkCreateSemaphore(V.dev, &smi, NULL, &g_rec.acq[i]) != VK_SUCCESS ||
            vkCreateSemaphore(V.dev, &smi, NULL, &g_rec.done[i]) != VK_SUCCESS ||
            vkCreateFence(V.dev, &fci, NULL, &g_rec.fence[i]) != VK_SUCCESS) {
            diva_rec_vk_destroy(); return 0;
        }
    }
    g_rec.pfn_destroy_sem = (PFN_vkDestroySemaphore)vkGetDeviceProcAddr(V.dev, "vkDestroySemaphore");
    g_rec.pfn_destroy_pool = (PFN_vkDestroyCommandPool)vkGetDeviceProcAddr(V.dev, "vkDestroyCommandPool");
    g_rec.pfn_fence_status = (PFN_vkGetFenceStatus)vkGetDeviceProcAddr(V.dev, "vkGetFenceStatus");
    g_rec.slot = 0;
    g_rec.vk_ready = 1;
    return 1;
}

static void *diva_rec_thread(void *arg) {
    (void)arg;
    int w = g_rec.enc_w, h = g_rec.enc_h, fps = g_rec.fps, mbps = g_rec.bitrate_mbps, hevc = g_rec.hevc;
    int fd = diva_rec_jni_open_fd();
    if (fd < 0) {
        VKLOG("[DivaMix+] PV recorder: MediaStore fd open failed");
        atomic_store(&diva_rec_active, 0);
        return NULL;
    }

    AMediaCodec *vcodec = NULL;
    if (hevc) {
        vcodec = AMediaCodec_createEncoderByType("video/hevc");
        if (vcodec) {
            AMediaFormat *vf = AMediaFormat_new();
            AMediaFormat_setString(vf, AMEDIAFORMAT_KEY_MIME, "video/hevc");
            AMediaFormat_setInt32(vf, AMEDIAFORMAT_KEY_WIDTH, w);
            AMediaFormat_setInt32(vf, AMEDIAFORMAT_KEY_HEIGHT, h);
            AMediaFormat_setInt32(vf, AMEDIAFORMAT_KEY_COLOR_FORMAT, 0x7F000789);
            AMediaFormat_setInt32(vf, AMEDIAFORMAT_KEY_BIT_RATE, mbps * 1000000);
            AMediaFormat_setInt32(vf, AMEDIAFORMAT_KEY_FRAME_RATE, fps);
            AMediaFormat_setInt32(vf, AMEDIAFORMAT_KEY_I_FRAME_INTERVAL, 1);
            if (AMediaCodec_configure(vcodec, vf, NULL, NULL, AMEDIACODEC_CONFIGURE_FLAG_ENCODE) != AMEDIA_OK) {
                AMediaCodec_delete(vcodec); vcodec = NULL;
            }
            AMediaFormat_delete(vf);
        }
    }
    if (!vcodec) {
        vcodec = AMediaCodec_createEncoderByType("video/avc");
        if (!vcodec) { close(fd); diva_rec_jni_finish(0); atomic_store(&diva_rec_active, 0); return NULL; }
        AMediaFormat *vf = AMediaFormat_new();
        AMediaFormat_setString(vf, AMEDIAFORMAT_KEY_MIME, "video/avc");
        AMediaFormat_setInt32(vf, AMEDIAFORMAT_KEY_WIDTH, w);
        AMediaFormat_setInt32(vf, AMEDIAFORMAT_KEY_HEIGHT, h);
        AMediaFormat_setInt32(vf, AMEDIAFORMAT_KEY_COLOR_FORMAT, 0x7F000789);
        AMediaFormat_setInt32(vf, AMEDIAFORMAT_KEY_BIT_RATE, mbps * 1000000);
        AMediaFormat_setInt32(vf, AMEDIAFORMAT_KEY_FRAME_RATE, fps);
        AMediaFormat_setInt32(vf, AMEDIAFORMAT_KEY_I_FRAME_INTERVAL, 1);
        if (AMediaCodec_configure(vcodec, vf, NULL, NULL, AMEDIACODEC_CONFIGURE_FLAG_ENCODE) != AMEDIA_OK) {
            AMediaFormat_delete(vf); AMediaCodec_delete(vcodec); close(fd); diva_rec_jni_finish(0); atomic_store(&diva_rec_active, 0); return NULL;
        }
        AMediaFormat_delete(vf);
    }

    ANativeWindow *win = NULL;
    if (AMediaCodec_createInputSurface(vcodec, &win) != AMEDIA_OK || !win) {
        AMediaCodec_delete(vcodec); close(fd); diva_rec_jni_finish(0); atomic_store(&diva_rec_active, 0); return NULL;
    }

    AMediaCodec *acodec = AMediaCodec_createEncoderByType("audio/mp4a-latm");
    if (!acodec) {
        ANativeWindow_release(win); AMediaCodec_delete(vcodec); close(fd); diva_rec_jni_finish(0); atomic_store(&diva_rec_active, 0); return NULL;
    }
    AMediaFormat *af = AMediaFormat_new();
    AMediaFormat_setString(af, AMEDIAFORMAT_KEY_MIME, "audio/mp4a-latm");
    AMediaFormat_setInt32(af, AMEDIAFORMAT_KEY_SAMPLE_RATE, 48000);
    AMediaFormat_setInt32(af, AMEDIAFORMAT_KEY_CHANNEL_COUNT, 2);
    AMediaFormat_setInt32(af, AMEDIAFORMAT_KEY_BIT_RATE, 192000);
    AMediaFormat_setInt32(af, AMEDIAFORMAT_KEY_AAC_PROFILE, 2);
    if (AMediaCodec_configure(acodec, af, NULL, NULL, AMEDIACODEC_CONFIGURE_FLAG_ENCODE) != AMEDIA_OK) {
        AMediaFormat_delete(af); AMediaCodec_delete(acodec); ANativeWindow_release(win); AMediaCodec_delete(vcodec); close(fd); diva_rec_jni_finish(0); atomic_store(&diva_rec_active, 0); return NULL;
    }
    AMediaFormat_delete(af);

    AMediaMuxer *muxer = AMediaMuxer_new(fd, AMEDIAMUXER_OUTPUT_FORMAT_MPEG_4);
    if (!muxer) {
        AMediaCodec_delete(acodec); ANativeWindow_release(win); AMediaCodec_delete(vcodec); close(fd); diva_rec_jni_finish(0); atomic_store(&diva_rec_active, 0); return NULL;
    }

    AMediaCodec_start(vcodec);
    AMediaCodec_start(acodec);

    g_rec.win = win;
    atomic_store_explicit(&g_rec.enc_ready, 1, memory_order_release);

    int vtrack = -1, atrack = -1, mux_started = 0;
    int veos = 0, aeos = 0, sent_eos = 0;
    uint64_t a_samples = 0, vframes = 0, eos_deadline = 0;
    AMediaCodecBufferInfo bi;

    while (!(veos && aeos)) {
        int stopping = atomic_load_explicit(&g_rec.stopping, memory_order_acquire);
        if (stopping && !sent_eos) {
            sent_eos = 1;
            AMediaCodec_signalEndOfInputStream(vcodec);
            eos_deadline = diva_rec_now_ns() + 2000000000ULL;
        }
        if (sent_eos && diva_rec_now_ns() > eos_deadline) break;

        /* Feed audio PCM from SPSC ring */
        uint32_t head = atomic_load_explicit(&g_rec.r_head, memory_order_acquire);
        uint32_t tail = atomic_load_explicit(&g_rec.r_tail, memory_order_relaxed);
        uint32_t avail = head - tail;
        if (avail >= 1024u || (sent_eos && avail > 0u)) {
            ssize_t idx = AMediaCodec_dequeueInputBuffer(acodec, 0);
            if (idx >= 0) {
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
                int64_t pts = (int64_t)(a_samples * 1000000ULL / 48000ULL);
                a_samples += nf;
                uint32_t flags = (sent_eos && (head - (tail + nf) == 0)) ? AMEDIACODEC_BUFFER_FLAG_END_OF_STREAM : 0;
                AMediaCodec_queueInputBuffer(acodec, (size_t)idx, 0, nf * 4u, (uint64_t)pts, flags);
            }
        } else if (sent_eos && avail == 0u) {
            ssize_t idx = AMediaCodec_dequeueInputBuffer(acodec, 0);
            if (idx >= 0) {
                int64_t pts = (int64_t)(a_samples * 1000000ULL / 48000ULL);
                AMediaCodec_queueInputBuffer(acodec, (size_t)idx, 0, 0, (uint64_t)pts, AMEDIACODEC_BUFFER_FLAG_END_OF_STREAM);
            }
        }

        /* Drain video */
        for (;;) {
            ssize_t oidx = AMediaCodec_dequeueOutputBuffer(vcodec, &bi, 2000);
            if (oidx == AMEDIACODEC_INFO_OUTPUT_FORMAT_CHANGED) {
                if (vtrack < 0) {
                    AMediaFormat *fmt = AMediaCodec_getOutputFormat(vcodec);
                    vtrack = (int)AMediaMuxer_addTrack(muxer, fmt);
                    AMediaFormat_delete(fmt);
                    if (vtrack >= 0 && atrack >= 0 && !mux_started) { AMediaMuxer_start(muxer); mux_started = 1; }
                }
            } else if (oidx >= 0) {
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
            ssize_t oidx = AMediaCodec_dequeueOutputBuffer(acodec, &bi, 0);
            if (oidx == AMEDIACODEC_INFO_OUTPUT_FORMAT_CHANGED) {
                if (atrack < 0) {
                    AMediaFormat *fmt = AMediaCodec_getOutputFormat(acodec);
                    atrack = (int)AMediaMuxer_addTrack(muxer, fmt);
                    AMediaFormat_delete(fmt);
                    if (vtrack >= 0 && atrack >= 0 && !mux_started) { AMediaMuxer_start(muxer); mux_started = 1; }
                }
            } else if (oidx >= 0) {
                size_t bsz = 0;
                uint8_t *buf = AMediaCodec_getOutputBuffer(acodec, (size_t)oidx, &bsz);
                if (mux_started && atrack >= 0 && bi.size > 0 && !(bi.flags & AMEDIACODEC_BUFFER_FLAG_CODEC_CONFIG)) {
                    AMediaMuxer_writeSampleData(muxer, (size_t)atrack, buf, &bi);
                }
                AMediaCodec_releaseOutputBuffer(acodec, (size_t)oidx, false);
                if (bi.flags & AMEDIACODEC_BUFFER_FLAG_END_OF_STREAM) { aeos = 1; break; }
            } else break;
        }
    }

    atomic_store_explicit(&g_rec.enc_ready, 0, memory_order_release);
    if (mux_started) AMediaMuxer_stop(muxer);
    AMediaMuxer_delete(muxer);
    close(fd);
    AMediaCodec_stop(vcodec); AMediaCodec_delete(vcodec);
    AMediaCodec_stop(acodec); AMediaCodec_delete(acodec);
    ANativeWindow_release(win);
    g_rec.win = NULL;

    int ok = (mux_started && vframes > 0);
    VKLOG("[DivaMix+] PV recording %s (%llu video frames)", ok ? "saved" : "discarded", (unsigned long long)vframes);
    diva_rec_jni_finish(ok);
    return NULL;
}

void diva_rec_start(void) {
    pthread_mutex_lock(&g_rec.mu);
    if (atomic_load(&diva_rec_active) || g_rec.th_started) { pthread_mutex_unlock(&g_rec.mu); return; }
    g_rec.enc_h = g_rec.res_h == 720 ? 720 : 1080;
    g_rec.enc_w = g_rec.enc_h == 720 ? 1280 : 1920;
    g_rec.last_frame_ns = 0;
    atomic_store(&g_rec.r_head, 0);
    atomic_store(&g_rec.r_tail, 0);
    atomic_store(&g_rec.stopping, 0);
    atomic_store(&g_rec.enc_ready, 0);
    atomic_store(&diva_rec_active, 1);
    if (pthread_create(&g_rec.th, NULL, diva_rec_thread, NULL) == 0) {
        g_rec.th_started = 1;
        VKLOG("[DivaMix+] PV recording started (%dx%d @ %dfps, %dMbps, %s, %s)",
              g_rec.enc_w, g_rec.enc_h, g_rec.fps, g_rec.bitrate_mbps,
              g_rec.hevc ? "HEVC" : "H.264", g_rec.mode ? "Gameplay" : "Clean PV");
    } else {
        atomic_store(&diva_rec_active, 0);
    }
    pthread_mutex_unlock(&g_rec.mu);
}

void diva_rec_stop(void) {
    pthread_mutex_lock(&g_rec.mu);
    if (!g_rec.th_started) { atomic_store(&diva_rec_active, 0); pthread_mutex_unlock(&g_rec.mu); return; }
    atomic_store_explicit(&diva_rec_active, 0, memory_order_release);
    atomic_store_explicit(&g_rec.stopping, 1, memory_order_release);
    pthread_t th = g_rec.th;
    g_rec.th_started = 0;
    pthread_mutex_unlock(&g_rec.mu);

    diva_rec_vk_destroy();
    pthread_join(th, NULL);
}

int diva_rec_status(void) {
    if (atomic_load_explicit(&diva_rec_active, memory_order_relaxed)) return 2;
    if (atomic_load_explicit(&g_rec.armed, memory_order_relaxed)) return 1;
    return 0;
}

void diva_rec_toggle_arm_or_stop(void) {
    int st = diva_rec_status();
    if (st == 2) diva_rec_stop();
    else {
        int a = !atomic_load(&g_rec.armed);
        atomic_store(&g_rec.armed, a);
        VKLOG("[DivaMix+] Auto-record PV %s (pause menu)", a ? "armed" : "off");
    }
}

void diva_rec_on_round(int active) {
    if (active) {
        if (atomic_load_explicit(&g_rec.armed, memory_order_relaxed) && !atomic_load_explicit(&diva_rec_active, memory_order_relaxed))
            diva_rec_start();
    } else {
        if (atomic_load_explicit(&diva_rec_active, memory_order_relaxed))
            diva_rec_stop();
    }
}

static void diva_rec_present(VkImage src_img, int cx, int cy, int cw, int ch, int bottom_up, int ovm, int menu, int fps, int ovon) {
    if (__builtin_expect(!atomic_load_explicit(&diva_rec_active, memory_order_relaxed), 1)) return;
    if (!atomic_load_explicit(&g_rec.enc_ready, memory_order_acquire)) return;
    if (!diva_rec_vk_init()) return;

    uint64_t now = diva_rec_now_ns();
    if (g_rec.fps == 30 && g_rec.last_frame_ns && (now - g_rec.last_frame_ns) < 30000000ULL) return;

    int slot = g_rec.slot;
    if (g_rec.pfn_fence_status && g_rec.pfn_fence_status(V.dev, g_rec.fence[slot]) != VK_SUCCESS) return; /* non-blocking: skip if busy */

    uint32_t ridx = 0;
    VkResult ar = vkAcquireNextImageKHR(V.dev, g_rec.swap, 0, g_rec.acq[slot], VK_NULL_HANDLE, &ridx);
    if (ar != VK_SUCCESS && ar != VK_SUBOPTIMAL_KHR) return;

    g_rec.last_frame_ns = now;
    g_rec.slot = (slot + 1) % REC_SLOTS;
    vkResetFences(V.dev, 1, &g_rec.fence[slot]);

    VkCommandBuffer rcb = g_rec.cbs[slot];
    VkCommandBufferBeginInfo bi = {VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO, NULL, VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT};
    vkBeginCommandBuffer(rcb, &bi);

    VkImage tgt = g_rec.imgs[ridx];
    barrier(rcb, tgt, VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL);
    VkImageBlit b = {
        {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {{cx, cy, 0}, {cx + cw, cy + ch, 1}},
        {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {{0, 0, 0}, {g_rec.enc_w, g_rec.enc_h, 1}}
    };
    if (bottom_up) { b.srcOffsets[0].y = cy + ch; b.srcOffsets[1].y = cy; }
    vkCmdBlitImage(rcb, src_img, VK_IMAGE_LAYOUT_GENERAL, tgt, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1, &b, VK_FILTER_LINEAR);

    VkImageLayout lay = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;
    if (g_rec.mode == 1 && V.has_dynrender && ovon && g_rec.views[ridx]) {
        barrier(rcb, tgt, lay, VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL);
        lay = VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL;
        VkRenderingAttachmentInfo ca = {
            VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO, NULL, g_rec.views[ridx], lay, 0, NULL,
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
    barrier(rcb, tgt, lay, VK_IMAGE_LAYOUT_PRESENT_SRC_KHR);
    vkEndCommandBuffer(rcb);

    VkPipelineStageFlags ws = VK_PIPELINE_STAGE_ALL_COMMANDS_BIT;
    VkSubmitInfo si = {VK_STRUCTURE_TYPE_SUBMIT_INFO, NULL, 1, &g_rec.acq[slot], &ws, 1, &rcb, 1, &g_rec.done[slot]};
    extern pthread_mutex_t g_vk_queue_mu;
    pthread_mutex_lock(&g_vk_queue_mu);
    if (vkQueueSubmit(V.q, 1, &si, g_rec.fence[slot]) == VK_SUCCESS) {
        VkPresentInfoKHR pi = {VK_STRUCTURE_TYPE_PRESENT_INFO_KHR, NULL, 1, &g_rec.done[slot], 1, &g_rec.swap, &ridx, NULL};
        vkQueuePresentKHR(V.q, &pi);
    }
    pthread_mutex_unlock(&g_vk_queue_mu);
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
    g_rec.bitrate_mbps = (bitrateMbps == 8 || bitrateMbps == 16 || bitrateMbps == 24) ? bitrateMbps : 12;
    g_rec.hevc = hevc ? 1 : 0;
    g_rec.mode = mode ? 1 : 0;
}

JNIEXPORT void JNICALL Java_org_megamix_launcher_PvRecorder_nativeRecSetArmed(JNIEnv *env, jclass cls, jboolean armed) {
    (void)env; (void)cls;
    atomic_store_explicit(&g_rec.armed, armed ? 1 : 0, memory_order_relaxed);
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

    # 1. AAudio on_data() lock-free SPSC tap
    _patch(android / "compat/audiotoolbox_aaudio.c", [
        ("#include <aaudio/AAudio.h>",
         "#include <aaudio/AAudio.h>\n__attribute__((weak)) extern _Atomic int diva_rec_active;\n__attribute__((weak)) extern void diva_rec_audio_push(const void *buf, int32_t frames, int ch, int is_float, int rate);"),
        ("    if (u->cb.inputProc(u->cb.inputProcRefCon, &fl, &ts, 0, (UInt32)frames, &bl)) memset(audio, 0, (size_t)frames * u->fmt.mBytesPerFrame);",
         "    if (u->cb.inputProc(u->cb.inputProcRefCon, &fl, &ts, 0, (UInt32)frames, &bl)) memset(audio, 0, (size_t)frames * u->fmt.mBytesPerFrame);\n    else if (&diva_rec_active && __builtin_expect(atomic_load_explicit(&diva_rec_active, memory_order_relaxed), 0) && diva_rec_audio_push) diva_rec_audio_push(audio, frames, (int)u->fmt.mChannelsPerFrame, (u->fmt.mFormatFlags & kAudioFormatFlagIsFloat) != 0, (int)u->fmt.mSampleRate);"),
    ])

    # 2. Pause Menu Record PV item (right next to Auto-play)
    _patch(android / "overlay_layout.h", [
        ("#define OVM_PER_TAB 10", "#define OVM_PER_TAB 11"),
        ("OVM_AUTOPLAY, OVM_N", "OVM_AUTOPLAY, OVM_RECORD, OVM_N"),
        ("OVM_CAMERA, -1}", "OVM_CAMERA, -1, -1}"),
        ("OVM_AUTOPLAY, OVM_DISPLAY,", "OVM_AUTOPLAY, OVM_RECORD, OVM_DISPLAY,"),
        ("OVM_PV_CLEAN, -1, -1, -1, -1}", "OVM_PV_CLEAN, -1, -1, -1, -1, -1}"),
        ("OVM_SIZE, -1, -1, -1, -1, -1, -1}", "OVM_SIZE, -1, -1, -1, -1, -1, -1, -1}"),
    ])
    _patch(android / "front_android.c", [
        ("__attribute__((weak)) extern void diva_autoplay_set(int on);",
         "__attribute__((weak)) extern void diva_autoplay_set(int on);\n__attribute__((weak)) extern void diva_rec_toggle_arm_or_stop(void);"),
        ("    else if (item == OVM_AUTOPLAY) { if (diva_autoplay_set && diva_autoplay_get) { diva_autoplay_set(!diva_autoplay_get()); atomic_fetch_add(&g_fps_ver, 1); } }",
         "    else if (item == OVM_AUTOPLAY) { if (diva_autoplay_set && diva_autoplay_get) { diva_autoplay_set(!diva_autoplay_get()); atomic_fetch_add(&g_fps_ver, 1); } }\n    else if (item == OVM_RECORD) { if (diva_rec_toggle_arm_or_stop) { diva_rec_toggle_arm_or_stop(); atomic_fetch_add(&g_fps_ver, 1); } }"),
        ("    else if ((bit == DM_BTN_LEFT || bit == DM_BTN_RIGHT) && item == OVM_AUTOPLAY) menu_do(OVM_AUTOPLAY);",
         "    else if ((bit == DM_BTN_LEFT || bit == DM_BTN_RIGHT) && item == OVM_AUTOPLAY) menu_do(OVM_AUTOPLAY);\n    else if ((bit == DM_BTN_LEFT || bit == DM_BTN_RIGHT) && item == OVM_RECORD) menu_do(OVM_RECORD);"),
    ])

    # 3. Vulkan encoder swapchain & Pause Menu labels in gfx_vk_present.c
    _patch(android / "gfx_vk_present.c", [
        ("static void present_window(vkimg_t *im,", '#include "diva_rec.inc"\nstatic void present_window(vkimg_t *im,'),
        ("    lat_mark(ticket, 3);",
         "    lat_mark(ticket, 3);\n    diva_rec_present(im->img, cx, cy, cw, ch, vk_window_bottom_up(), ovm, menu, fps, ovon);"),
        ('    case OVM_AUTOPLAY: return "Auto-play";',
         '    case OVM_AUTOPLAY: return "Auto-play";\n    case OVM_RECORD: return "Record PV";'),
        ('static const char *ovm_autoplay(int i) { return i ? "On" : "Off"; }',
         'static const char *ovm_autoplay(int i) { return i ? "On" : "Off"; }\nint diva_rec_status(void);\nstatic const char *ovm_record(int i) { return i == 2 ? "Recording" : i == 1 ? "On" : "Off"; }'),
        ('it == OVM_AUTOPLAY ? ovm_autoplay(i) : it == OVM_DISPLAY ?',
         'it == OVM_AUTOPLAY ? ovm_autoplay(i) : it == OVM_RECORD ? ovm_record(i) : it == OVM_DISPLAY ?'),
        ('it == OVM_AUTOPLAY ? 2 : it == OVM_DISPLAY ?',
         'it == OVM_AUTOPLAY ? 2 : it == OVM_RECORD ? 3 : it == OVM_DISPLAY ?'),
        ('cur = it == OVM_AUTOPLAY ? (diva_autoplay_get ? diva_autoplay_get() != 0 : 0) : it == OVM_DISPLAY ?',
         'cur = it == OVM_AUTOPLAY ? (diva_autoplay_get ? diva_autoplay_get() != 0 : 0) : it == OVM_RECORD ? diva_rec_status() : it == OVM_DISPLAY ?'),
    ])

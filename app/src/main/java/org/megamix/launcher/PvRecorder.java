package org.megamix.launcher;

import android.content.*;
import android.net.Uri;
import android.os.*;
import android.provider.MediaStore;
import android.system.Os;
import android.widget.Toast;
import java.text.SimpleDateFormat;
import java.util.*;
import org.json.JSONObject;

public final class PvRecorder {
    private static volatile Context appCtx;
    private static volatile Uri pendingUri;

    static native void nativeRecSetConfig(int resH, int fps, int bitrateMbps, int hevc, int mode);
    static native void nativeRecSetArmed(boolean armed);
    static native void nativeRecStop();
    static native int nativeRecStatus();

    static void init(Context c) {
        if (c != null) appCtx = c.getApplicationContext();
    }

    static void applyConfig(Context c, JSONObject s) {
        init(c);
        int mode = s.optInt("recMode", 0) == 1 ? 1 : 0;
        int resH = s.optInt("recRes", 1080) == 720 ? 720 : 1080;
        int fps = s.optInt("recFps", 60) == 30 ? 30 : 60;
        int br = s.optInt("recBitrate", 16);
        if (br != 8 && br != 12 && br != 16 && br != 24 && br != 32) br = 16;
        int hevc = s.optInt("recCodec", 0) == 1 ? 1 : 0;
        boolean armed = s.optInt("recAuto", 0) == 1;
        int offRes = s.optInt("recOfflineRes", 1080);
        if (offRes != 720 && offRes != 1080 && offRes != 1440) offRes = 1080;
        int offBr = s.optInt("recOfflineBitrate", 30);
        if (offBr < 10 || offBr > 50) offBr = 30;
        try {
            Os.setenv("DIVAMIX_REC_OFFLINE_H", Integer.toString(offRes), true);
            Os.setenv("DIVAMIX_REC_OFFLINE_MBPS", Integer.toString(offBr), true);
        } catch (Throwable ignored) {}
        try {
            nativeRecSetConfig(resH, fps, br, hevc, mode);
            nativeRecSetArmed(armed);
        } catch (UnsatisfiedLinkError ignored) {}
    }

    @SuppressWarnings("unused")
    public static int openOutputFd() {
        Context c = appCtx;
        if (c == null) return -1;
        try {
            String ts = new SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(new Date());
            ContentValues cv = new ContentValues();
            cv.put(MediaStore.Video.Media.DISPLAY_NAME, "DivaMix_" + ts + ".mp4");
            cv.put(MediaStore.Video.Media.MIME_TYPE, "video/mp4");
            cv.put(MediaStore.Video.Media.RELATIVE_PATH, "Movies/DivaMix+");
            cv.put(MediaStore.Video.Media.IS_PENDING, 1);
            ContentResolver cr = c.getContentResolver();
            Uri uri = cr.insert(MediaStore.Video.Media.EXTERNAL_CONTENT_URI, cv);
            if (uri == null) return -1;
            ParcelFileDescriptor pfd = cr.openFileDescriptor(uri, "w");
            if (pfd == null) {
                cr.delete(uri, null, null);
                return -1;
            }
            pendingUri = uri;
            return pfd.detachFd();
        } catch (Throwable t) {
            return -1;
        }
    }

    @SuppressWarnings("unused")
    public static void finishOutput(boolean ok) {
        Context c = appCtx;
        Uri uri = pendingUri;
        pendingUri = null;
        if (c == null || uri == null) return;
        try {
            ContentResolver cr = c.getContentResolver();
            if (ok) {
                ContentValues cv = new ContentValues();
                cv.put(MediaStore.Video.Media.IS_PENDING, 0);
                cr.update(uri, cv, null, null);
                new Handler(Looper.getMainLooper()).post(() ->
                    Toast.makeText(c, "Saved PV recording to Movies/DivaMix+/", Toast.LENGTH_SHORT).show());
            } else {
                cr.delete(uri, null, null);
                new Handler(Looper.getMainLooper()).post(() ->
                    Toast.makeText(c, "PV recording failed (no frames saved)", Toast.LENGTH_SHORT).show());
            }
        } catch (Throwable ignored) {}
    }
}

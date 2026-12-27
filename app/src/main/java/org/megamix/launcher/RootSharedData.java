package org.megamix.launcher;

import android.content.*;
import org.json.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;

/** Opt-in root bind-mount sharing of original xyz.divamix.meow pack-<uuid> data for side-by-side installs. */
final class RootSharedData {
    static final String UPSTREAM_PKG = "xyz.divamix.meow";
    private static final String PREF_ENABLED = "rootSharedGameData";
    private static final String PREF_PACK = "rootSharedPack";

    static boolean isSideBySide(Context c) {
        if (c == null) return false;
        String pkg = c.getPackageName();
        return pkg != null && !UPSTREAM_PKG.equals(pkg) && pkg.matches("[a-zA-Z0-9_.]+");
    }

    static boolean isValidPackName(String name) {
        return name != null && name.matches("^pack-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$");
    }

    private static String srcPackPath(String pack) {
        return "/data/media/0/Android/data/" + UPSTREAM_PKG + "/files/" + pack;
    }

    private static String dstPackPath(String pkg, String pack) {
        return "/data/media/0/Android/data/" + pkg + "/files/" + pack;
    }

    private static boolean isMountedInProc(String targetPath) {
        try (BufferedReader r = new BufferedReader(new FileReader("/proc/mounts"))) {
            String line;
            while ((line = r.readLine()) != null) {
                String[] cols = line.split(" ");
                if (cols.length >= 2 && cols[1].equals(targetPath)) return true;
            }
        } catch (IOException ignored) {}
        return false;
    }

    private static final class SuResult {
        final int code;
        final String out;
        SuResult(int code, String out) { this.code = code; this.out = out; }
    }

    private static SuResult runSu(String script) throws IOException {
        String[][] attempts = {
            {"su", "--mount-master", "-c", script},
            {"su", "-mm", "-c", script},
            {"su", "-c", script}
        };
        IOException lastErr = null;
        for (String[] cmd : attempts) {
            try {
                Process p = new ProcessBuilder(cmd).redirectErrorStream(true).start();
                StringBuilder sb = new StringBuilder();
                try (BufferedReader br = new BufferedReader(new InputStreamReader(p.getInputStream(), StandardCharsets.UTF_8))) {
                    String line;
                    while ((line = br.readLine()) != null) {
                        if (sb.length() > 0) sb.append('\n');
                        sb.append(line);
                    }
                }
                int code = p.waitFor();
                String out = sb.toString().trim();
                if (code == 0) return new SuResult(0, out);
                if (!out.contains("unrecognized") && !out.contains("Unknown") && !out.contains("invalid option")) {
                    return new SuResult(code, out);
                }
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                throw new IOException("Root command interrupted.", e);
            } catch (IOException e) {
                lastErr = e;
            }
        }
        throw lastErr != null ? lastErr : new IOException("Root (su) is unavailable on this device.");
    }

    static JSONObject status(Context c) {
        JSONObject out = new JSONObject();
        try {
            boolean supported = isSideBySide(c);
            SharedPreferences prefs = c.getSharedPreferences("library", 0);
            boolean enabled = supported && prefs.getBoolean(PREF_ENABLED, false);
            String pack = enabled ? prefs.getString(PREF_PACK, "") : "";
            boolean valid = isValidPackName(pack);
            boolean mounted = valid && isMountedInProc(dstPackPath(c.getPackageName(), pack));
            out.put("supported", supported);
            out.put("linked", enabled && valid);
            out.put("pack", valid ? pack : "");
            out.put("mounted", mounted);
        } catch (JSONException ignored) {}
        return out;
    }

    static synchronized String linkOriginal(Context c) {
        if (!isSideBySide(c)) return "Only available on side-by-side installs.";
        String pkg = c.getPackageName();
        try {
            String findCmd =
                "for d in /data/media/0/Android/data/" + UPSTREAM_PKG + "/files/pack-*; do " +
                "[ -d \"$d\" ] || continue; " +
                "if [ -f \"$d/game.nsp\" ] || [ -d \"$d/romfs\" ] || [ -d \"$d/rom_switch\" ]; then " +
                "basename \"$d\"; break; fi; done";
            SuResult found = runSu(findCmd);
            if (found.code != 0 || found.out.isEmpty()) {
                return "No prepared pack folder found in original DivaMix+ (" + UPSTREAM_PKG + ").";
            }
            String pack = found.out.split("\\r?\\n")[0].trim();
            if (!isValidPackName(pack)) {
                return "Invalid pack folder name in original DivaMix+.";
            }
            String src = srcPackPath(pack);
            String dst = dstPackPath(pkg, pack);
            String checkAndMount =
                "if grep -qs ' " + dst + " ' /proc/mounts; then echo ALREADY; exit 0; fi; " +
                "if [ -d '" + dst + "' ] && [ -n \"$(ls -A '" + dst + "' 2>/dev/null)\" ]; then echo NONEMPTY; exit 2; fi; " +
                "mkdir -p '" + dst + "' && mount -o bind '" + src + "' '" + dst + "' && echo MOUNTED";
            SuResult res = runSu(checkAndMount);
            if (res.code == 2 || res.out.contains("NONEMPTY")) {
                return "Local pack folder already exists and is not empty.";
            }
            if (res.code != 0) {
                return res.out.isEmpty() ? "Root bind-mount failed." : res.out;
            }
            c.getSharedPreferences("library", 0).edit()
                .putBoolean(PREF_ENABLED, true)
                .putString(PREF_PACK, pack)
                .putString("preparedDir", pack)
                .apply();
            PlaytestLog.event(c, "RootSharedData linked " + pack + " from " + UPSTREAM_PKG);
            return "";
        } catch (IOException e) {
            return e.getMessage() != null && !e.getMessage().isEmpty() ? e.getMessage() : "Root access failed.";
        }
    }

    static synchronized void ensureMounted(Context c) {
        if (!isSideBySide(c)) return;
        SharedPreferences prefs = c.getSharedPreferences("library", 0);
        if (!prefs.getBoolean(PREF_ENABLED, false)) return;
        String pack = prefs.getString(PREF_PACK, "");
        if (!isValidPackName(pack)) return;
        String dst = dstPackPath(c.getPackageName(), pack);
        if (isMountedInProc(dst)) return;
        String src = srcPackPath(pack);
        try {
            String cmd =
                "[ -d '" + src + "' ] || exit 3; " +
                "if [ -d '" + dst + "' ] && [ -n \"$(ls -A '" + dst + "' 2>/dev/null)\" ]; then exit 2; fi; " +
                "mkdir -p '" + dst + "' && mount -o bind '" + src + "' '" + dst + "'";
            SuResult res = runSu(cmd);
            if (res.code == 0) {
                PlaytestLog.event(c, "RootSharedData re-mounted " + pack);
            } else {
                PlaytestLog.event(c, "RootSharedData re-mount skipped (code " + res.code + ")");
            }
        } catch (IOException e) {
            PlaytestLog.event(c, "RootSharedData re-mount failed: " + e.getMessage());
        }
    }

    static synchronized String unlinkOriginal(Context c) {
        if (!isSideBySide(c)) return "Only available on side-by-side installs.";
        SharedPreferences prefs = c.getSharedPreferences("library", 0);
        String pack = prefs.getString(PREF_PACK, "");
        prefs.edit().remove(PREF_ENABLED).remove(PREF_PACK).apply();
        if (!isValidPackName(pack)) return "";
        String dst = dstPackPath(c.getPackageName(), pack);
        try {
            // Strictly rmdir ONLY (never rm -rf) so original 39 GB data can never be deleted.
            String cmd =
                "if grep -qs ' " + dst + " ' /proc/mounts; then umount -l '" + dst + "'; fi; " +
                "if grep -qs ' " + dst + " ' /proc/mounts; then echo STILL_MOUNTED; exit 2; fi; " +
                "if [ -d '" + dst + "' ]; then rmdir '" + dst + "' 2>/dev/null || true; fi";
            SuResult res = runSu(cmd);
            if (res.code != 0 || res.out.contains("STILL_MOUNTED")) {
                return "Could not unmount shared pack folder.";
            }
            PlaytestLog.event(c, "RootSharedData unlinked " + pack);
            return "";
        } catch (IOException e) {
            return e.getMessage() != null && !e.getMessage().isEmpty() ? e.getMessage() : "Root unmount failed.";
        }
    }
}

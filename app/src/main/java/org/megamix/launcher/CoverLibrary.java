package org.megamix.launcher;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.regex.*;

/** Merge another_song (cover/vocal) entries across pv_db.txt, dlc*_pv_db.txt,
 * and mod_pv_db.txt layers into the disposable overlay directory. */
final class CoverLibrary {
    private static final Pattern ANOTHER = Pattern.compile("^pv_(\\d+)\\.another_song\\.(\\d+)\\.([^=]+)=(.*)$");
    private static final Pattern ANOTHER_LEN = Pattern.compile("^pv_(\\d+)\\.another_song\\.length=(\\d+)$");
    private static final Pattern PV_ID = Pattern.compile("(?m)^pv_(\\d+)\\.");

    private CoverLibrary() {}

    static boolean build(File gameRoot, File overlay, List<File> layers) throws IOException {
        if (layers == null || layers.isEmpty()) return false;
        File rom = new File(gameRoot, "RomFS");
        if (!rom.isDirectory() && new File(gameRoot, "rom_switch").isDirectory()) rom = gameRoot;
        boolean changed = false;

        // Collect all mod_pv_db.txt files (lowest to highest priority).
        List<String> modPvDbs = new ArrayList<>();
        for (int i = layers.size() - 1; i >= 0; i--) {
            File f = ModuleLibrary.findFile(layers.get(i), "rom/mod_pv_db.txt");
            if (f != null) modPvDbs.add(SongLibrary.read(f));
        }

        // 1. Main pv_db.txt
        File overlayPv = new File(overlay, "rom_switch/rom/pv_db.txt");
        File basePv = overlayPv.isFile() ? overlayPv : ModuleLibrary.findFile(rom, "rom_switch/rom/pv_db.txt");
        if (basePv != null) {
            List<File> layerPvs = new ArrayList<>();
            for (int i = layers.size() - 1; i >= 0; i--) {
                File f = ModuleLibrary.findFile(layers.get(i), "rom_switch/rom/pv_db.txt");
                if (f == null) f = ModuleLibrary.findFile(layers.get(i), "rom/pv_db.txt");
                if (f != null) layerPvs.add(f);
            }
            if (layerPvs.size() >= 2 || (!modPvDbs.isEmpty() && (!layerPvs.isEmpty() || basePv != null))) {
                List<String> sources = new ArrayList<>();
                sources.add(SongLibrary.read(basePv));
                for (File f : layerPvs) sources.add(SongLibrary.read(f));
                sources.addAll(modPvDbs);
                String merged = mergeAnotherSongs(sources, true);
                if (merged != null) {
                    SongLibrary.write(overlayPv, merged.getBytes(StandardCharsets.UTF_8));
                    changed = true;
                }
            }
        }

        // 2. DLC dlc*_pv_db.txt
        Set<String> dlcNames = new LinkedHashSet<>();
        for (File layer : layers) {
            collectDlcNames(findDir(layer, "rom"), dlcNames);
            collectDlcNames(findDir(layer, "rom_switch/rom"), dlcNames);
        }
        for (String dlcName : dlcNames) {
            List<File> layerDlcs = new ArrayList<>();
            for (int i = layers.size() - 1; i >= 0; i--) {
                File f = ModuleLibrary.findFile(layers.get(i), "rom/" + dlcName);
                if (f == null) f = ModuleLibrary.findFile(layers.get(i), "rom_switch/rom/" + dlcName);
                if (f != null) layerDlcs.add(f);
            }
            if (layerDlcs.size() < 2 && (layerDlcs.isEmpty() || modPvDbs.isEmpty())) continue;

            List<String> sources = new ArrayList<>();
            File stockDlc = findStockDlc(gameRoot, rom, dlcName);
            if (stockDlc != null) sources.add(SongLibrary.read(stockDlc));
            for (File f : layerDlcs) sources.add(SongLibrary.read(f));
            sources.addAll(modPvDbs);
            String merged = mergeAnotherSongs(sources, false);
            if (merged != null) {
                byte[] outBytes = merged.getBytes(StandardCharsets.UTF_8);
                SongLibrary.write(new File(overlay, "rom/" + dlcName), outBytes);
                changed = true;
            }
        }
        return changed;
    }

    private static File findDir(File root, String relPath) {
        if (root == null || !root.isDirectory()) return null;
        File exact = new File(root, relPath);
        if (exact.isDirectory()) return exact;
        File cur = root;
        for (String seg : relPath.split("/")) {
            if (seg.isEmpty() || ".".equals(seg)) continue;
            File next = new File(cur, seg);
            if (!next.isDirectory()) {
                File[] children = cur.listFiles();
                if (children == null) return null;
                File match = null;
                for (File c : children) {
                    if (c.isDirectory() && c.getName().equalsIgnoreCase(seg)) { match = c; break; }
                }
                if (match == null) return null;
                next = match;
            }
            cur = next;
        }
        return cur.isDirectory() ? cur : null;
    }

    private static File findStockDlc(File gameRoot, File rom, String dlcName) {
        File f = ModuleLibrary.findFile(rom, "rom/" + dlcName);
        if (f != null) return f;
        File aoc = new File(gameRoot, "aoc");
        File[] children = aoc.listFiles();
        if (children != null) {
            for (File child : children) {
                File cand = ModuleLibrary.findFile(child, "rom/" + dlcName);
                if (cand != null) return cand;
            }
        }
        return null;
    }

    private static void collectDlcNames(File dir, Set<String> out) {
        if (dir == null || !dir.isDirectory()) return;
        File[] files = dir.listFiles();
        if (files == null) return;
        for (File f : files) {
            if (!f.isFile()) continue;
            String low = f.getName().toLowerCase(Locale.ROOT);
            if (low.startsWith("dlc") && low.endsWith("_pv_db.txt")) out.add(low);
        }
    }

    /** Merge another_song entries across ordered sources (lowest -> highest priority).
     * Returns null if no PV had multiple sources or no another_song additions occurred. */
    static String mergeAnotherSongs(List<String> sources, boolean allowNewFromBaseOnly) {
        if (sources.isEmpty()) return null;
        String baseText = sources.get(0);
        Set<String> basePvs = new HashSet<>();
        Matcher bm = PV_ID.matcher(baseText);
        while (bm.find()) basePvs.add(bm.group(1));
        if (basePvs.isEmpty()) return null;

        // Track another_song entries per PV ID: pvIdStr -> (identityKey -> fields)
        Map<String, LinkedHashMap<String, LinkedHashMap<String, String>>> mergedByPv = new LinkedHashMap<>();
        Map<String, Integer> touchCount = new HashMap<>();

        for (int si = 0; si < sources.size(); si++) {
            String text = sources.get(si);
            Map<String, Map<Integer, LinkedHashMap<String, String>>> fileEntries = new LinkedHashMap<>();
            for (String raw : text.split("\\r?\\n")) {
                String line = raw.trim();
                Matcher m = ANOTHER.matcher(line);
                if (!m.matches()) continue;
                String pvId = m.group(1);
                if (!basePvs.contains(pvId)) continue;
                int idx = Integer.parseInt(m.group(2));
                fileEntries
                    .computeIfAbsent(pvId, k -> new LinkedHashMap<>())
                    .computeIfAbsent(idx, k -> new LinkedHashMap<>())
                    .put(m.group(3), m.group(4));
            }
            for (Map.Entry<String, Map<Integer, LinkedHashMap<String, String>>> pe : fileEntries.entrySet()) {
                String pvId = pe.getKey();
                if (si > 0) touchCount.put(pvId, touchCount.getOrDefault(pvId, 0) + 1);
                LinkedHashMap<String, LinkedHashMap<String, String>> pvMap =
                    mergedByPv.computeIfAbsent(pvId, k -> new LinkedHashMap<>());
                for (Map.Entry<Integer, LinkedHashMap<String, String>> ie : pe.getValue().entrySet()) {
                    LinkedHashMap<String, String> fields = ie.getValue();
                    String songFile = fields.get("song_file_name");
                    String nameEn = fields.get("name_en");
                    String name = fields.get("name");
                    String identity = songFile != null ? ("file:" + songFile.toLowerCase(Locale.ROOT))
                        : nameEn != null ? ("name_en:" + nameEn)
                        : name != null ? ("name:" + name)
                        : ("idx:" + ie.getKey());
                    pvMap.put(identity, fields);
                }
            }
        }

        // Only rewrite if at least one non-base source added/modified another_song for a PV in baseText.
        boolean anyChanged = false;
        for (int c : touchCount.values()) {
            if (c > 0) { anyChanged = true; break; }
        }
        if (!anyChanged) return null;

        // Rebuild baseText, replacing pv_XXX.another_song.* lines with merged, ASCII-sorted entries.
        Set<String> emittedPvs = new HashSet<>();
        StringBuilder out = new StringBuilder(baseText.length() + 16384);
        for (String raw : baseText.split("\\r?\\n")) {
            String line = raw.trim();
            Matcher m = ANOTHER.matcher(line);
            Matcher lm = ANOTHER_LEN.matcher(line);
            String pvId = m.matches() ? m.group(1) : (lm.matches() ? lm.group(1) : null);
            if (pvId != null && touchCount.getOrDefault(pvId, 0) > 0) {
                if (emittedPvs.add(pvId)) {
                    appendMergedPv(out, pvId, mergedByPv.get(pvId));
                }
                continue;
            }
            out.append(raw).append('\n');
        }
        // If a PV in baseText had no prior another_song lines, append its merged another_song block at the end.
        for (String pvId : touchCount.keySet()) {
            if (touchCount.get(pvId) > 0 && emittedPvs.add(pvId)) {
                appendMergedPv(out, pvId, mergedByPv.get(pvId));
            }
        }
        return out.toString();
    }

    private static void appendMergedPv(StringBuilder out, String pvId, LinkedHashMap<String, LinkedHashMap<String, String>> entries) {
        if (entries == null || entries.isEmpty()) return;
        List<String> lines = new ArrayList<>();
        int idx = 0;
        for (LinkedHashMap<String, String> fields : entries.values()) {
            for (Map.Entry<String, String> fe : fields.entrySet()) {
                lines.add("pv_" + pvId + ".another_song." + idx + "." + fe.getKey() + "=" + fe.getValue());
            }
            idx++;
        }
        lines.add("pv_" + pvId + ".another_song.length=" + idx);
        Collections.sort(lines);
        for (String l : lines) out.append(l).append('\n');
    }
}

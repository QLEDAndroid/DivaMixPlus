package org.megamix.launcher;

import java.io.*;
import java.nio.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.regex.*;
import java.util.zip.*;

/** Merge module, customize, character-item and binary asset databases across
 * base RomFS and enabled mod layers into the disposable overlay directory. */
final class ModuleLibrary {
    private static final int CAP = 32 << 20;
    private static final ByteOrder LE = ByteOrder.LITTLE_ENDIAN;
    private static final ByteOrder BE = ByteOrder.BIG_ENDIAN;
    private static final Pattern INDEXED_KEY = Pattern.compile("^([a-zA-Z0-9_.]+?)\\.(\\d+)\\.([^=]+)=(.*)$");
    private static final Pattern LENGTH_KEY = Pattern.compile("^([a-zA-Z0-9_.]+)\\.length=(\\d+)$");

    private ModuleLibrary() {}

    static boolean build(File rom, File overlay, List<File> layers) throws IOException {
        return build(rom, overlay, layers, null);
    }

    static boolean build(File rom, File overlay, List<File> layers, List<String> diag) throws IOException {
        if (layers == null || layers.isEmpty()) return false;
        boolean changed = false;
        changed |= mergeKeyValDb(rom, overlay, layers, "gm_module_id.bin", "mod_gm_module_id.bin", diag);
        changed |= mergeKeyValDb(rom, overlay, layers, "gm_customize_item_id.bin", "mod_gm_customize_item_id.bin", diag);
        changed |= mergeKeyValDb(rom, overlay, layers, "skin_param/osage_setting.txt", "skin_param/mod_osage_setting.txt", diag);
        changed |= mergeAllFarcs(rom, overlay, layers, diag);
        changed |= mergeTexDb(rom, overlay, layers, diag);
        changed |= mergeObjDb(rom, overlay, layers, diag);
        changed |= mergeSprDb(rom, overlay, layers, diag);
        changed |= mergeAetDb(rom, overlay, layers, diag);
        changed |= mergeStrArrays(overlay, layers, diag);
        return changed;
    }

    static File findFile(File root, String relPath) {
        if (root == null || !root.isDirectory()) return null;
        File exact = new File(root, relPath);
        if (exact.isFile()) return exact;
        File cur = root;
        for (String seg : relPath.split("/")) {
            if (seg.isEmpty() || ".".equals(seg)) continue;
            File next = new File(cur, seg);
            if (!next.exists()) {
                File[] children = cur.listFiles();
                if (children == null) return null;
                File match = null;
                for (File child : children) {
                    if (child.getName().equalsIgnoreCase(seg)) {
                        match = child;
                        break;
                    }
                }
                if (match == null) return null;
                next = match;
            }
            cur = next;
        }
        return cur.isFile() ? cur : null;
    }

    private static File findInLayer(File layer, String... relPaths) {
        for (String rel : relPaths) {
            File f = findFile(layer, rel);
            if (f != null) return f;
        }
        return null;
    }

    // ---- (a) Key-value text DBs (gm_module_id.bin, gm_customize_item_id.bin) ----

    private static boolean mergeKeyValDb(File rom, File overlay, List<File> layers, String baseName, String modName, List<String> diag) throws IOException {
        int modCount = 0, baseCount = 0;
        List<File> ordered = new ArrayList<>();
        File stock = findInLayer(rom, "rom_switch/rom/" + baseName, "rom_switch_en/rom/" + baseName, "rom/" + baseName);
        if (stock != null) ordered.add(stock);
        for (int i = layers.size() - 1; i >= 0; i--) {
            File layer = layers.get(i);
            File b = findInLayer(layer, "rom_switch/rom/" + baseName, "rom/" + baseName);
            File m = findInLayer(layer, "rom/" + modName, "rom_switch/rom/" + modName);
            if (b != null) { baseCount++; ordered.add(b); }
            if (m != null) { modCount++; ordered.add(m); }
        }
        if (modCount < 1 && baseCount < 2) return false;
        if (ordered.isEmpty()) return false;

        List<String> texts = new ArrayList<>(ordered.size());
        for (File f : ordered) texts.add(SongLibrary.read(f));
        String merged = mergeKeyValTexts(texts);
        byte[] outBytes = merged.getBytes(StandardCharsets.UTF_8);
        SongLibrary.write(new File(overlay, "rom_switch/rom/" + baseName), outBytes);
        SongLibrary.write(new File(overlay, "rom/" + baseName), outBytes);
        if (diag != null) {
            int lines = merged.isEmpty() ? 0 : merged.split("\n", -1).length - 1;
            diag.add(baseName + "(stock=" + (stock != null ? "yes" : "no") + ",sources=" + ordered.size() + ",lines=" + lines + ")");
        }
        return true;
    }

    static String mergeKeyValTexts(List<String> texts) {
        Map<String, String> scalar = new LinkedHashMap<>();
        Map<String, LinkedHashMap<String, LinkedHashMap<String, String>>> groups = new LinkedHashMap<>();
        Set<String> lengthPrefixes = new LinkedHashSet<>();
        for (String text : texts) {
            Map<String, Map<Integer, LinkedHashMap<String, String>>> fileGroups = new LinkedHashMap<>();
            for (String rawLine : text.split("\\r?\\n")) {
                String line = rawLine.trim();
                if (line.isEmpty() || line.startsWith("#")) continue;
                Matcher m = INDEXED_KEY.matcher(line);
                if (m.matches()) {
                    String prefix = m.group(1);
                    int idx = Integer.parseInt(m.group(2));
                    String field = m.group(3);
                    String val = m.group(4);
                    fileGroups
                        .computeIfAbsent(prefix, k -> new LinkedHashMap<>())
                        .computeIfAbsent(idx, k -> new LinkedHashMap<>())
                        .put(field, val);
                    continue;
                }
                Matcher lm = LENGTH_KEY.matcher(line);
                if (lm.matches()) {
                    lengthPrefixes.add(lm.group(1));
                    continue;
                }
                int eq = line.indexOf('=');
                if (eq > 0) {
                    scalar.put(line.substring(0, eq), line.substring(eq + 1));
                }
            }
            for (Map.Entry<String, Map<Integer, LinkedHashMap<String, String>>> pe : fileGroups.entrySet()) {
                String prefix = pe.getKey();
                LinkedHashMap<String, LinkedHashMap<String, String>> mergedPrefix =
                    groups.computeIfAbsent(prefix, k -> new LinkedHashMap<>());
                for (Map.Entry<Integer, LinkedHashMap<String, String>> ie : pe.getValue().entrySet()) {
                    LinkedHashMap<String, String> fields = ie.getValue();
                    String idVal = fields.get("id");
                    String noVal = fields.get("no");
                    String nameVal = fields.get("name");
                    String identity = idVal != null ? ("id:" + idVal)
                        : noVal != null ? ("no:" + noVal)
                        : nameVal != null ? ("name:" + nameVal)
                        : ("idx:" + ie.getKey());
                    mergedPrefix.put(identity, fields);
                }
            }
        }
        List<String> outLines = new ArrayList<>();
        for (Map.Entry<String, String> e : scalar.entrySet()) {
            outLines.add(e.getKey() + "=" + e.getValue());
        }
        for (Map.Entry<String, LinkedHashMap<String, LinkedHashMap<String, String>>> pe : groups.entrySet()) {
            String prefix = pe.getKey();
            int idx = 0;
            for (LinkedHashMap<String, String> fields : pe.getValue().values()) {
                for (Map.Entry<String, String> fe : fields.entrySet()) {
                    outLines.add(prefix + "." + idx + "." + fe.getKey() + "=" + fe.getValue());
                }
                idx++;
            }
            String dataListPrefix = prefix + ".data_list";
            if (lengthPrefixes.contains(dataListPrefix) && !groups.containsKey(dataListPrefix)) {
                outLines.add(dataListPrefix + ".length=" + idx);
                if (lengthPrefixes.contains(prefix)) {
                    outLines.add(prefix + ".length=" + idx);
                }
            } else {
                outLines.add(prefix + ".length=" + idx);
            }
        }
        for (String lp : lengthPrefixes) {
            if (groups.containsKey(lp)) continue;
            if (lp.endsWith(".data_list") && groups.containsKey(lp.substring(0, lp.length() - ".data_list".length()))) continue;
            outLines.add(lp + ".length=0");
        }
        Collections.sort(outLines);
        StringBuilder sb = new StringBuilder();
        for (String line : outLines) sb.append(line).append('\n');
        return sb.toString();
    }

    // ---- (b) Character item & module tables (chritm_prop.farc / *itm_tbl.farc / gm_*_tbl.farc) ----

    private static boolean mergeAllFarcs(File rom, File overlay, List<File> layers, List<String> diag) throws IOException {
        Set<String> farcNames = new LinkedHashSet<>();
        for (File layer : layers) {
            collectFarcNames(findDir(layer, "rom"), farcNames);
            collectFarcNames(findDir(layer, "rom_switch/rom"), farcNames);
        }
        Set<String> seenBases = new HashSet<>();
        boolean any = false;
        for (String name : farcNames) {
            String baseName = name.startsWith("mod_") ? name.substring(4) : name;
            if (!seenBases.add(baseName)) continue;
            String modName = "mod_" + baseName;
            int modCount = 0, baseCount = 0;
            List<File> ordered = new ArrayList<>();
            File stock = findInLayer(rom, "rom_switch/rom/" + baseName, "rom_switch_en/rom/" + baseName, "rom/" + baseName);
            if (stock != null) ordered.add(stock);
            for (int i = layers.size() - 1; i >= 0; i--) {
                File layer = layers.get(i);
                File b = findInLayer(layer, "rom_switch/rom/" + baseName, "rom_switch_en/rom/" + baseName, "rom/" + baseName);
                File m = findInLayer(layer, "rom/" + modName, "rom_switch/rom/" + modName, "rom_switch_en/rom/" + modName);
                if (b != null) { baseCount++; ordered.add(b); }
                if (m != null) { modCount++; ordered.add(m); }
            }
            if (modCount < 1 && baseCount < 2) continue;
            if (ordered.isEmpty()) continue;
            if (stock == null && baseCount == 0) {
                if (diag != null) diag.add(baseName + "(SKIPPED:stock=no,sources=" + ordered.size() + ")");
                continue;
            }

            Map<String, List<String>> textEntries = new LinkedHashMap<>();
            Map<String, byte[]> binaryEntries = new LinkedHashMap<>();
            for (File f : ordered) {
                Map<String, byte[]> entries = readFarc(Files.readAllBytes(f.toPath()));
                for (Map.Entry<String, byte[]> e : entries.entrySet()) {
                    String rawInner = e.getKey().toLowerCase(Locale.ROOT);
                    String inner = rawInner.startsWith("mod_") ? rawInner.substring(4) : rawInner;
                    byte[] payload = e.getValue();
                    if (isKeyValBytes(inner, payload)) {
                        String text = new String(payload, StandardCharsets.UTF_8).replace("\ufeff", "");
                        textEntries.computeIfAbsent(inner, k -> new ArrayList<>()).add(text);
                    } else {
                        binaryEntries.put(inner, payload);
                    }
                }
            }
            Map<String, byte[]> merged = new LinkedHashMap<>(binaryEntries);
            int totalLines = 0;
            List<String> lengthSummaries = new ArrayList<>();
            for (Map.Entry<String, List<String>> e : textEntries.entrySet()) {
                String mergedText = mergeKeyValTexts(e.getValue());
                totalLines += mergedText.isEmpty() ? 0 : mergedText.split("\n", -1).length - 1;
                if (diag != null) {
                    for (String line : mergedText.split("\n")) {
                        if (LENGTH_KEY.matcher(line).matches()) lengthSummaries.add(line);
                    }
                }
                merged.put(e.getKey(), mergedText.getBytes(StandardCharsets.UTF_8));
            }
            byte[] farcBytes = writeFarc(merged, 1);
            SongLibrary.write(new File(overlay, "rom/" + baseName), farcBytes);
            if (findInLayer(rom, "rom_switch/rom/" + baseName) != null) {
                SongLibrary.write(new File(overlay, "rom_switch/rom/" + baseName), farcBytes);
            }
            if (findInLayer(rom, "rom_switch_en/rom/" + baseName) != null) {
                SongLibrary.write(new File(overlay, "rom_switch_en/rom/" + baseName), farcBytes);
            }
            if (diag != null) {
                String lenPart = lengthSummaries.isEmpty() ? "" : ",len=" + String.join(",", lengthSummaries);
                diag.add(baseName + "(stock=" + (stock != null ? "yes" : "no") + ",sources=" + ordered.size()
                    + ",entries=" + String.join("+", merged.keySet()) + ",lines=" + totalLines + lenPart + ")");
            }
            any = true;
        }
        return any;
    }

    private static void collectFarcNames(File dir, Set<String> out) {
        if (dir == null || !dir.isDirectory()) return;
        File[] files = dir.listFiles();
        if (files == null) return;
        for (File f : files) {
            if (!f.isFile()) continue;
            String low = f.getName().toLowerCase(Locale.ROOT);
            if (low.equals("chritm_prop.farc") || low.equals("mod_chritm_prop.farc")
                    || low.endsWith("itm_tbl.farc")
                    || low.equals("gm_module_tbl.farc") || low.equals("mod_gm_module_tbl.farc")
                    || low.equals("gm_customize_item_tbl.farc") || low.equals("mod_gm_customize_item_tbl.farc")) {
                out.add(low);
            }
        }
    }

    private static boolean isKeyValBytes(String name, byte[] data) {
        if (name.endsWith(".txt") || name.endsWith(".bin")) {
            int check = Math.min(data.length, 512);
            for (int i = 0; i < check; i++) {
                int c = data[i] & 0xff;
                if (c == 0) return false;
            }
            String head = new String(data, 0, check, StandardCharsets.UTF_8);
            return head.contains("=");
        }
        return false;
    }

    static Map<String, byte[]> readFarc(byte[] raw) throws IOException {
        if (raw.length < 12) throw new IOException("Invalid FArC/FArc header.");
        ByteBuffer b = ByteBuffer.wrap(raw).order(BE);
        int magic = b.getInt(0);
        boolean compressed;
        if (magic == 0x46417243) compressed = true;       // FArC
        else if (magic == 0x46417263) compressed = false; // FArc
        else throw new IOException("Unsupported FARC magic.");
        int headerSize = b.getInt(4);
        int tocEnd = 8 + headerSize;
        if (tocEnd < 12 || tocEnd > raw.length) throw new IOException("Invalid FARC header size.");
        b.position(12); // skip alignment at 8..12
        Map<String, byte[]> out = new LinkedHashMap<>();
        while (b.position() < tocEnd) {
            StringBuilder name = new StringBuilder();
            while (b.position() < tocEnd) {
                byte ch = b.get();
                if (ch == 0) break;
                name.append((char) (ch & 0xff));
            }
            if (name.length() == 0) break;
            int need = compressed ? 12 : 8;
            if (b.remaining() < need) throw new IOException("Truncated FARC TOC.");
            int offset = b.getInt();
            int size = b.getInt();
            int rawSize = compressed ? b.getInt() : size;
            if (offset < 0 || size < 0 || offset > raw.length - size) throw new IOException("Invalid FARC entry bounds.");
            byte[] data;
            if (compressed) {
                data = new byte[rawSize];
                try (DataInputStream in = new DataInputStream(new GZIPInputStream(new ByteArrayInputStream(raw, offset, size)))) {
                    in.readFully(data);
                }
            } else {
                data = Arrays.copyOfRange(raw, offset, offset + size);
            }
            out.put(name.toString(), data);
        }
        return out;
    }

    static byte[] writeFarc(Map<String, byte[]> entries, int alignment) throws IOException {
        if (alignment < 1) alignment = 1;
        List<String> names = new ArrayList<>(entries.keySet());
        List<byte[]> gzips = new ArrayList<>(names.size());
        int tocBytes = 4; // alignment field
        for (String name : names) {
            byte[] raw = entries.get(name);
            ByteArrayOutputStream bos = new ByteArrayOutputStream();
            try (GZIPOutputStream gz = new GZIPOutputStream(bos)) {
                gz.write(raw);
            }
            byte[] comp = bos.toByteArray();
            gzips.add(comp);
            tocBytes += name.getBytes(StandardCharsets.US_ASCII).length + 1 + 12;
        }
        int dataStart = 8 + tocBytes;
        int cur = alignUp(dataStart, alignment);
        int[] offsets = new int[names.size()];
        for (int i = 0; i < names.size(); i++) {
            cur = alignUp(cur, alignment);
            offsets[i] = cur;
            cur += gzips.get(i).length;
        }
        ByteBuffer out = ByteBuffer.allocate(cur).order(BE);
        out.putInt(0x46417243);
        out.putInt(tocBytes);
        out.putInt(alignment);
        for (int i = 0; i < names.size(); i++) {
            out.put(names.get(i).getBytes(StandardCharsets.US_ASCII)).put((byte) 0);
            out.putInt(offsets[i]);
            out.putInt(gzips.get(i).length);
            out.putInt(entries.get(names.get(i)).length);
        }
        for (int i = 0; i < names.size(); i++) {
            out.position(offsets[i]);
            out.put(gzips.get(i));
        }
        return out.array();
    }

    private static int alignUp(int n, int align) {
        return ((n + align - 1) / align) * align;
    }

    // ---- (c) Binary asset DBs: tex_db.bin, obj_db.bin, spr_db.bin ----

    private static List<File> collectDbSources(File rom, List<File> layers, String platformRel, String modRel, String mdataRel) {
        int modCount = 0, baseCount = 0;
        List<File> ordered = new ArrayList<>();
        File stock = findInLayer(rom, platformRel);
        if (stock != null) ordered.add(stock);
        for (int i = layers.size() - 1; i >= 0; i--) {
            File layer = layers.get(i);
            File b = findInLayer(layer, platformRel, modRel.replace("mod_", ""));
            File m = findInLayer(layer, modRel, "rom_switch/" + modRel, "rom_switch_en/" + modRel);
            File md = findInLayer(layer, mdataRel, "rom_switch/" + mdataRel, "rom_switch_en/" + mdataRel);
            if (b != null) { baseCount++; ordered.add(b); }
            if (md != null) { modCount++; ordered.add(md); }
            if (m != null) { modCount++; ordered.add(m); }
        }
        if (modCount < 1 && baseCount < 2) return Collections.emptyList();
        return ordered;
    }

    private static String readAscii(ByteBuffer b, int off) throws IOException {
        if (off < 0 || off >= b.limit()) throw new IOException("Invalid string offset in binary DB.");
        int end = off;
        while (end < b.limit() && b.get(end) != 0 && end - off < 512) end++;
        if (end == b.limit() || end - off == 512) throw new IOException("Unterminated string in binary DB.");
        return new String(b.array(), off, end - off, StandardCharsets.US_ASCII);
    }

    private static int putAscii(ByteBuffer dst, Map<String, Integer> pool, String s) {
        Integer existing = pool.get(s);
        if (existing != null) return existing;
        int pos = dst.position();
        dst.put(s.getBytes(StandardCharsets.US_ASCII)).put((byte) 0);
        pool.put(s, pos);
        return pos;
    }

    private static boolean mergeTexDb(File rom, File overlay, List<File> layers, List<String> diag) throws IOException {
        boolean any = false;
        for (String platform : new String[]{"rom_switch", "rom_switch_en"}) {
            String rel = platform + "/rom/objset/tex_db.bin";
            if (findInLayer(rom, rel) == null && !"rom_switch".equals(platform)) continue;
            List<File> sources = collectDbSources(rom, layers, rel,
                "rom/objset/mod_tex_db.bin", "rom/objset/mdata_tex_db.bin");
            if (sources.isEmpty()) continue;
            List<byte[]> blobs = new ArrayList<>(sources.size());
            for (File f : sources) blobs.add(Files.readAllBytes(f.toPath()));
            byte[] merged = mergeTexDbBytes(blobs);
            SongLibrary.write(new File(overlay, rel), merged);
            if ("rom_switch".equals(platform)) {
                SongLibrary.write(new File(overlay, "rom/objset/tex_db.bin"), merged);
            }
            if (diag != null && "rom_switch".equals(platform)) {
                ByteBuffer mb = ByteBuffer.wrap(merged).order(LE);
                int entries = mb.getInt(0), off = mb.getInt(4);
                int maxId = 0;
                for (int i = 0; i < entries; i++) {
                    int id = mb.getInt(off + i * 8);
                    if (Integer.compareUnsigned(id, maxId) > 0) maxId = id;
                }
                diag.add("tex_db.bin(sources=" + sources.size() + ",entries=" + entries + ",maxId=" + Integer.toUnsignedString(maxId) + ")");
            }
            any = true;
        }
        return any;
    }

    static byte[] mergeTexDbBytes(List<byte[]> blobs) throws IOException {
        LinkedHashMap<Integer, String> byId = new LinkedHashMap<>();
        Map<String, Integer> idByName = new HashMap<>();
        for (byte[] raw : blobs) {
            ByteBuffer b = ByteBuffer.wrap(raw).order(LE);
            int count = b.getInt(0), off = b.getInt(4);
            for (int i = 0; i < count; i++) {
                int row = off + i * 8;
                int id = b.getInt(row);
                String name = readAscii(b, b.getInt(row + 4));
                Integer prevId = idByName.put(name, id);
                if (prevId != null && !prevId.equals(id)) byId.remove(prevId);
                byId.put(id, name);
            }
        }
        int count = byId.size();
        int tableOff = 16;
        int strStart = StageLibrary.align(tableOff + count * 8);
        int strBytes = 0;
        for (String name : byId.values()) strBytes += name.length() + 1;
        ByteBuffer dst = ByteBuffer.allocate(StageLibrary.align(strStart + strBytes + 16)).order(LE);
        dst.putInt(0, count).putInt(4, tableOff);
        dst.position(strStart);
        Map<String, Integer> pool = new HashMap<>();
        int idx = 0;
        for (Map.Entry<Integer, String> e : byId.entrySet()) {
            int row = tableOff + idx * 8;
            dst.putInt(row, e.getKey());
            dst.putInt(row + 4, putAscii(dst, pool, e.getValue()));
            idx++;
        }
        return Arrays.copyOf(dst.array(), StageLibrary.align(dst.position()));
    }

    private static final class ObjSet {
        final String name, objFile, texFile, arcFile;
        final int id, u1, u2, u3, u4;
        ObjSet(String name, int id, String objFile, String texFile, String arcFile, int u1, int u2, int u3, int u4) {
            this.name = name; this.id = id; this.objFile = objFile; this.texFile = texFile; this.arcFile = arcFile;
            this.u1 = u1; this.u2 = u2; this.u3 = u3; this.u4 = u4;
        }
    }

    private static boolean hasObjsetAsset(File rom, List<File> layers, String arcFile) {
        if (arcFile == null || arcFile.isEmpty()) return false;
        String r1 = "rom/objset/" + arcFile;
        String r2 = "rom_switch/rom/objset/" + arcFile;
        String r3 = "rom_switch_en/rom/objset/" + arcFile;
        for (File layer : layers) {
            if (findInLayer(layer, r1, r2, r3) != null) return true;
        }
        return findInLayer(rom, r2, r3, r1) != null;
    }

    private static boolean mergeObjDb(File rom, File overlay, List<File> layers, List<String> diag) throws IOException {
        boolean any = false;
        for (String platform : new String[]{"rom_switch", "rom_switch_en"}) {
            String rel = platform + "/rom/objset/obj_db.bin";
            if (findInLayer(rom, rel) == null && !"rom_switch".equals(platform)) continue;
            List<File> sources = collectDbSources(rom, layers, rel,
                "rom/objset/mod_obj_db.bin", "rom/objset/mdata_obj_db.bin");
            if (sources.isEmpty()) continue;
            List<byte[]> blobs = new ArrayList<>(sources.size());
            for (File f : sources) blobs.add(Files.readAllBytes(f.toPath()));
            byte[] merged = mergeObjDbBytes(blobs);
            SongLibrary.write(new File(overlay, rel), merged);
            if ("rom_switch".equals(platform)) {
                SongLibrary.write(new File(overlay, "rom/objset/obj_db.bin"), merged);
            }
            if (diag != null && "rom_switch".equals(platform)) {
                ByteBuffer mb = ByteBuffer.wrap(merged).order(LE);
                int sets = mb.getInt(0), maxId = mb.getInt(4), setOff = mb.getInt(8);
                String lastInfo = "";
                if (sets > 0) {
                    String lastArc = readAscii(mb, mb.getInt(setOff + (sets - 1) * 36 + 16));
                    boolean found = hasObjsetAsset(rom, layers, lastArc);
                    lastInfo = ",last=" + lastArc + ":" + (found ? "found" : "missing");
                }
                diag.add("obj_db.bin(sources=" + sources.size() + ",sets=" + sets + ",maxId=" + Integer.toUnsignedString(maxId) + lastInfo + ")");
            }
            any = true;
        }
        return any;
    }

    static byte[] mergeObjDbBytes(List<byte[]> blobs) throws IOException {
        LinkedHashMap<Integer, ObjSet> setsById = new LinkedHashMap<>();
        Map<String, Integer> setIdByName = new HashMap<>();
        LinkedHashMap<Integer, String> objsById = new LinkedHashMap<>();
        Map<String, Integer> objIdByName = new HashMap<>();
        int maxSetId = 0;
        for (byte[] raw : blobs) {
            ByteBuffer b = ByteBuffer.wrap(raw).order(LE);
            int setCount = b.getInt(0), fileMaxId = b.getInt(4), setOff = b.getInt(8);
            int objCount = b.getInt(12), objOff = b.getInt(16);
            if (Integer.compareUnsigned(fileMaxId, maxSetId) > 0) maxSetId = fileMaxId;
            for (int i = 0; i < setCount; i++) {
                int row = setOff + i * 36;
                String name = readAscii(b, b.getInt(row));
                int id = b.getInt(row + 4);
                String objFile = readAscii(b, b.getInt(row + 8)).toLowerCase(Locale.ROOT);
                String texFile = readAscii(b, b.getInt(row + 12)).toLowerCase(Locale.ROOT);
                String arcFile = readAscii(b, b.getInt(row + 16)).toLowerCase(Locale.ROOT);
                ObjSet s = new ObjSet(name, id, objFile, texFile, arcFile,
                    b.getInt(row + 20), b.getInt(row + 24), b.getInt(row + 28), b.getInt(row + 32));
                if (Integer.compareUnsigned(id, maxSetId) > 0) maxSetId = id;
                Integer prev = setIdByName.put(name, id);
                if (prev != null && !prev.equals(id)) setsById.remove(prev);
                setsById.put(id, s);
            }
            for (int i = 0; i < objCount; i++) {
                int row = objOff + i * 8;
                int id = b.getInt(row);
                String name = readAscii(b, b.getInt(row + 4));
                Integer prev = objIdByName.put(name, id);
                if (prev != null && !prev.equals(id)) objsById.remove(prev);
                objsById.put(id, name);
            }
        }
        int setCount = setsById.size(), objCount = objsById.size();
        int setOff = 32;
        int objOff = StageLibrary.align(setOff + setCount * 36);
        int strStart = StageLibrary.align(objOff + objCount * 8);
        int strBytes = 0;
        for (ObjSet s : setsById.values()) {
            strBytes += s.name.length() + s.objFile.length() + s.texFile.length() + s.arcFile.length() + 4;
        }
        for (String name : objsById.values()) strBytes += name.length() + 1;
        ByteBuffer dst = ByteBuffer.allocate(StageLibrary.align(strStart + strBytes + 16)).order(LE);
        dst.putInt(0, setCount).putInt(4, maxSetId).putInt(8, setOff).putInt(12, objCount).putInt(16, objOff);
        dst.position(strStart);
        Map<String, Integer> pool = new HashMap<>();
        int si = 0;
        for (ObjSet s : setsById.values()) {
            int row = setOff + si * 36;
            dst.putInt(row, putAscii(dst, pool, s.name));
            dst.putInt(row + 4, s.id);
            dst.putInt(row + 8, putAscii(dst, pool, s.objFile));
            dst.putInt(row + 12, putAscii(dst, pool, s.texFile));
            dst.putInt(row + 16, putAscii(dst, pool, s.arcFile));
            dst.putInt(row + 20, s.u1);
            dst.putInt(row + 24, s.u2);
            dst.putInt(row + 28, s.u3);
            dst.putInt(row + 32, s.u4);
            si++;
        }
        int oi = 0;
        for (Map.Entry<Integer, String> e : objsById.entrySet()) {
            int row = objOff + oi * 8;
            dst.putInt(row, e.getKey());
            dst.putInt(row + 4, putAscii(dst, pool, e.getValue()));
            oi++;
        }
        return Arrays.copyOf(dst.array(), StageLibrary.align(dst.position()));
    }

    private static final class SprSet {
        final int id;
        final String name, file;
        SprSet(int id, String name, String file) { this.id = id; this.name = name; this.file = file; }
    }

    private static final class SprItem {
        final int id;
        final String name;
        final int setId;
        final int packedLow;
        SprItem(int id, String name, int setId, int packedLow) {
            this.id = id; this.name = name; this.setId = setId; this.packedLow = packedLow;
        }
    }

    private static boolean mergeSprDb(File rom, File overlay, List<File> layers, List<String> diag) throws IOException {
        boolean any = false;
        boolean anyWide = false;
        for (String platform : new String[]{"rom_switch", "rom_switch_en"}) {
            String rel = platform + "/rom/2d/spr_db.bin";
            if (findInLayer(rom, rel) == null && !"rom_switch".equals(platform)) continue;
            List<File> sources = collectDbSources(rom, layers, rel, "rom/2d/mod_spr_db.bin", "rom/2d/mdata_spr_db.bin");
            if (sources.isEmpty()) continue;
            List<byte[]> blobs = new ArrayList<>(sources.size());
            for (File f : sources) blobs.add(Files.readAllBytes(f.toPath()));
            byte[] merged = mergeSprDbBytes(blobs);
            int sets = ByteBuffer.wrap(merged).order(LE).getInt(0);
            boolean wide = sets > 4096;
            anyWide |= wide;
            SongLibrary.write(new File(overlay, rel), merged);
            if (diag != null && "rom_switch".equals(platform)) {
                diag.add("spr_db.bin(sources=" + sources.size() + ",sets=" + sets + ",wide=" + (wide ? "yes" : "no") + ")");
            }
            any = true;
        }
        File wideMarker = new File(overlay, "rom_switch/rom/2d/.divamix_spr_wide");
        if (anyWide) {
            SongLibrary.write(wideMarker, "1".getBytes(StandardCharsets.US_ASCII));
            widenRomMdataSprDbs(rom, overlay);
        } else if (wideMarker.exists()) {
            wideMarker.delete();
        }
        return any;
    }

    private static void widenRomMdataSprDbs(File rom, File overlay) throws IOException {
        if (rom == null || !rom.isDirectory()) return;
        List<String> rels = new ArrayList<>();
        rels.add("rom_switch/rom/2d/mdata_spr_db.bin");
        File[] children = rom.listFiles();
        if (children != null) {
            for (File c : children) {
                if (c.isDirectory() && c.getName().toLowerCase(Locale.ROOT).startsWith("mdata_")) {
                    rels.add(c.getName() + "/rom/2d/mdata_spr_db.bin");
                }
            }
        }
        for (String rel : rels) {
            File dst = new File(overlay, rel);
            if (dst.isFile()) continue;
            File src = findFile(rom, rel);
            if (src != null) {
                SongLibrary.write(dst, widenSprDbBytes(Files.readAllBytes(src.toPath())));
            }
        }
    }

    private static byte[] widenSprDbBytes(byte[] raw) {
        if (raw.length < 16) return raw;
        ByteBuffer b = ByteBuffer.wrap(raw).order(LE);
        int setCount = b.getInt(0), itemCount = b.getInt(8), itemsOff = b.getInt(12);
        if (setCount > 4096 || itemCount <= 0 || itemsOff < 16 || itemsOff + itemCount * 12 > raw.length) return raw;
        byte[] copy = Arrays.copyOf(raw, raw.length);
        ByteBuffer out = ByteBuffer.wrap(copy).order(LE);
        for (int i = 0; i < itemCount; i++) {
            int row = itemsOff + i * 12;
            int packed = out.getInt(row + 8);
            int widePacked = ((packed & 0x10000000) << 3) | (packed & 0x0fffffff);
            out.putInt(row + 8, widePacked);
        }
        return copy;
    }

    static byte[] mergeSprDbBytes(List<byte[]> blobs) throws IOException {
        LinkedHashMap<Integer, SprSet> setsById = new LinkedHashMap<>();
        Map<String, Integer> setIdByName = new HashMap<>();
        LinkedHashMap<Integer, SprItem> itemsById = new LinkedHashMap<>();
        Map<String, Integer> itemIdByName = new HashMap<>();
        for (byte[] raw : blobs) {
            ByteBuffer b = ByteBuffer.wrap(raw).order(LE);
            int setCount = b.getInt(0), setsOff = b.getInt(4);
            int itemCount = b.getInt(8), itemsOff = b.getInt(12);
            int[] localSetIds = new int[setCount];
            for (int i = 0; i < setCount; i++) {
                int row = setsOff + i * 16;
                int id = b.getInt(row);
                String name = readAscii(b, b.getInt(row + 4));
                String file = readAscii(b, b.getInt(row + 8)).toLowerCase(Locale.ROOT);
                localSetIds[i] = id;
                Integer prev = setIdByName.put(name, id);
                if (prev != null && !prev.equals(id)) setsById.remove(prev);
                setsById.put(id, new SprSet(id, name, file));
            }
            for (int i = 0; i < itemCount; i++) {
                int row = itemsOff + i * 12;
                int id = b.getInt(row);
                String name = readAscii(b, b.getInt(row + 4));
                int packed = b.getInt(row + 8);
                int localSetIdx = setCount > 4096 ? ((packed >>> 16) & 0x7fff) : ((packed >>> 16) & 0x0fff);
                if (localSetIdx >= setCount) continue;
                int setId = localSetIds[localSetIdx];
                int packedLow = setCount > 4096 ? (packed & 0x8000ffff) : (packed & 0x1000ffff);
                Integer prev = itemIdByName.put(name, id);
                if (prev != null && !prev.equals(id)) itemsById.remove(prev);
                itemsById.put(id, new SprItem(id, name, setId, packedLow));
            }
        }
        int setCount = setsById.size();
        if (setCount > 32768) throw new IOException("Too many sprite sets.");
        Map<Integer, Integer> newSetIndex = new HashMap<>();
        int idx = 0;
        for (Integer id : setsById.keySet()) newSetIndex.put(id, idx++);

        List<SprItem> validItems = new ArrayList<>(itemsById.size());
        for (SprItem it : itemsById.values()) {
            if (newSetIndex.containsKey(it.setId)) validItems.add(it);
        }
        int itemCount = validItems.size();
        int setsOff = 16;
        int itemsOff = StageLibrary.align(setsOff + setCount * 16);
        int strStart = StageLibrary.align(itemsOff + itemCount * 12);
        int strBytes = 0;
        for (SprSet s : setsById.values()) strBytes += s.name.length() + s.file.length() + 2;
        for (SprItem it : validItems) strBytes += it.name.length() + 1;

        ByteBuffer dst = ByteBuffer.allocate(StageLibrary.align(strStart + strBytes + 16)).order(LE);
        dst.putInt(0, setCount).putInt(4, setsOff).putInt(8, itemCount).putInt(12, itemsOff);
        dst.position(strStart);
        Map<String, Integer> pool = new HashMap<>();
        int si = 0;
        for (SprSet s : setsById.values()) {
            int row = setsOff + si * 16;
            dst.putInt(row, s.id);
            dst.putInt(row + 4, putAscii(dst, pool, s.name));
            dst.putInt(row + 8, putAscii(dst, pool, s.file));
            dst.putInt(row + 12, si);
            si++;
        }
        int ii = 0;
        boolean wide = setCount > 4096;
        for (SprItem it : validItems) {
            int row = itemsOff + ii * 12;
            int setIdx = newSetIndex.get(it.setId);
            int packed;
            if (wide) {
                int flags = (it.packedLow & 0x80000000) | ((it.packedLow & 0x10000000) << 3);
                packed = flags | (it.packedLow & 0xffff) | ((setIdx & 0x7fff) << 16);
            } else {
                packed = (it.packedLow & 0x1000ffff) | ((setIdx & 0x0fff) << 16);
            }
            dst.putInt(row, it.id);
            dst.putInt(row + 4, putAscii(dst, pool, it.name));
            dst.putInt(row + 8, packed);
            ii++;
        }
        return Arrays.copyOf(dst.array(), StageLibrary.align(dst.position()));
    }

    private static final class AetSet {
        final int id;
        final String name, file;
        final int extra;
        AetSet(int id, String name, String file, int extra) {
            this.id = id; this.name = name; this.file = file; this.extra = extra;
        }
    }

    private static boolean mergeAetDb(File rom, File overlay, List<File> layers, List<String> diag) throws IOException {
        boolean any = false;
        for (String platform : new String[]{"rom_switch", "rom_switch_en"}) {
            String rel = platform + "/rom/2d/aet_db.bin";
            if (findInLayer(rom, rel) == null && !"rom_switch".equals(platform)) continue;
            List<File> sources = collectDbSources(rom, layers, rel, "rom/2d/mod_aet_db.bin", "rom/2d/mdata_aet_db.bin");
            if (sources.isEmpty()) continue;
            List<byte[]> blobs = new ArrayList<>(sources.size());
            for (File f : sources) blobs.add(Files.readAllBytes(f.toPath()));
            byte[] merged = mergeAetDbBytes(blobs);
            SongLibrary.write(new File(overlay, rel), merged);
            if (diag != null && "rom_switch".equals(platform)) diag.add("aet_db.bin(sources=" + sources.size() + ")");
            any = true;
        }
        return any;
    }

    static byte[] mergeAetDbBytes(List<byte[]> blobs) throws IOException {
        LinkedHashMap<Integer, AetSet> setsById = new LinkedHashMap<>();
        Map<String, Integer> setIdByName = new HashMap<>();
        LinkedHashMap<Integer, SprItem> scenesById = new LinkedHashMap<>();
        Map<String, Integer> sceneIdByName = new HashMap<>();
        for (byte[] raw : blobs) {
            ByteBuffer b = ByteBuffer.wrap(raw).order(LE);
            int setCount = b.getInt(0), setsOff = b.getInt(4);
            int sceneCount = b.getInt(8), scenesOff = b.getInt(12);
            int[] localSetIds = new int[setCount];
            for (int i = 0; i < setCount; i++) {
                int row = setsOff + i * 20;
                int id = b.getInt(row);
                String name = readAscii(b, b.getInt(row + 4));
                String file = readAscii(b, b.getInt(row + 8)).toLowerCase(Locale.ROOT);
                int extra = b.getInt(row + 16);
                localSetIds[i] = id;
                Integer prev = setIdByName.put(name, id);
                if (prev != null && !prev.equals(id)) setsById.remove(prev);
                setsById.put(id, new AetSet(id, name, file, extra));
            }
            for (int i = 0; i < sceneCount; i++) {
                int row = scenesOff + i * 12;
                int id = b.getInt(row);
                String name = readAscii(b, b.getInt(row + 4));
                int packed = b.getInt(row + 8);
                int localSetIdx = setCount > 4096 ? ((packed >>> 16) & 0x7fff) : ((packed >>> 16) & 0x0fff);
                if (localSetIdx >= setCount) continue;
                int setId = localSetIds[localSetIdx];
                int packedLow = setCount > 4096 ? (packed & 0x8000ffff) : (packed & 0xf000ffff);
                Integer prev = sceneIdByName.put(name, id);
                if (prev != null && !prev.equals(id)) scenesById.remove(prev);
                scenesById.put(id, new SprItem(id, name, setId, packedLow));
            }
        }
        int setCount = setsById.size();
        if (setCount > 32768) throw new IOException("Too many AET sets.");
        Map<Integer, Integer> newSetIndex = new HashMap<>();
        int idx = 0;
        for (Integer id : setsById.keySet()) newSetIndex.put(id, idx++);

        List<SprItem> validScenes = new ArrayList<>(scenesById.size());
        for (SprItem it : scenesById.values()) {
            if (newSetIndex.containsKey(it.setId)) validScenes.add(it);
        }
        int sceneCount = validScenes.size();
        int setsOff = 16;
        int scenesOff = StageLibrary.align(setsOff + setCount * 20);
        int strStart = StageLibrary.align(scenesOff + sceneCount * 12);
        int strBytes = 0;
        for (AetSet s : setsById.values()) strBytes += s.name.length() + s.file.length() + 2;
        for (SprItem it : validScenes) strBytes += it.name.length() + 1;

        ByteBuffer dst = ByteBuffer.allocate(StageLibrary.align(strStart + strBytes + 16)).order(LE);
        dst.putInt(0, setCount).putInt(4, setsOff).putInt(8, sceneCount).putInt(12, scenesOff);
        dst.position(strStart);
        Map<String, Integer> pool = new HashMap<>();
        int si = 0;
        for (AetSet s : setsById.values()) {
            int row = setsOff + si * 20;
            dst.putInt(row, s.id);
            dst.putInt(row + 4, putAscii(dst, pool, s.name));
            dst.putInt(row + 8, putAscii(dst, pool, s.file));
            dst.putInt(row + 12, si);
            dst.putInt(row + 16, s.extra);
            si++;
        }
        int ii = 0;
        boolean wide = setCount > 4096;
        for (SprItem it : validScenes) {
            int row = scenesOff + ii * 12;
            int setIdx = newSetIndex.get(it.setId);
            int packed;
            if (wide) {
                int flags = it.packedLow & 0x80000000;
                packed = flags | (it.packedLow & 0xffff) | ((setIdx & 0x7fff) << 16);
            } else {
                packed = (it.packedLow & 0xf000ffff) | ((setIdx & 0x0fff) << 16);
            }
            dst.putInt(row, it.id);
            dst.putInt(row + 4, putAscii(dst, pool, it.name));
            dst.putInt(row + 8, packed);
            ii++;
        }
        return Arrays.copyOf(dst.array(), StageLibrary.align(dst.position()));
    }

    // ---- (d) StrArray TOML -> pre-parsed TSV (rom/lang2/divamix_str_array.tsv) ----

    private static int strBucket(String name) {
        switch (name.toLowerCase(Locale.ROOT)) {
            case "module": return 1;
            case "customize":
            case "cstm_item": return 2;
            case "btn_se": return 3;
            case "slide_se": return 4;
            case "chainslide_se": return 5;
            case "slidertouch_se": return 6;
            default: return -1;
        }
    }

    static boolean mergeStrArrays(File overlay, List<File> layers) throws IOException {
        return mergeStrArrays(overlay, layers, null);
    }

    static boolean mergeStrArrays(File overlay, List<File> layers, List<String> diag) throws IOException {
        LinkedHashMap<String, String> entries = new LinkedHashMap<>();
        for (int i = layers.size() - 1; i >= 0; i--) {
            File layer = layers.get(i);
            File lang2 = findDir(layer, "rom/lang2");
            if (lang2 == null) lang2 = findDir(layer, "rom_switch/rom/lang2");
            if (lang2 == null) lang2 = findDir(layer, "rom_switch_en/rom/lang2");
            if (lang2 == null) continue;
            List<File> files = new ArrayList<>();
            for (String fixed : new String[]{"str_array.toml", "mdata_str_array.toml", "privilege_str_array.toml"}) {
                File f = findFile(lang2, fixed);
                if (f != null) files.add(f);
            }
            File[] list = lang2.listFiles();
            if (list != null) {
                Arrays.sort(list, Comparator.comparing(File::getName));
                for (File f : list) {
                    String low = f.getName().toLowerCase(Locale.ROOT);
                    if (f.isFile() && low.startsWith("dlc") && low.endsWith("_str_array.toml")) files.add(f);
                }
            }
            File modStr = findFile(lang2, "mod_str_array.toml");
            if (modStr != null) files.add(modStr);
            for (File f : files) parseStrArrayToml(SongLibrary.read(f), entries);
        }
        if (entries.isEmpty()) return false;
        StringBuilder sb = new StringBuilder();
        for (Map.Entry<String, String> e : entries.entrySet()) {
            sb.append(e.getKey()).append('\t').append(e.getValue()).append('\n');
        }
        SongLibrary.write(new File(overlay, "rom/lang2/divamix_str_array.tsv"), sb.toString().getBytes(StandardCharsets.UTF_8));
        if (diag != null) diag.add("divamix_str_array.tsv(entries=" + entries.size() + ")");
        return true;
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
                for (File child : children) {
                    if (child.isDirectory() && child.getName().equalsIgnoreCase(seg)) { match = child; break; }
                }
                if (match == null) return null;
                next = match;
            }
            cur = next;
        }
        return cur.isDirectory() ? cur : null;
    }

    static void parseStrArrayToml(String text, Map<String, String> out) {
        String lang = "";
        int bucket = 0;
        Pattern secPat = Pattern.compile("^\\[([^\\]]+)\\]$");
        Pattern intPat = Pattern.compile("^-?\\d+$");
        for (String rawLine : text.split("\\r?\\n")) {
            String line = stripTomlComment(rawLine).trim();
            if (line.isEmpty()) continue;
            Matcher sm = secPat.matcher(line);
            if (sm.matches()) {
                List<String> secParts = splitTomlKey(sm.group(1).trim());
                if (secParts.size() == 1) {
                    String s0 = secParts.get(0);
                    int b = strBucket(s0);
                    if (b > 0) { lang = ""; bucket = b; }
                    else { lang = s0.toLowerCase(Locale.ROOT); bucket = 0; }
                } else if (secParts.size() >= 2) {
                    String left = secParts.get(0).toLowerCase(Locale.ROOT);
                    String right = secParts.get(1);
                    int b = strBucket(right);
                    lang = left;
                    bucket = b > 0 ? b : 0;
                }
                continue;
            }
            int eq = findTomlEquals(line);
            if (eq <= 0) continue;
            List<String> keyParts = splitTomlKey(line.substring(0, eq).trim());
            if (keyParts.isEmpty()) continue;
            String last = keyParts.get(keyParts.size() - 1);
            if (!intPat.matcher(last).matches()) continue;
            int id = Integer.parseInt(last);
            String entryLang;
            int entryBucket;
            if (keyParts.size() == 1) {
                entryLang = lang;
                entryBucket = bucket;
            } else if (keyParts.size() == 2) {
                String p0 = keyParts.get(0);
                int b = strBucket(p0);
                if (b > 0) { entryLang = ""; entryBucket = b; }
                else { entryLang = p0.toLowerCase(Locale.ROOT); entryBucket = 0; }
            } else {
                String p0 = keyParts.get(0).toLowerCase(Locale.ROOT);
                int b = strBucket(keyParts.get(1));
                entryLang = p0;
                entryBucket = b > 0 ? b : 0;
            }
            String val = unquoteToml(line.substring(eq + 1).trim());
            if (val != null) {
                out.put(entryLang + "\t" + entryBucket + "\t" + id, val.replace('\t', ' ').replace('\r', ' ').replace('\n', ' '));
            }
        }
    }

    private static int findTomlEquals(String line) {
        boolean inDq = false, inSq = false, esc = false;
        for (int i = 0; i < line.length(); i++) {
            char c = line.charAt(i);
            if (esc) { esc = false; continue; }
            if (inDq && c == '\\') { esc = true; continue; }
            if (!inSq && c == '"') { inDq = !inDq; continue; }
            if (!inDq && c == '\'') { inSq = !inSq; continue; }
            if (!inDq && !inSq && c == '=') return i;
        }
        return -1;
    }

    private static List<String> splitTomlKey(String key) {
        List<String> parts = new ArrayList<>();
        StringBuilder cur = new StringBuilder();
        boolean inDq = false, inSq = false, esc = false;
        for (int i = 0; i < key.length(); i++) {
            char c = key.charAt(i);
            if (esc) { cur.append(c); esc = false; continue; }
            if (inDq && c == '\\') { esc = true; continue; }
            if (!inSq && c == '"') { inDq = !inDq; continue; }
            if (!inDq && c == '\'') { inSq = !inSq; continue; }
            if (!inDq && !inSq && c == '.') {
                String seg = cur.toString().trim();
                if (!seg.isEmpty()) parts.add(seg);
                cur.setLength(0);
                continue;
            }
            cur.append(c);
        }
        String seg = cur.toString().trim();
        if (!seg.isEmpty()) parts.add(seg);
        return parts;
    }

    private static String stripTomlComment(String line) {
        boolean inDq = false, inSq = false, esc = false;
        for (int i = 0; i < line.length(); i++) {
            char c = line.charAt(i);
            if (esc) { esc = false; continue; }
            if (inDq && c == '\\') { esc = true; continue; }
            if (!inSq && c == '"') { inDq = !inDq; continue; }
            if (!inDq && c == '\'') { inSq = !inSq; continue; }
            if (!inDq && !inSq && c == '#') return line.substring(0, i);
        }
        return line;
    }

    private static String unquoteToml(String s) {
        if (s.length() >= 2 && s.startsWith("\"") && s.endsWith("\"")) {
            StringBuilder sb = new StringBuilder(s.length() - 2);
            for (int i = 1; i < s.length() - 1; i++) {
                char c = s.charAt(i);
                if (c == '\\' && i + 1 < s.length() - 1) {
                    char n = s.charAt(++i);
                    if (n == 'n') sb.append(' ');
                    else if (n == 't') sb.append(' ');
                    else sb.append(n);
                } else {
                    sb.append(c);
                }
            }
            return sb.toString();
        }
        if (s.length() >= 2 && s.startsWith("'") && s.endsWith("'")) {
            return s.substring(1, s.length() - 1);
        }
        return "YOU FORGOT QUOTATION MARKS";
    }
}

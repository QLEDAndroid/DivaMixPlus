package org.megamix.launcher;

import java.io.*;
import java.nio.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;

public final class ModuleLibraryTest {
    private static void check(boolean ok) {
        if (!ok) throw new AssertionError();
    }

    private static void checkAsciiSorted(String text) {
        String prev = null;
        for (String line : text.split("\\r?\\n")) {
            if (line.isEmpty()) continue;
            if (prev != null) check(prev.compareTo(line) <= 0);
            prev = line;
        }
    }

    private static int putStr(ByteBuffer b, String s) {
        int pos = b.position();
        b.put(s.getBytes(StandardCharsets.US_ASCII)).put((byte) 0);
        return pos;
    }

    private static String readStr(ByteBuffer b, int off) {
        int end = off;
        while (b.get(end) != 0) end++;
        return new String(b.array(), off, end - off, StandardCharsets.US_ASCII);
    }

    private static byte[] makeTexDb(int[] ids, String[] names) {
        ByteBuffer b = ByteBuffer.allocate(4096).order(ByteOrder.LITTLE_ENDIAN);
        int off = 16, strStart = StageLibrary.align(off + ids.length * 8);
        b.putInt(0, ids.length).putInt(4, off);
        b.position(strStart);
        for (int i = 0; i < ids.length; i++) {
            int row = off + i * 8;
            b.putInt(row, ids[i]);
            b.putInt(row + 4, putStr(b, names[i]));
        }
        return Arrays.copyOf(b.array(), StageLibrary.align(b.position()));
    }

    private static byte[] makeObjDb(int[] setIds, String[] setNames, int[] objIds, String[] objNames) {
        ByteBuffer b = ByteBuffer.allocate(8192).order(ByteOrder.LITTLE_ENDIAN);
        int setOff = 32, objOff = StageLibrary.align(setOff + setIds.length * 36);
        int strStart = StageLibrary.align(objOff + objIds.length * 8);
        int maxId = 0;
        for (int id : setIds) if (id > maxId) maxId = id;
        b.putInt(0, setIds.length).putInt(4, maxId).putInt(8, setOff).putInt(12, objIds.length).putInt(16, objOff);
        b.position(strStart);
        for (int i = 0; i < setIds.length; i++) {
            int row = setOff + i * 36;
            b.putInt(row, putStr(b, setNames[i]));
            b.putInt(row + 4, setIds[i]);
            b.putInt(row + 8, putStr(b, setNames[i] + "_obj.bin"));
            b.putInt(row + 12, putStr(b, setNames[i] + "_tex.bin"));
            b.putInt(row + 16, putStr(b, setNames[i] + ".farc"));
        }
        for (int i = 0; i < objIds.length; i++) {
            int row = objOff + i * 8;
            b.putInt(row, objIds[i]);
            b.putInt(row + 4, putStr(b, objNames[i]));
        }
        return Arrays.copyOf(b.array(), StageLibrary.align(b.position()));
    }

    private static byte[] makeSprDb(int[] setIds, String[] setNames, String[] setFiles,
                                    int[] itemIds, String[] itemNames, int[] itemSetIdx) {
        ByteBuffer b = ByteBuffer.allocate(8192).order(ByteOrder.LITTLE_ENDIAN);
        int setsOff = 16, itemsOff = StageLibrary.align(setsOff + setIds.length * 16);
        int strStart = StageLibrary.align(itemsOff + itemIds.length * 12);
        b.putInt(0, setIds.length).putInt(4, setsOff).putInt(8, itemIds.length).putInt(12, itemsOff);
        b.position(strStart);
        for (int i = 0; i < setIds.length; i++) {
            int row = setsOff + i * 16;
            b.putInt(row, setIds[i]);
            b.putInt(row + 4, putStr(b, setNames[i]));
            b.putInt(row + 8, putStr(b, setFiles[i]));
            b.putInt(row + 12, i);
        }
        for (int i = 0; i < itemIds.length; i++) {
            int row = itemsOff + i * 12;
            b.putInt(row, itemIds[i]);
            b.putInt(row + 4, putStr(b, itemNames[i]));
            b.putInt(row + 8, (itemSetIdx[i] << 16) | (i & 0xffff));
        }
        return Arrays.copyOf(b.array(), StageLibrary.align(b.position()));
    }

    public static void main(String[] args) throws Exception {
        Path tmp = Files.createTempDirectory("module-lib-test-");
        try {
            File game = tmp.resolve("game").toFile();
            File rom = new File(game, "RomFS");
            File overlay = tmp.resolve("overlay").toFile();
            File topMod = tmp.resolve("mod-top").toFile();
            File lowMod = tmp.resolve("mod-low").toFile();

            // 1. Key-value ASCII ordering + ID deduplication (gm_module_id.bin & gm_customize_item_id.bin)
            StringBuilder baseModTxt = new StringBuilder();
            for (int i = 0; i < 10; i++) {
                baseModTxt.append("module.").append(i).append(".id=").append(i).append('\n');
                baseModTxt.append("module.").append(i).append(".name=Base").append(i).append('\n');
            }
            baseModTxt.append("module.length=10\n");
            SongLibrary.write(new File(rom, "rom_switch/rom/gm_module_id.bin"), baseModTxt.toString().getBytes(StandardCharsets.UTF_8));
            SongLibrary.write(new File(lowMod, "rom/mod_gm_module_id.bin"),
                "module.0.id=100\nmodule.0.name=LowMod\nmodule.1.id=2\nmodule.1.name=LowOverride\nmodule.length=2\n".getBytes(StandardCharsets.UTF_8));
            SongLibrary.write(new File(topMod, "rom/mod_gm_module_id.bin"),
                "module.0.id=2\nmodule.0.name=TopWins\nmodule.length=1\n".getBytes(StandardCharsets.UTF_8));

            SongLibrary.write(new File(rom, "rom_switch/rom/gm_customize_item_id.bin"),
                "customize.0.id=1\ncustomize.0.name=StockItem\ncustomize.length=1\n".getBytes(StandardCharsets.UTF_8));
            SongLibrary.write(new File(topMod, "rom/mod_gm_customize_item_id.bin"),
                "customize.0.id=50\ncustomize.0.name=CustomItem\ncustomize.length=1\n".getBytes(StandardCharsets.UTF_8));

            // 2. FArC round-trip with alignment=1 (chritm_prop.farc + mod_chritm_prop.farc)
            Map<String, byte[]> baseFarc = new LinkedHashMap<>();
            baseFarc.put("chritm_prop.txt", "item.0.id=1\nitem.0.name=BaseHat\nitem.length=1\n".getBytes(StandardCharsets.UTF_8));
            SongLibrary.write(new File(rom, "rom_switch/rom/chritm_prop.farc"), ModuleLibrary.writeFarc(baseFarc, 1));

            Map<String, byte[]> modFarc = new LinkedHashMap<>();
            modFarc.put("chritm_prop.txt", "item.0.id=99\nitem.0.name=ModHat\nitem.length=1\n".getBytes(StandardCharsets.UTF_8));
            SongLibrary.write(new File(lowMod, "rom/mod_chritm_prop.farc"), ModuleLibrary.writeFarc(modFarc, 1));

            // 3. Binary asset DBs (tex_db, obj_db, spr_db)
            SongLibrary.write(new File(rom, "rom_switch/rom/objset/tex_db.bin"),
                makeTexDb(new int[]{1, 2}, new String[]{"TEX_BASE_1", "TEX_BASE_2"}));
            SongLibrary.write(new File(topMod, "rom/objset/mod_tex_db.bin"),
                makeTexDb(new int[]{2, 3}, new String[]{"TEX_TOP_2", "TEX_TOP_3"}));

            SongLibrary.write(new File(rom, "rom_switch/rom/objset/obj_db.bin"),
                makeObjDb(new int[]{10}, new String[]{"OBJSET_BASE"}, new int[]{100}, new String[]{"OBJ_BASE"}));
            SongLibrary.write(new File(topMod, "rom/objset/mod_obj_db.bin"),
                makeObjDb(new int[]{20}, new String[]{"OBJSET_MOD"}, new int[]{100, 200}, new String[]{"OBJ_BASE_REPL", "OBJ_MOD"}));

            SongLibrary.write(new File(rom, "rom_switch/rom/2d/spr_db.bin"),
                makeSprDb(new int[]{1}, new String[]{"SPR_BASE"}, new String[]{"spr_base.bin"},
                    new int[]{10}, new String[]{"SPR_BASE_0"}, new int[]{0}));
            SongLibrary.write(new File(topMod, "rom/2d/mod_spr_db.bin"),
                makeSprDb(new int[]{2}, new String[]{"SPR_MOD"}, new String[]{"SPR_MOD_MIXED.BIN"},
                    new int[]{20}, new String[]{"SPR_MOD_0"}, new int[]{0}));

            // 4. Multi-mod another_song cover merge across pv_db.txt and dlc*_pv_db.txt
            SongLibrary.write(new File(rom, "rom_switch/rom/pv_db.txt"),
                ("pv_001.another_song.0.name=StockVocal\n" +
                 "pv_001.another_song.0.song_file_name=rom/sound/song/pv_001.ogg\n" +
                 "pv_001.another_song.length=1\n" +
                 "pv_001.song_name=World is Mine\n").getBytes(StandardCharsets.UTF_8));
            SongLibrary.write(new File(lowMod, "rom/mod_pv_db.txt"),
                ("pv_001.another_song.0.name=LowCover\n" +
                 "pv_001.another_song.0.song_file_name=rom/sound/song/pv_001_low.ogg\n" +
                 "pv_001.another_song.length=1\n").getBytes(StandardCharsets.UTF_8));
            SongLibrary.write(new File(topMod, "rom/mod_pv_db.txt"),
                ("pv_001.another_song.0.name=TopCover\n" +
                 "pv_001.another_song.0.song_file_name=rom/sound/song/pv_001_top.ogg\n" +
                 "pv_001.another_song.length=1\n").getBytes(StandardCharsets.UTF_8));

            SongLibrary.write(new File(game, "aoc/1/rom/dlc1_pv_db.txt"),
                ("pv_400.another_song.0.name=DlcStock\n" +
                 "pv_400.another_song.0.song_file_name=rom/sound/song/pv_400.ogg\n" +
                 "pv_400.another_song.length=1\n").getBytes(StandardCharsets.UTF_8));
            SongLibrary.write(new File(lowMod, "rom/dlc1_pv_db.txt"),
                ("pv_400.another_song.1.name=DlcCoverA\n" +
                 "pv_400.another_song.1.song_file_name=rom/sound/song/pv_400_a.ogg\n" +
                 "pv_400.another_song.length=2\n").getBytes(StandardCharsets.UTF_8));
            SongLibrary.write(new File(topMod, "rom/dlc1_pv_db.txt"),
                ("pv_400.another_song.1.name=DlcCoverB\n" +
                 "pv_400.another_song.1.song_file_name=rom/sound/song/pv_400_b.ogg\n" +
                 "pv_400.another_song.length=2\n").getBytes(StandardCharsets.UTF_8));

            List<File> layers = Arrays.asList(topMod, lowMod); // topMod = highest priority
            check(ModuleLibrary.build(rom, overlay, layers));
            check(CoverLibrary.build(game, overlay, layers));

            // Verify 1: strict ASCII order (module.10. before module.2.) & TopWins override
            String mergedMod = SongLibrary.read(new File(overlay, "rom_switch/rom/gm_module_id.bin"));
            checkAsciiSorted(mergedMod);
            check(mergedMod.contains("module.length=11"));
            check(mergedMod.indexOf("module.10.") < mergedMod.indexOf("module.2."));
            check(mergedMod.contains("=TopWins"));
            check(!mergedMod.contains("=LowOverride"));
            check(mergedMod.contains("=LowMod"));

            String mergedCust = SongLibrary.read(new File(overlay, "rom_switch/rom/gm_customize_item_id.bin"));
            checkAsciiSorted(mergedCust);
            check(mergedCust.contains("customize.length=2"));

            // Verify 2: FArC alignment=1 & merged chritm_prop.txt
            byte[] farcBytes = Files.readAllBytes(new File(overlay, "rom/chritm_prop.farc").toPath());
            ByteBuffer fb = ByteBuffer.wrap(farcBytes).order(ByteOrder.BIG_ENDIAN);
            check(fb.getInt(0) == 0x46417243);
            check(fb.getInt(8) == 1);
            Map<String, byte[]> farcOut = ModuleLibrary.readFarc(farcBytes);
            String propTxt = new String(farcOut.get("chritm_prop.txt"), StandardCharsets.UTF_8);
            checkAsciiSorted(propTxt);
            check(propTxt.contains("item.length=2"));
            check(propTxt.contains("=ModHat"));

            // Verify 3: Binary asset DBs
            ByteBuffer tb = ByteBuffer.wrap(Files.readAllBytes(new File(overlay, "rom_switch/rom/objset/tex_db.bin").toPath())).order(ByteOrder.LITTLE_ENDIAN);
            check(tb.getInt(0) == 3);

            ByteBuffer ob = ByteBuffer.wrap(Files.readAllBytes(new File(overlay, "rom_switch/rom/objset/obj_db.bin").toPath())).order(ByteOrder.LITTLE_ENDIAN);
            check(ob.getInt(0) == 2 && ob.getInt(4) == 20 && ob.getInt(12) == 2);

            ByteBuffer sb = ByteBuffer.wrap(Files.readAllBytes(new File(overlay, "rom_switch/rom/2d/spr_db.bin").toPath())).order(ByteOrder.LITTLE_ENDIAN);
            check(sb.getInt(0) == 2 && sb.getInt(8) == 2);
            check(readStr(sb, sb.getInt(sb.getInt(4) + 16 + 8)).equals("spr_mod_mixed.bin"));
            check(((sb.getInt(sb.getInt(12) + 12 + 8) >>> 16) & 4095) == 1);

            // Verify 4: CoverLibrary another_song merge
            String mergedPv = SongLibrary.read(new File(overlay, "rom_switch/rom/pv_db.txt"));
            check(mergedPv.contains("pv_001.another_song.length=3"));
            check(mergedPv.contains("=StockVocal") && mergedPv.contains("=LowCover") && mergedPv.contains("=TopCover"));

            String mergedDlc = SongLibrary.read(new File(overlay, "rom/dlc1_pv_db.txt"));
            check(mergedDlc.contains("pv_400.another_song.length=3"));
            check(mergedDlc.contains("=DlcStock") && mergedDlc.contains("=DlcCoverA") && mergedDlc.contains("=DlcCoverB"));

            // Verify 5: >4096 spritesets (15-bit setIndex + bit-31 isTex flag + .divamix_spr_wide marker)
            testWideSprDb(tmp);

            // Verify 6: StrArray TOML -> divamix_str_array.tsv
            testStrArrayTsv(tmp);

            // Verify 7: SongLibrary >150 songs & >999 PV IDs
            testWideSongLibrary(tmp);

            // Verify 8: Case-insensitive uppercase ROM/ FARC discovery and merge
            testUppercaseRomFarc(tmp);

            // Verify 9: InstalledDlc.restoreInactiveIfUnmanaged
            testRestoreInactiveDlc(tmp);

            // Verify 10: Stock-PV override (pv_739) resolving base RomFS + uppercase ROM/ mod assets
            testStockPvOverride(tmp);

            // Verify 11: mod_gm_module_tbl.farc, mod_gm_customize_item_tbl.farc, item.N.no identity, and skin_param/mod_osage_setting.txt
            testModTableFarcsAndOsage(tmp);

            // Verify 12: dotted array prefixes (module.data_list.N, item.N.data.obj.0.uid) and no-stock FARC guard
            testDottedPrefixesAndNoStockGuard(tmp);

            // Verify 13: .data_list.length alias handling (gm_module_id.bin / gm_customize_item_id.bin)
            testDataListLengthAlias();

            // Verify 14: DML dotted-key mod_str_array.toml parsing
            testDottedStrArrayToml(tmp);

            // Verify 15: ObjDb filename lowercasing + rom_switch_en & mdata_obj_db.bin parity
            testObjDbCaseAndSwitchParity(tmp);

            System.out.println("ModuleLibraryTest: ASCII sorting, FArC alignment=1, uppercase ROM/ FARC merge, mod_gm_*_tbl.farc + osage_setting merge, dotted prefixes + no-stock guard + .data_list.length alias, dotted str_array TOML, ObjDb lowercase + rom_switch_en parity, binary asset DBs, >4096 spritesets + .divamix_spr_wide, StrArray TSV, >150 songs / >999 PV IDs, another_song cover merge, DLC restore, and stock-PV override passed.");
        } finally {
            deleteTree(tmp.toFile());
        }
    }

    private static void testWideSprDb(Path tmp) throws IOException {
        int baseSets = 4200;
        ByteBuffer b1 = ByteBuffer.allocate(256 * 1024).order(ByteOrder.LITTLE_ENDIAN);
        int setsOff1 = 16, itemsOff1 = StageLibrary.align(setsOff1 + baseSets * 16);
        int strStart1 = StageLibrary.align(itemsOff1 + 12);
        b1.putInt(0, baseSets).putInt(4, setsOff1).putInt(8, 1).putInt(12, itemsOff1);
        b1.position(strStart1);
        for (int i = 0; i < baseSets; i++) {
            int row = setsOff1 + i * 16;
            b1.putInt(row, 1000 + i);
            b1.putInt(row + 4, putStr(b1, "SET_" + i));
            b1.putInt(row + 8, putStr(b1, "set_" + i + ".bin"));
            b1.putInt(row + 12, i);
        }
        b1.putInt(itemsOff1, 1);
        b1.putInt(itemsOff1 + 4, putStr(b1, "SPR_ITEM_0"));
        b1.putInt(itemsOff1 + 8, (0x80000000) | (4199 << 16) | 7);
        byte[] raw1 = Arrays.copyOf(b1.array(), StageLibrary.align(b1.position()));

        byte[] raw2 = makeSprDb(
            new int[]{9999}, new String[]{"SET_Extra_MD2048"}, new String[]{"spr_sel_MD2048cmn.bin"},
            new int[]{2}, new String[]{"SPR_Tex_Extra"}, new int[]{0});
        // Set legacy bit-28 isTex flag on the mod item
        ByteBuffer b2 = ByteBuffer.wrap(raw2).order(ByteOrder.LITTLE_ENDIAN);
        int itemRow2 = b2.getInt(12);
        b2.putInt(itemRow2 + 8, b2.getInt(itemRow2 + 8) | 0x10000000);

        byte[] merged = ModuleLibrary.mergeSprDbBytes(Arrays.asList(raw1, raw2));
        ByteBuffer out = ByteBuffer.wrap(merged).order(ByteOrder.LITTLE_ENDIAN);
        check(out.getInt(0) == 4201);
        check(out.getInt(8) == 2);
        int outSetsOff = out.getInt(4);
        int extraSetRow = outSetsOff + 4200 * 16;
        check(readStr(out, out.getInt(extraSetRow + 4)).equals("SET_Extra_MD2048"));
        check(readStr(out, out.getInt(extraSetRow + 8)).equals("spr_sel_md2048cmn.bin"));
        int outItemsOff = out.getInt(12);
        check(readStr(out, out.getInt(outItemsOff + 12 + 4)).equals("SPR_Tex_Extra"));
        int packed0 = out.getInt(outItemsOff + 8);
        int packed1 = out.getInt(outItemsOff + 12 + 8);
        check(((packed0 >>> 16) & 0x7fff) == 4199 && (packed0 & 0x80000000) != 0 && (packed0 & 0xffff) == 7);
        check(((packed1 >>> 16) & 0x7fff) == 4200 && (packed1 & 0x80000000) != 0);

        // Verify .divamix_spr_wide marker is created when >4096 sets and deleted when <=4096 sets
        File wRom = tmp.resolve("wspr-rom").toFile();
        File wMod = tmp.resolve("wspr-mod").toFile();
        File wOut = tmp.resolve("wspr-out").toFile();
        SongLibrary.write(new File(wRom, "rom_switch/rom/2d/spr_db.bin"), raw1);
        SongLibrary.write(new File(wMod, "rom/2d/mod_spr_db.bin"), raw2);
        List<String> diag = new ArrayList<>();
        check(ModuleLibrary.build(wRom, wOut, Collections.singletonList(wMod), diag));
        File marker = new File(wOut, "rom_switch/rom/2d/.divamix_spr_wide");
        check(marker.isFile());
        check(diag.stream().anyMatch(s -> s.contains("spr_db.bin(sources=2,sets=4201,wide=yes)")));

        // Now rebuild into the same overlay with <=4096 sets -> stale marker must be deleted
        byte[] smallStock = makeSprDb(
            new int[]{1}, new String[]{"SET_SMALL"}, new String[]{"set_small.bin"},
            new int[]{1}, new String[]{"SPR_SMALL"}, new int[]{0});
        SongLibrary.write(new File(wRom, "rom_switch/rom/2d/spr_db.bin"), smallStock);
        diag.clear();
        check(ModuleLibrary.build(wRom, wOut, Collections.singletonList(wMod), diag));
        check(!marker.exists());
        check(diag.stream().anyMatch(s -> s.contains("spr_db.bin(sources=2,sets=2,wide=no)")));
    }

    private static void testStrArrayTsv(Path tmp) throws IOException {
        File low = tmp.resolve("str-low").toFile();
        File top = tmp.resolve("str-top").toFile();
        File out = tmp.resolve("str-out").toFile();
        SongLibrary.write(new File(low, "rom/lang2/mod_str_array.toml"),
            ("10 = \"LowGeneral\"\n" +
             "[module]\n" +
             "1000 = \"LowMod\"\n" +
             "[en.module]\n" +
             "1001 = \"EnMod\"\n" +
             "[btn_se]\n" +
             "5 = \"Click\"\n").getBytes(StandardCharsets.UTF_8));
        SongLibrary.write(new File(top, "rom/lang2/mod_str_array.toml"),
            ("[module]\n" +
             "1000 = \"TopMod\"\n" +
             "[customize]\n" +
             "500 = \"TopHat\"\n").getBytes(StandardCharsets.UTF_8));
        check(ModuleLibrary.mergeStrArrays(out, Arrays.asList(top, low)));
        String tsv = SongLibrary.read(new File(out, "rom/lang2/divamix_str_array.tsv"));
        check(tsv.contains("\t0\t10\tLowGeneral"));
        check(tsv.contains("\t1\t1000\tTopMod") && !tsv.contains("LowMod"));
        check(tsv.contains("en\t1\t1001\tEnMod"));
        check(tsv.contains("\t2\t500\tTopHat"));
        check(tsv.contains("\t3\t5\tClick"));
    }

    private static void testWideSongLibrary(Path tmp) throws IOException {
        File rom = tmp.resolve("wide-rom").toFile();
        File mod = tmp.resolve("wide-mod").toFile();
        File out = tmp.resolve("wide-out").toFile();
        SongLibrary.write(new File(rom, "rom_switch/rom/pv_db.txt"), "pv_001.song_name=Stock\n".getBytes(StandardCharsets.UTF_8));
        SongLibrary.write(new File(rom, "rom_switch/rom/2d/spr_db.bin"),
            makeSprDb(new int[]{1}, new String[]{"SPR_BASE"}, new String[]{"spr_base.bin"},
                new int[]{1}, new String[]{"SPR_SEL_PVTMB_001"}, new int[]{0}));
        SongLibrary.write(new File(mod, "rom/sound/song/test.ogg"), new byte[]{1});
        SongLibrary.write(new File(mod, "rom/script/test.dsc"), new byte[]{1});
        StringBuilder modDb = new StringBuilder();
        for (int i = 0; i < 180; i++) {
            int id = 1500 + i;
            modDb.append("pv_").append(id).append(".song_name=Song ").append(id).append('\n');
            modDb.append("pv_").append(id).append(".song_file_name=rom/sound/song/test.ogg\n");
            modDb.append("pv_").append(id).append(".difficulty.normal.0.script_file_name=rom/script/test.dsc\n");
        }
        SongLibrary.write(new File(mod, "rom/mod_pv_db.txt"), modDb.toString().getBytes(StandardCharsets.UTF_8));
        SongLibrary lib = new SongLibrary(out);
        lib.build(rom, Collections.singletonList(mod), (s, t) -> {});
        check(lib.songs.size() == 180);
        check(lib.songs.get(1679).slot >= 1000);
        String outDb = SongLibrary.read(new File(out, "rom_switch/rom/pv_db.txt"));
        check(outDb.contains("pv_1012.song_name=Song 1679") || outDb.contains("pv_1011.song_name=Song 1679") || outDb.contains("=Song 1679"));
    }

    private static void testUppercaseRomFarc(Path tmp) throws IOException {
        File rom = tmp.resolve("uc-rom").toFile();
        File mod = tmp.resolve("uc-mod").toFile();
        File out = tmp.resolve("uc-out").toFile();
        Map<String, byte[]> baseFarc = new LinkedHashMap<>();
        baseFarc.put("chritm_prop.txt", "item.0.id=1\nitem.0.name=BaseItem\nitem.length=1\n".getBytes(StandardCharsets.UTF_8));
        SongLibrary.write(new File(rom, "rom_switch/rom/chritm_prop.farc"), ModuleLibrary.writeFarc(baseFarc, 1));

        Map<String, byte[]> modFarc = new LinkedHashMap<>();
        modFarc.put("chritm_prop.txt", "item.0.id=777\nitem.0.name=UpperRomItem\nitem.length=1\n".getBytes(StandardCharsets.UTF_8));
        SongLibrary.write(new File(mod, "ROM/MOD_CHRITM_PROP.FARC"), ModuleLibrary.writeFarc(modFarc, 1));

        check(ModuleLibrary.build(rom, out, Collections.singletonList(mod)));
        File mergedFarc = new File(out, "rom/chritm_prop.farc");
        check(mergedFarc.isFile());
        Map<String, byte[]> entries = ModuleLibrary.readFarc(Files.readAllBytes(mergedFarc.toPath()));
        String mergedTxt = new String(entries.get("chritm_prop.txt"), StandardCharsets.UTF_8);
        checkAsciiSorted(mergedTxt);
        check(mergedTxt.contains("=BaseItem") && mergedTxt.contains("=UpperRomItem") && mergedTxt.contains("item.length=2"));
    }

    private static void testRestoreInactiveDlc(Path tmp) throws IOException {
        File game = tmp.resolve("dlc-restore-game").toFile();
        Files.createDirectories(new File(game, "inactive-dlc/1").toPath());
        Files.createDirectories(new File(game, "inactive-dlc/25").toPath());
        Files.createDirectories(new File(game, "inactive-dlc/notes").toPath());
        check(InstalledDlc.countActive(game) == 0);
        int restored = InstalledDlc.restoreInactiveIfUnmanaged(game);
        check(restored == 2);
        check(InstalledDlc.countActive(game) == 2);
        check(new File(game, "aoc/1").isDirectory() && new File(game, "aoc/25").isDirectory());
        check(new File(game, "inactive-dlc/notes").isDirectory());

        // Even when aoc/ already has active packs, unmanaged restoreInactiveIfUnmanaged restores remaining numeric packs
        Files.createDirectories(new File(game, "inactive-dlc/99").toPath());
        check(InstalledDlc.restoreInactiveIfUnmanaged(game) == 1);
        check(!new File(game, "inactive-dlc/99").exists());
        check(new File(game, "aoc/99").isDirectory());
    }

    private static void testStockPvOverride(Path tmp) throws IOException {
        File game = tmp.resolve("pv739-game").toFile();
        File rom = new File(game, "RomFS");
        File mod = tmp.resolve("pv739-mod").toFile();
        File out = tmp.resolve("pv739-out").toFile();
        SongLibrary.write(new File(rom, "rom_switch/rom/pv_db.txt"),
            ("pv_739.song_name=DECORATOR\n" +
             "pv_739.song_file_name=rom/sound/song/pv_739.ogg\n" +
             "pv_739.difficulty.extreme.0.script_file_name=rom/script/pv_739_extreme.dsc\n").getBytes(StandardCharsets.UTF_8));
        SongLibrary.write(new File(rom, "rom/sound/song/pv_739.ogg"), new byte[]{1, 2, 3});
        SongLibrary.write(new File(mod, "ROM/script/pv_739_extreme.dsc"), new byte[]{4, 5, 6});
        SongLibrary.write(new File(mod, "ROM/mod_pv_db.txt"),
            ("pv_739.song_name=DECORATOR (Edited)\n" +
             "pv_739.song_file_name=rom/sound/song/pv_739.ogg\n" +
             "pv_739.difficulty.extreme.0.script_file_name=rom/script/pv_739_extreme.dsc\n" +
             "pv_739.lyric.001=Test Lyric\n").getBytes(StandardCharsets.UTF_8));

        SongLibrary lib = new SongLibrary(out);
        lib.build(rom, Collections.singletonList(mod), (s, t) -> {});
        check(lib.songs.isEmpty());
        check(lib.stockOverrides == 1);
        check(!new File(out, "slots.txt").exists());
        String merged = SongLibrary.read(new File(out, "rom_switch/rom/pv_db.txt"));
        check(merged.contains("pv_739.song_name=DECORATOR (Edited)"));
        check(!merged.contains("pv_739.song_name=DECORATOR\n"));
        check(merged.contains("pv_739.lyric.001=Test Lyric"));
        check(!merged.contains("pv_833."));
    }

    private static void testModTableFarcsAndOsage(Path tmp) throws IOException {
        File rom = tmp.resolve("tbl-rom").toFile();
        File mod = tmp.resolve("tbl-mod").toFile();
        File out = tmp.resolve("tbl-out").toFile();

        // Stock & mod gm_module_tbl.farc (inner mod_gm_module_id.bin normalizes to gm_module_id.bin)
        Map<String, byte[]> baseModTbl = new LinkedHashMap<>();
        baseModTbl.put("gm_module_id.bin", "module.0.id=1\nmodule.0.name=StockMod\nmodule.length=1\n".getBytes(StandardCharsets.UTF_8));
        SongLibrary.write(new File(rom, "rom_switch/rom/gm_module_tbl.farc"), ModuleLibrary.writeFarc(baseModTbl, 1));

        Map<String, byte[]> modModTbl = new LinkedHashMap<>();
        modModTbl.put("mod_gm_module_id.bin", "module.0.id=500\nmodule.0.name=SangabcMod\nmodule.length=1\n".getBytes(StandardCharsets.UTF_8));
        SongLibrary.write(new File(mod, "rom/mod_gm_module_tbl.farc"), ModuleLibrary.writeFarc(modModTbl, 1));

        // Stock & mod gm_customize_item_tbl.farc (inner mod_gm_customize_item_id.bin normalizes to gm_customize_item_id.bin)
        Map<String, byte[]> baseCustTbl = new LinkedHashMap<>();
        baseCustTbl.put("gm_customize_item_id.bin", "cstm_item.0.id=10\ncstm_item.0.name=StockAcc\ncstm_item.length=1\n".getBytes(StandardCharsets.UTF_8));
        SongLibrary.write(new File(rom, "rom_switch/rom/gm_customize_item_tbl.farc"), ModuleLibrary.writeFarc(baseCustTbl, 1));

        Map<String, byte[]> modCustTbl = new LinkedHashMap<>();
        modCustTbl.put("mod_gm_customize_item_id.bin", "cstm_item.0.id=600\ncstm_item.0.name=CustomAcc\ncstm_item.length=1\n".getBytes(StandardCharsets.UTF_8));
        SongLibrary.write(new File(mod, "rom/mod_gm_customize_item_tbl.farc"), ModuleLibrary.writeFarc(modCustTbl, 1));

        // chritm_prop.farc item.N.no= identity prevents collision on shared names
        Map<String, byte[]> baseProp = new LinkedHashMap<>();
        baseProp.put("chritm_prop.txt", "item.0.no=101\nitem.0.name=SharedHair\nitem.length=1\n".getBytes(StandardCharsets.UTF_8));
        SongLibrary.write(new File(rom, "rom_switch/rom/chritm_prop.farc"), ModuleLibrary.writeFarc(baseProp, 1));

        Map<String, byte[]> modProp = new LinkedHashMap<>();
        modProp.put("mod_chritm_prop.txt", "item.0.no=202\nitem.0.name=SharedHair\nitem.length=1\n".getBytes(StandardCharsets.UTF_8));
        SongLibrary.write(new File(mod, "rom/mod_chritm_prop.farc"), ModuleLibrary.writeFarc(modProp, 1));

        // skin_param/osage_setting.txt + skin_param/mod_osage_setting.txt
        SongLibrary.write(new File(rom, "rom_switch/rom/skin_param/osage_setting.txt"),
            "osage.0.name=StockHair\nosage.0.stiffness=0.5\nosage.length=1\n".getBytes(StandardCharsets.UTF_8));
        SongLibrary.write(new File(mod, "rom/skin_param/mod_osage_setting.txt"),
            "osage.0.name=SangabcSkirt\nosage.0.stiffness=0.8\nosage.length=1\n".getBytes(StandardCharsets.UTF_8));

        // 2d/aet_db.bin + 2d/mod_aet_db.bin
        SongLibrary.write(new File(rom, "rom_switch/rom/2d/aet_db.bin"),
            makeAetDb(new int[]{1}, new String[]{"AET_BASE"}, new String[]{"aet_base.bin"},
                new int[]{10}, new String[]{"AET_SCENE_BASE"}, new int[]{0}));
        SongLibrary.write(new File(mod, "rom/2d/mod_aet_db.bin"),
            makeAetDb(new int[]{2}, new String[]{"AET_MOD"}, new String[]{"AET_MOD.BIN"},
                new int[]{20}, new String[]{"AET_SCENE_MOD"}, new int[]{0}));

        check(ModuleLibrary.build(rom, out, Collections.singletonList(mod)));

        // Verify gm_module_tbl.farc
        File outModTbl = new File(out, "rom_switch/rom/gm_module_tbl.farc");
        check(outModTbl.isFile());
        Map<String, byte[]> outModEntries = ModuleLibrary.readFarc(Files.readAllBytes(outModTbl.toPath()));
        check(outModEntries.containsKey("gm_module_id.bin") && !outModEntries.containsKey("mod_gm_module_id.bin"));
        String modTblTxt = new String(outModEntries.get("gm_module_id.bin"), StandardCharsets.UTF_8);
        checkAsciiSorted(modTblTxt);
        check(modTblTxt.contains("=StockMod") && modTblTxt.contains("=SangabcMod") && modTblTxt.contains("module.length=2"));

        // Verify gm_customize_item_tbl.farc
        File outCustTbl = new File(out, "rom_switch/rom/gm_customize_item_tbl.farc");
        check(outCustTbl.isFile());
        Map<String, byte[]> outCustEntries = ModuleLibrary.readFarc(Files.readAllBytes(outCustTbl.toPath()));
        check(outCustEntries.containsKey("gm_customize_item_id.bin") && !outCustEntries.containsKey("mod_gm_customize_item_id.bin"));
        String custTblTxt = new String(outCustEntries.get("gm_customize_item_id.bin"), StandardCharsets.UTF_8);
        checkAsciiSorted(custTblTxt);
        check(custTblTxt.contains("=StockAcc") && custTblTxt.contains("=CustomAcc") && custTblTxt.contains("cstm_item.length=2"));

        // Verify chritm_prop.farc item.N.no identity separation
        Map<String, byte[]> outPropEntries = ModuleLibrary.readFarc(Files.readAllBytes(new File(out, "rom/chritm_prop.farc").toPath()));
        check(outPropEntries.containsKey("chritm_prop.txt") && !outPropEntries.containsKey("mod_chritm_prop.txt"));
        String propTxt = new String(outPropEntries.get("chritm_prop.txt"), StandardCharsets.UTF_8);
        checkAsciiSorted(propTxt);
        check(propTxt.contains(".no=101") && propTxt.contains(".no=202") && propTxt.contains("item.length=2"));

        // Verify skin_param/osage_setting.txt merge
        String osageSwitch = SongLibrary.read(new File(out, "rom_switch/rom/skin_param/osage_setting.txt"));
        String osageRom = SongLibrary.read(new File(out, "rom/skin_param/osage_setting.txt"));
        check(osageSwitch.equals(osageRom));
        checkAsciiSorted(osageSwitch);
        check(osageSwitch.contains("=StockHair") && osageSwitch.contains("=SangabcSkirt") && osageSwitch.contains("osage.length=2"));

        // Verify 2d/aet_db.bin merge
        ByteBuffer ab = ByteBuffer.wrap(Files.readAllBytes(new File(out, "rom_switch/rom/2d/aet_db.bin").toPath())).order(ByteOrder.LITTLE_ENDIAN);
        check(ab.getInt(0) == 2 && ab.getInt(8) == 2);
        check(readStr(ab, ab.getInt(ab.getInt(4) + 20 + 8)).equals("aet_mod.bin"));
        check(((ab.getInt(ab.getInt(12) + 12 + 8) >>> 16) & 4095) == 1);
    }

    private static byte[] makeAetDb(int[] setIds, String[] setNames, String[] setFiles,
                                    int[] sceneIds, String[] sceneNames, int[] sceneSetIdx) {
        ByteBuffer b = ByteBuffer.allocate(8192).order(ByteOrder.LITTLE_ENDIAN);
        int setsOff = 16, scenesOff = StageLibrary.align(setsOff + setIds.length * 20);
        int strStart = StageLibrary.align(scenesOff + sceneIds.length * 12);
        b.putInt(0, setIds.length).putInt(4, setsOff).putInt(8, sceneIds.length).putInt(12, scenesOff);
        b.position(strStart);
        for (int i = 0; i < setIds.length; i++) {
            int row = setsOff + i * 20;
            b.putInt(row, setIds[i]);
            b.putInt(row + 4, putStr(b, setNames[i]));
            b.putInt(row + 8, putStr(b, setFiles[i]));
            b.putInt(row + 12, i);
            b.putInt(row + 16, 0);
        }
        for (int i = 0; i < sceneIds.length; i++) {
            int row = scenesOff + i * 12;
            b.putInt(row, sceneIds[i]);
            b.putInt(row + 4, putStr(b, sceneNames[i]));
            b.putInt(row + 8, (sceneSetIdx[i] << 16) | (i & 0xffff));
        }
        return Arrays.copyOf(b.array(), StageLibrary.align(b.position()));
    }

    private static void testDottedPrefixesAndNoStockGuard(Path tmp) throws IOException {
        // 1. Dotted array prefixes (module.data_list.N.*) + nested fields (item.N.data.obj.0.uid)
        String stockText =
            "module.data_list.0.id=0\n" +
            "module.data_list.0.name=StockMiku\n" +
            "module.data_list.length=1\n" +
            "item.0.no=1\n" +
            "item.0.data.obj.0.uid=MIKITM001\n" +
            "item.length=1\n";
        String modText =
            "module.data_list.0.id=900\n" +
            "module.data_list.0.name=ModMiku\n" +
            "module.data_list.length=1\n" +
            "item.0.no=900\n" +
            "item.0.data.obj.0.uid=MIKITM900\n" +
            "item.length=1\n";
        String merged = ModuleLibrary.mergeKeyValTexts(Arrays.asList(stockText, modText));
        checkAsciiSorted(merged);
        check(merged.contains("module.data_list.length=2"));
        check(merged.contains("=StockMiku") && merged.contains("=ModMiku"));
        check(merged.contains("item.length=2"));
        check(merged.contains(".data.obj.0.uid=MIKITM001"));
        check(merged.contains(".data.obj.0.uid=MIKITM900"));

        // 2. No-stock FARC guard: delta-only mod_gm_module_tbl.farc without stock gm_module_tbl.farc must be skipped
        File rom = tmp.resolve("nostock-rom").toFile();
        File mod = tmp.resolve("nostock-mod").toFile();
        File out = tmp.resolve("nostock-out").toFile();
        Files.createDirectories(rom.toPath());
        Map<String, byte[]> deltaFarc = new LinkedHashMap<>();
        deltaFarc.put("mod_gm_module_id.bin", modText.getBytes(StandardCharsets.UTF_8));
        SongLibrary.write(new File(mod, "rom/mod_gm_module_tbl.farc"), ModuleLibrary.writeFarc(deltaFarc, 1));

        List<String> diag = new ArrayList<>();
        check(!ModuleLibrary.build(rom, out, Collections.singletonList(mod), diag));
        check(!new File(out, "rom/gm_module_tbl.farc").exists());
        check(!new File(out, "rom_switch/rom/gm_module_tbl.farc").exists());
        check(diag.stream().anyMatch(s -> s.contains("gm_module_tbl.farc(SKIPPED:stock=no")));
    }

    private static void testDataListLengthAlias() {
        // 1. gm_module_id.bin: module.<N>.* with module.data_list.length=<count>
        String stockMod = "module.0.id=0\nmodule.0.name=Stock\nmodule.data_list.length=1\n";
        String modMod = "module.0.id=9000\nmodule.0.name=Mod\nmodule.data_list.length=1\n";
        String mergedMod = ModuleLibrary.mergeKeyValTexts(Arrays.asList(stockMod, modMod));
        checkAsciiSorted(mergedMod);
        check(mergedMod.contains("module.data_list.length=2"));
        check(!mergedMod.contains("module.data_list.length=0"));
        check(!mergedMod.contains("module.length="));

        // 2. gm_customize_item_id.bin: cstm_item.<N>.* with cstm_item.data_list.length=<count>
        String stockCust = "cstm_item.0.id=1\ncstm_item.0.name=StockHat\ncstm_item.data_list.length=1\n";
        String modCust = "cstm_item.0.id=5000\ncstm_item.0.name=ModHat\ncstm_item.data_list.length=1\n";
        String mergedCust = ModuleLibrary.mergeKeyValTexts(Arrays.asList(stockCust, modCust));
        checkAsciiSorted(mergedCust);
        check(mergedCust.contains("cstm_item.data_list.length=2"));
        check(!mergedCust.contains("cstm_item.data_list.length=0"));
        check(!mergedCust.contains("cstm_item.length="));

        // 3. Standard tables (cos.length, item.length, dotted foo.bar.length) and genuine empty table (empty_tbl.length=0)
        String stdA =
            "cos.0.id=0\ncos.0.name=CosA\ncos.length=1\n" +
            "item.0.no=1\nitem.0.name=ItemA\nitem.length=1\n" +
            "foo.bar.0.id=1\nfoo.bar.0.name=FooA\nfoo.bar.length=1\n" +
            "empty_tbl.length=0\n";
        String stdB =
            "cos.0.id=2\ncos.0.name=CosB\ncos.length=1\n" +
            "item.0.no=2\nitem.0.name=ItemB\nitem.length=1\n" +
            "foo.bar.0.id=2\nfoo.bar.0.name=FooB\nfoo.bar.length=1\n";
        String mergedStd = ModuleLibrary.mergeKeyValTexts(Arrays.asList(stdA, stdB));
        checkAsciiSorted(mergedStd);
        check(mergedStd.contains("cos.length=2"));
        check(mergedStd.contains("item.length=2"));
        check(mergedStd.contains("foo.bar.length=2"));
        check(mergedStd.contains("empty_tbl.length=0"));
    }

    private static void testDottedStrArrayToml(Path tmp) throws IOException {
        File mod = tmp.resolve("dstr-mod").toFile();
        File out = tmp.resolve("dstr-out").toFile();
        SongLibrary.write(new File(mod, "rom/lang2/mod_str_array.toml"),
            ("module.2001 = \"Sangabc\"\n" +
             "en.module.2001 = \"Sangabc EN\"\n" +
             "cn.module.2001 = \"测试\"\n" +
             "customize.500 = \"Hat\"\n" +
             "cstm_item.501 = \"Glasses\"\n" +
             "cn.1273 = \"Global CN\"\n" +
             "module.\"2002\" = \"Quoted\"\n" +
             "[en.module]\n" +
             "2003 = \"Sectioned\"\n").getBytes(StandardCharsets.UTF_8));
        check(ModuleLibrary.mergeStrArrays(out, Collections.singletonList(mod)));
        String tsv = SongLibrary.read(new File(out, "rom/lang2/divamix_str_array.tsv"));
        check(tsv.contains("\t1\t2001\tSangabc\n"));
        check(tsv.contains("en\t1\t2001\tSangabc EN\n"));
        check(tsv.contains("cn\t1\t2001\t测试\n"));
        check(tsv.contains("\t2\t500\tHat\n"));
        check(tsv.contains("\t2\t501\tGlasses\n"));
        check(tsv.contains("cn\t0\t1273\tGlobal CN\n"));
        check(tsv.contains("\t1\t2002\tQuoted\n"));
        check(tsv.contains("en\t1\t2003\tSectioned\n"));
    }

    private static void testObjDbCaseAndSwitchParity(Path tmp) throws IOException {
        File rom = tmp.resolve("objcase-rom").toFile();
        File mod = tmp.resolve("objcase-mod").toFile();
        File out = tmp.resolve("objcase-out").toFile();

        byte[] stockObj = makeObjDb(new int[]{10}, new String[]{"OBJSET_BASE"}, new int[]{100}, new String[]{"OBJ_BASE"});
        SongLibrary.write(new File(rom, "rom_switch/rom/objset/obj_db.bin"), stockObj);
        SongLibrary.write(new File(rom, "rom_switch_en/rom/objset/obj_db.bin"), stockObj);

        // Switch-side mdata_obj_db.bin with uppercase filenames and unsigned high FNV-1a ID
        int highId = 0x80001234;
        byte[] modObj = makeObjDb(new int[]{highId, 23044}, new String[]{"HASH_HIGH", "LUKITM23044"}, new int[]{230440}, new String[]{"LUKITM23044_MESH"});
        SongLibrary.write(new File(mod, "rom_switch/rom/objset/mdata_obj_db.bin"), modObj);
        SongLibrary.write(new File(mod, "rom/objset/lukitm23044.farc"), new byte[]{1, 2, 3});

        List<String> diag = new ArrayList<>();
        check(ModuleLibrary.build(rom, out, Collections.singletonList(mod), diag));

        for (String rel : new String[]{"rom_switch/rom/objset/obj_db.bin", "rom_switch_en/rom/objset/obj_db.bin", "rom/objset/obj_db.bin"}) {
            File f = new File(out, rel);
            check(f.isFile());
            ByteBuffer b = ByteBuffer.wrap(Files.readAllBytes(f.toPath())).order(ByteOrder.LITTLE_ENDIAN);
            check(b.getInt(0) == 3 && b.getInt(4) == highId && b.getInt(12) == 2);
            int row2 = b.getInt(8) + 2 * 36;
            check(readStr(b, b.getInt(row2)).equals("LUKITM23044"));
            check(readStr(b, b.getInt(row2 + 8)).equals("lukitm23044_obj.bin"));
            check(readStr(b, b.getInt(row2 + 12)).equals("lukitm23044_tex.bin"));
            check(readStr(b, b.getInt(row2 + 16)).equals("lukitm23044.farc"));
            int objRow1 = b.getInt(16) + 8;
            check(readStr(b, b.getInt(objRow1 + 4)).equals("LUKITM23044_MESH"));
        }
        check(diag.stream().anyMatch(s -> s.contains("obj_db.bin(sources=2,sets=3,maxId=" + Integer.toUnsignedString(highId) + ",last=lukitm23044.farc:found)")));
    }

    private static void deleteTree(File f) {
        File[] children = f.listFiles();
        if (children != null) for (File c : children) deleteTree(c);
        f.delete();
    }
}

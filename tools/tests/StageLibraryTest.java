package org.megamix.launcher;

import java.io.*;
import java.util.*;
import java.nio.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;

public final class StageLibraryTest {
    static void check(boolean ok){if(!ok)throw new AssertionError();}
    public static void main(String[] args)throws Exception{
        testOverlayPreservation();
        if(args.length<2){
            System.out.println("StageLibraryTest: overlay preservation (ModuleLibrary + StageLibrary) passed.");
            return;
        }
        File rom=new File(args[0]),pack=new File(args[1]);
        Path work=Files.createTempDirectory("stage-test");
        try{
            if(File.pathSeparatorChar==':')check(ModPacks.roots(pack,false).size()==1);
            SongLibrary library=new SongLibrary(work.toFile());
            int[] movies={0};
            library.build(rom,Collections.singletonList(pack),(source,target)->{
                check(source.isFile() && source.length()>0);
                movies[0]++; // Device codecs are exercised separately.
            });
            check(movies[0]==3 && library.songs.size()==32);
            for(int id=800;id<=831;id++)check(library.songs.get(id).slot==id);
            Path dest=work.resolve("rom_switch/rom");
            for(String name:new String[]{"stage_data.bin","objset/obj_db.bin","objset/tex_db.bin","2d/aet_db.bin","2d/spr_db.bin","rob/mot_db.farc"}){
                ByteBuffer data=ByteBuffer.wrap(Files.readAllBytes(dest.resolve(name))).order(ByteOrder.LITTLE_ENDIAN);
                int rows=data.getInt(name.endsWith("farc")?44:0);
                System.out.println(name+" "+rows);
                check(rows>0);
                if(name.equals("stage_data.bin")){
                    check(rows==1059);
                    for(int i=0;i<rows;i++){
                        int row=data.getInt(16)+i*8;
                        check(data.getInt(row)==i);
                        int count=data.getInt(data.getInt(12)+4*i);
                        for(int k=0;k<count;k++){
                            int uid=data.getInt(data.getInt(row+4)+4*k);
                            check(uid>=-1&&uid<11995);
                        }
                    }
                }
                if(name.equals("rob/mot_db.farc")){
                    check(rows==570);
                    int start=32+data.getInt(36)+16*rows;
                    for(int j=0;j<16;j++)check(data.get(start+j)==0);
                }
            }
            String songs=Files.readString(dest.resolve("pv_db.txt"));
            check(songs.indexOf("pv_800.bpm=")>songs.indexOf("pv_744.bpm="));
            check(songs.indexOf("pv_831.bpm=")<songs.indexOf("pv_832.bpm="));
            String field=Files.readString(dest.resolve("pv_field.txt"));
            check(field.contains("pv_800.field.01.stage=STGPV800"));
            check(field.contains("pv_827.field.87.auth_3d_list.1=STGPV827HRC_EFF_SPL_LOOP_C"));
            check(!field.contains("STGPV827HRC_EFF_SPL_LOOP_AC"));
            check(field.indexOf("pv_814.field.")<field.indexOf("pv_988.field."));
            String auth=Files.readString(dest.resolve("auth_3d/auth_3d_db.bin"));
            check(auth.contains("uid.length=11995") && auth.contains("uid.11529.value=A CAMPV814_BASE"));
            check(auth.indexOf("category.length=")<auth.indexOf("uid.0."));
            check(auth.indexOf("uid.11529.")<auth.indexOf("uid.12."));
            check(!Files.readString(dest.resolve("pv_db.txt")).contains("pv_826.pv_expression.file_name=rom/pv_expression/exp_PV826.bin"));
            System.out.println("X Song Pack metadata OK, 32 songs, 3 video inputs");
        }finally{
            try(var paths=Files.walk(work)){for(Path p:paths.sorted(Comparator.reverseOrder()).toList())Files.delete(p);}
        }
    }

    private static int putStr(ByteBuffer b, String s) {
        int pos = b.position();
        b.put(s.getBytes(StandardCharsets.US_ASCII)).put((byte) 0);
        return pos;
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

    private static void testOverlayPreservation() throws IOException {
        Path work = Files.createTempDirectory("stage-preserve-");
        try {
            File rom = work.resolve("rom").toFile();
            File modPack = work.resolve("mod-pack").toFile();
            File stagePack = work.resolve("stage-pack").toFile();
            File overlay = work.resolve("overlay").toFile();

            // Stock DBs
            SongLibrary.write(new File(rom, "rom_switch/rom/pv_db.txt"), "pv_001.song_name=Stock\n".getBytes(StandardCharsets.UTF_8));
            SongLibrary.write(new File(rom, "rom_switch/rom/pv_field.txt"), "pv_001.field.01.stage=STG001\n".getBytes(StandardCharsets.UTF_8));
            SongLibrary.write(new File(rom, "rom_switch/rom/objset/tex_db.bin"), makeTexDb(new int[]{1}, new String[]{"TEX_STOCK"}));
            SongLibrary.write(new File(rom, "rom_switch/rom/objset/obj_db.bin"), makeObjDb(new int[]{10}, new String[]{"OBJSET_STOCK"}, new int[]{100}, new String[]{"OBJ_STOCK"}));

            // Module pack adds TEX_MODULE & OBJSET_MODULE
            SongLibrary.write(new File(modPack, "rom/objset/mod_tex_db.bin"), makeTexDb(new int[]{2}, new String[]{"TEX_MODULE"}));
            SongLibrary.write(new File(modPack, "rom/objset/mod_obj_db.bin"), makeObjDb(new int[]{20}, new String[]{"OBJSET_MODULE"}, new int[]{200}, new String[]{"OBJ_MODULE"}));

            // 3D Stage pack adds TEX_STAGE & OBJSET_STAGE
            SongLibrary.write(new File(stagePack, "rom/sound/song/test.ogg"), new byte[]{1});
            SongLibrary.write(new File(stagePack, "rom/script/test.dsc"), new byte[]{1});
            SongLibrary.write(new File(stagePack, "rom/mod_pv_db.txt"),
                ("pv_800.song_name=StageSong\n" +
                 "pv_800.song_file_name=rom/sound/song/test.ogg\n" +
                 "pv_800.difficulty.normal.0.script_file_name=rom/script/test.dsc\n").getBytes(StandardCharsets.UTF_8));
            SongLibrary.write(new File(stagePack, "rom/mod_pv_field.txt"), "pv_800.field.01.stage=STGPV800\n".getBytes(StandardCharsets.UTF_8));
            SongLibrary.write(new File(stagePack, "rom/objset/mod_tex_db.bin"), makeTexDb(new int[]{3}, new String[]{"TEX_STAGE"}));
            SongLibrary.write(new File(stagePack, "rom/objset/mod_obj_db.bin"), makeObjDb(new int[]{30}, new String[]{"OBJSET_STAGE"}, new int[]{300}, new String[]{"OBJ_STAGE"}));

            // 1) ModuleLibrary.build() populates overlay with stock + module pack
            check(ModuleLibrary.build(rom, overlay, Collections.singletonList(modPack)));

            // 2) StageLibrary.merge() must layer stagePack on top of overlay (preserving module pack)
            SongLibrary songs = new SongLibrary(overlay);
            songs.songs.put(800, new SongLibrary.Song(stagePack, 800));
            StageLibrary.merge(songs, rom);

            ByteBuffer texOut = ByteBuffer.wrap(Files.readAllBytes(new File(overlay, "rom_switch/rom/objset/tex_db.bin").toPath())).order(ByteOrder.LITTLE_ENDIAN);
            check(texOut.getInt(0) == 3); // STOCK + MODULE + STAGE

            ByteBuffer objOut = ByteBuffer.wrap(Files.readAllBytes(new File(overlay, "rom_switch/rom/objset/obj_db.bin").toPath())).order(ByteOrder.LITTLE_ENDIAN);
            check(objOut.getInt(0) == 3 && objOut.getInt(12) == 3); // STOCK + MODULE + STAGE
        } finally {
            try(var paths=Files.walk(work)){for(Path p:paths.sorted(Comparator.reverseOrder()).toList())Files.delete(p);}
        }
    }
}

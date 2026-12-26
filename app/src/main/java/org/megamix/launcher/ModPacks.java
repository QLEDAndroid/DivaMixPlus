package org.megamix.launcher;

import java.io.*;
import java.nio.file.*;
import java.util.*;
import java.util.regex.*;

/** File data only. Switch RomFS and the data directories used by MM+ mods. */
final class ModPacks {
    static final int MAX_PATH = 4095; // nx2android mount_t.overlay, excluding NUL
    static String config(File folder) throws IOException {
        File f = new File(folder,"config.toml");
        if (!f.isFile()) return "";
        if (f.length() > 262144) throw new IOException("Mod config is too large.");
        String text = new String(Files.readAllBytes(f.toPath()),"UTF-8").replace("\ufeff","");
        // Only top-level enabled and include are needed. Leave other TOML to the mod.
        return text.replaceAll("(?m)^[ \\t]*#.*$", "").split("(?m)^[ \\t]*\\[[A-Za-z_]",2)[0];
    }
    static boolean enabled(String config) {
        return !Pattern.compile("(?m)^\\s*enabled\\s*=\\s*false\\b").matcher(config).find();
    }
    private static boolean hasRomDir(File dir) {
        if (dir == null || !dir.isDirectory()) return false;
        File[] children = dir.listFiles();
        if (children == null) return false;
        for (File c : children) {
            if (!c.isDirectory()) continue;
            String n = c.getName().toLowerCase(Locale.ROOT);
            if ("rom".equals(n) || "rom_switch".equals(n) || "rom_switch_en".equals(n) || "rom_ps4".equals(n)) return true;
        }
        return false;
    }
    static List<File> roots(File folder, boolean japanese) throws IOException {
        DmlConfig cfg=DmlConfig.parse(folder);
        List<String> dirs=cfg.include;
        LinkedHashSet<File> result=new LinkedHashSet<>();
        File base=folder.getCanonicalFile();
        for(String sub:dirs) {
            String path=sub.replace('\\','/');
            if(path.startsWith("/") || path.contains(":") || Arrays.asList(path.split("/")).contains(".."))
                throw new IOException("Invalid mod include path.");
            File dir=new File(base,path).getCanonicalFile();
            if(!dir.toPath().startsWith(base.toPath())) throw new IOException("Mod include leaves this folder.");
            File jp=new File(dir,"rom_steam"),en=new File(dir,"rom_steam_en");
            File root=null;
            for(File candidate:new File[]{new File(dir,"romfs"),new File(dir,"RomFS"),japanese?jp:en,japanese?en:jp,dir}) {
                if(hasRomDir(candidate)) {
                    root=candidate.getCanonicalFile(); break;
                }
            }
            if(root==null || !root.toPath().startsWith(base.toPath()) || root.getPath().contains(":"))
                throw new IOException("Choose a mod containing rom, romfs, rom_steam or rom_steam_en.");
            result.add(root);
        }
        if(result.isEmpty()) throw new IOException("This mod has no data folders.");
        return new ArrayList<>(result);
    }
    static String layers(List<File> folders,boolean jp) throws IOException {
        if(folders==null || folders.isEmpty())return "";
        LinkedHashSet<String> layers=new LinkedHashSet<>();
        for(File folder:folders){
            if(folder==null || !folder.isDirectory())continue;
            if(!DmlConfig.parse(folder).enabled)continue;
            for(File root:roots(folder,jp)) layers.add(root.getAbsolutePath());
        }
        String value=String.join(":",layers);
        if(value.getBytes("UTF-8").length>MAX_PATH) throw new IOException("Too many active data folders. Disable some mods.");
        return value;
    }
}

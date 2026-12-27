package org.megamix.launcher;

import java.io.*;
import java.nio.file.*;
import java.util.*;
import java.util.regex.*;

/** File data only. Switch RomFS and the data directories used by MM+ mods. */
final class ModPacks {
    static final int MAX_PATH = 65535; // heap-allocated overlay string in hle_fs.c
    static final String DEFAULT_EXTERNAL_MODS = "/storage/emulated/0/DivaMixPlus/mods";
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
        if(base.getPath().contains(":")) throw new IOException("Mod folder path cannot contain ':'.");
        for(String sub:dirs) {
            String path=sub.replace('\\','/');
            if(path.startsWith("/") || path.contains(":") || Arrays.asList(path.split("/")).contains(".."))
                throw new IOException("Invalid mod include path.");
            File dir=new File(base,path).getCanonicalFile();
            if(!dir.toPath().startsWith(base.toPath())) throw new IOException("Mod include leaves this folder.");
            File jp=new File(dir,"rom_steam"),en=new File(dir,"rom_steam_en");
            boolean matched=false;
            File romfs=null;
            for(File candidate:new File[]{new File(dir,"romfs"),new File(dir,"RomFS")}) {
                if(hasRomDir(candidate)) { romfs=candidate; break; }
            }
            if(romfs!=null) {
                File root=romfs.getCanonicalFile();
                if(!root.toPath().startsWith(base.toPath()) || root.getPath().contains(":"))
                    throw new IOException("Choose a mod containing rom, romfs, rom_steam or rom_steam_en.");
                result.add(root);
                matched=true;
            } else {
                for(File candidate:new File[]{japanese?jp:en,japanese?en:jp,dir}) {
                    if(!hasRomDir(candidate)) continue;
                    File root=candidate.getCanonicalFile();
                    if(!root.toPath().startsWith(base.toPath()) || root.getPath().contains(":"))
                        throw new IOException("Choose a mod containing rom, romfs, rom_steam or rom_steam_en.");
                    result.add(root);
                    matched=true;
                }
            }
            if(!matched)
                throw new IOException("Choose a mod containing rom, romfs, rom_steam or rom_steam_en.");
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

    /** Strictly read-only check whether a folder is a valid unpacked mod directory. */
    static boolean isValidModDir(File dir) {
        if (dir == null || !dir.isDirectory() || dir.getAbsolutePath().contains(":")) return false;
        if (hasRomDir(dir)) return true;
        for (String sub : new String[]{"romfs", "RomFS", "rom_steam", "rom_steam_en"}) {
            if (hasRomDir(new File(dir, sub))) return true;
        }
        if (ModuleLibrary.findFile(dir, "config.toml") != null) {
            try {
                return !roots(dir, false).isEmpty();
            } catch (IOException ignored) {
                return false;
            }
        }
        return false;
    }

    /** Strictly read-only scan of an external mods root directory. Never writes to disk. */
    static List<File> discoverExternal(File externalRoot) {
        List<File> found = new ArrayList<>();
        if (externalRoot == null || !externalRoot.isDirectory()) return found;
        File[] children = externalRoot.listFiles();
        if (children == null) return found;
        for (File child : children) {
            if (child.isDirectory() && !child.getName().startsWith(".") && isValidModDir(child)) {
                found.add(child);
            }
        }
        found.sort((a, b) -> a.getName().compareToIgnoreCase(b.getName()));
        return found;
    }

    /** Resolve enabled external mod directories in priority order without copying or writing. */
    static List<File> resolveExternalEnabled(File externalRoot, List<String> orderNames, Set<String> disabledNames) {
        List<File> discovered = discoverExternal(externalRoot);
        Map<String, File> byName = new LinkedHashMap<>();
        for (File f : discovered) byName.put(f.getName(), f);
        List<File> ordered = new ArrayList<>();
        Set<String> placed = new HashSet<>();
        if (orderNames != null) {
            for (String name : orderNames) {
                File f = byName.get(name);
                if (f != null && placed.add(name)) ordered.add(f);
            }
        }
        for (File f : discovered) {
            if (placed.add(f.getName())) ordered.add(f);
        }
        List<File> enabled = new ArrayList<>();
        for (File f : ordered) {
            if (disabledNames != null && disabledNames.contains(f.getName())) continue;
            try {
                if (!DmlConfig.parse(f).enabled) continue;
            } catch (IOException ignored) {
                continue;
            }
            enabled.add(f);
        }
        return enabled;
    }
}

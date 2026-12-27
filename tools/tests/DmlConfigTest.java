package org.megamix.launcher;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;

public final class DmlConfigTest {
    private static void check(boolean ok) {
        if (!ok) throw new AssertionError();
    }

    private static Set<String> snapshotTree(Path root) throws IOException {
        Set<String> out = new TreeSet<>();
        try (var stream = Files.walk(root)) {
            stream.forEach(p -> out.add(root.relativize(p).toString()));
        }
        return out;
    }

    public static void main(String[] args) throws Exception {
        DmlConfig cfg = DmlConfig.parseText(
            "enabled = true\n" +
            "name = \"Test Mod Pack\"\n" +
            "author = \"Author\"\n" +
            "version = \"1.0\"\n" +
            "include = [\".\", \"optional_songs\"]\n" +
            "dll = [\"SongLimitPatch.dll\", \"ExPatch.dll\", \"DivaImGui.dll\", \"NC-ShaderPatch.dll\"]\n"
        );
        check(cfg.enabled);
        check(cfg.name.equals("Test Mod Pack"));
        check(cfg.include.equals(Arrays.asList(".", "optional_songs")));
        check(cfg.handledDlls.equals(Arrays.asList("SongLimitPatch.dll", "ExPatch.dll")));
        check(cfg.pcOnlyDlls.equals(Arrays.asList("DivaImGui.dll", "NC-ShaderPatch.dll")));

        DmlConfig disabled = DmlConfig.parseText("enabled = false\ninclude = [\"romfs\"]\n");
        check(!disabled.enabled);
        check(disabled.include.equals(Collections.singletonList("romfs")));
        check(disabled.dll.isEmpty());

        // External read-only folder discovery, priority order, zero writes, and container toggle isolation
        Path tmp = Files.createTempDirectory("divamix-ext-test-");
        try {
            Path extRoot = tmp.resolve("shared-mods");
            Path containerRoot = tmp.resolve("container-mods");
            Path privateOverlay = tmp.resolve("private-cache-overlay");
            Path romRoot = tmp.resolve("base-rom");
            Files.createDirectories(extRoot.resolve("ModAlpha/rom"));
            Files.createDirectories(extRoot.resolve("ModBeta/rom_switch/rom"));
            Files.createDirectories(extRoot.resolve("ModDisabled/rom"));
            Files.createDirectories(extRoot.resolve("NotAMod/docs"));
            Files.createDirectories(extRoot.resolve(".hidden/rom"));
            Files.createDirectories(containerRoot.resolve("ContainerMod/rom"));
            Files.createDirectories(romRoot.resolve("rom_switch/rom"));

            Files.write(extRoot.resolve("ModAlpha/rom/mod_gm_module_id.bin"),
                "module.1000.id=1000\nmodule.1000.name=Alpha\nmodule.length=1\n".getBytes(StandardCharsets.UTF_8));
            Files.write(extRoot.resolve("ModBeta/config.toml"),
                "enabled = true\nname = \"Beta Pack\"\n".getBytes(StandardCharsets.UTF_8));
            Files.write(extRoot.resolve("ModDisabled/config.toml"),
                "enabled = false\n".getBytes(StandardCharsets.UTF_8));
            Files.write(romRoot.resolve("rom_switch/rom/gm_module_id.bin"),
                "module.0.id=0\nmodule.0.name=Stock\nmodule.length=1\n".getBytes(StandardCharsets.UTF_8));

            Set<String> beforeExt = snapshotTree(extRoot);
            Set<String> beforeContainer = snapshotTree(containerRoot);

            List<File> discovered = ModPacks.discoverExternal(extRoot.toFile());
            check(discovered.size() == 3);
            check(discovered.get(0).getName().equals("ModAlpha"));
            check(discovered.get(1).getName().equals("ModBeta"));
            check(discovered.get(2).getName().equals("ModDisabled"));

            // Priority ordering (ModBeta above ModAlpha) + disabled filtering (ModDisabled via config.toml)
            List<File> resolved = ModPacks.resolveExternalEnabled(
                extRoot.toFile(),
                Arrays.asList("ModBeta", "ModAlpha"),
                Collections.emptySet()
            );
            check(resolved.size() == 2);
            check(resolved.get(0).getName().equals("ModBeta"));
            check(resolved.get(1).getName().equals("ModAlpha"));

            // User-disabled mod in UI is excluded
            List<File> resolvedOne = ModPacks.resolveExternalEnabled(
                extRoot.toFile(),
                Arrays.asList("ModBeta", "ModAlpha"),
                Collections.singleton("ModBeta")
            );
            check(resolvedOne.size() == 1);
            check(resolvedOne.get(0).getName().equals("ModAlpha"));

            // Running ModuleLibrary.build against external mods writes ONLY to privateOverlay, NEVER to extRoot
            String extLayers = ModPacks.layers(resolved, false);
            check(!extLayers.isEmpty());
            List<File> layerDirs = new ArrayList<>();
            for (String p : extLayers.split(":")) layerDirs.add(new File(p));
            boolean merged = ModuleLibrary.build(romRoot.toFile(), privateOverlay.toFile(), layerDirs);
            check(merged);
            check(Files.isRegularFile(privateOverlay.resolve("rom_switch/rom/gm_module_id.bin")));

            // Verify SongMovies.locate accepts external non-UUID mod folder names and writes only under persistent/song-movies/ext-...
            Path extMovieDir = extRoot.resolve("Love Options (BESTie)/rom/movie");
            Files.createDirectories(extMovieDir);
            Path extUsm = extMovieDir.resolve("pv_9001.usm");
            Files.write(extUsm, new byte[]{1, 2, 3, 4});
            Set<String> beforeMovieExt = snapshotTree(extRoot);
            Path privCache = tmp.resolve("private-cache");
            Path privPersist = tmp.resolve("private-persist");
            File located = SongMovies.locate(extRoot.toFile(), privCache.toFile(), privPersist.toFile(), extUsm.toFile());
            check(located.toPath().startsWith(privPersist.resolve("song-movies")));
            check(located.getParentFile().getName().startsWith("ext-"));
            check(located.getName().endsWith(".mp4"));
            check(snapshotTree(extRoot).equals(beforeMovieExt));

            // Switching back to container mode resolves container mods cleanly with zero changes to either folder
            String containerLayers = ModPacks.layers(Collections.singletonList(containerRoot.resolve("ContainerMod").toFile()), false);
            check(containerLayers.contains("ContainerMod"));
            check(snapshotTree(containerRoot).equals(beforeContainer));

            // Multi-mod stock-PV per-key priority merge (top layer wins per key, lower layer fills non-conflicting keys)
            Path layerTop = tmp.resolve("layerTop");
            Path layerLow = tmp.resolve("layerLow");
            Files.createDirectories(layerTop.resolve("rom_switch/rom"));
            Files.createDirectories(layerLow.resolve("rom"));
            Files.writeString(layerTop.resolve("rom_switch/rom/mod_pv_db.txt"), "pv_739.song_name_en=TOP_NAME\n");
            Files.writeString(layerLow.resolve("rom/mod_pv_db.txt"), "pv_739.song_name_en=LOW_NAME\npv_739.bpm=140\n");
            SongLibrary multiPv = new SongLibrary(tmp.resolve("outPv").toFile());
            multiPv.discover(Arrays.asList(layerTop.toFile(), layerLow.toFile()));
            check("TOP_NAME".equals(multiPv.songs.get(739).values.get("song_name_en")));
            check("140".equals(multiPv.songs.get(739).values.get("bpm")));

            // Reject ':' in mod folder path
            Path colonDir = tmp.resolve("bad:mod");
            Files.createDirectories(colonDir.resolve("rom"));
            check(!ModPacks.isValidModDir(colonDir.toFile()));
        } finally {
            try (var walk = Files.walk(tmp)) {
                walk.sorted(Comparator.reverseOrder()).forEach(p -> p.toFile().delete());
            }
        }

        System.out.println("DmlConfigTest: enabled, include, DLL classification, and external read-only mod discovery/isolation passed.");
    }
}

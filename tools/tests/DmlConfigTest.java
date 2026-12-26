package org.megamix.launcher;

import java.util.*;

public final class DmlConfigTest {
    private static void check(boolean ok) {
        if (!ok) throw new AssertionError();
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

        System.out.println("DmlConfigTest: enabled, include, and DLL classification passed.");
    }
}

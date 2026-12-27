package org.megamix.launcher;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.regex.*;

/** Lightweight DivaModLoader config.toml parser and DLL classifier. */
final class DmlConfig {
    private static final Set<String> NATIVE_DLLS = new HashSet<>(Arrays.asList(
        "songlimitpatch.dll",
        "expatch.dll",
        "highrefreshrate.dll",
        "moduletable.dll",
        "spritelimit.dll"
    ));

    final boolean enabled;
    final String name;
    final String author;
    final String version;
    final List<String> include;
    final List<String> dll;
    final List<String> handledDlls;
    final List<String> pcOnlyDlls;

    DmlConfig(boolean enabled, String name, String author, String version, List<String> include, List<String> dll) {
        this.enabled = enabled;
        this.name = name;
        this.author = author;
        this.version = version;
        this.include = Collections.unmodifiableList(include);
        this.dll = Collections.unmodifiableList(dll);
        List<String> handled = new ArrayList<>();
        List<String> pcOnly = new ArrayList<>();
        for (String d : dll) {
            String base = new File(d.replace('\\', '/')).getName().toLowerCase(Locale.ROOT);
            if (!base.endsWith(".dll")) base = base + ".dll";
            if (NATIVE_DLLS.contains(base)) handled.add(d);
            else pcOnly.add(d);
        }
        this.handledDlls = Collections.unmodifiableList(handled);
        this.pcOnlyDlls = Collections.unmodifiableList(pcOnly);
    }

    static DmlConfig parse(File folder) throws IOException {
        if (folder == null || !folder.isDirectory()) {
            return new DmlConfig(true, "", "", "", Collections.singletonList("."), Collections.emptyList());
        }
        File f = ModuleLibrary.findFile(folder, "config.toml");
        if (f == null || !f.isFile()) {
            return new DmlConfig(true, "", "", "", Collections.singletonList("."), Collections.emptyList());
        }
        if (f.length() > 262144) throw new IOException("Mod config is too large.");
        String text = new String(Files.readAllBytes(f.toPath()), StandardCharsets.UTF_8).replace("\ufeff", "");
        return parseText(text);
    }

    static DmlConfig parseText(String raw) throws IOException {
        if (raw == null || raw.trim().isEmpty()) {
            return new DmlConfig(true, "", "", "", Collections.singletonList("."), Collections.emptyList());
        }
        String top = raw.replaceAll("(?m)^[ \\t]*#.*$", "").split("(?m)^[ \\t]*\\[[A-Za-z_]", 2)[0];
        boolean enabled = !Pattern.compile("(?m)^\\s*enabled\\s*=\\s*false\\b").matcher(top).find();
        String name = parseString(top, "name");
        String author = parseString(top, "author");
        String version = parseString(top, "version");
        List<String> include = parseStringList(top, "include", Collections.singletonList("."), "include");
        if (include.isEmpty()) include = Collections.singletonList(".");
        List<String> dll = parseStringList(top, "dll", Collections.emptyList(), "dll");
        return new DmlConfig(enabled, name, author, version, include, dll);
    }

    private static String parseString(String text, String key) {
        Matcher m = Pattern.compile("(?m)^\\s*" + Pattern.quote(key) + "\\s*=\\s*(?:\"([^\"\\n]*)\"|'([^'\\n]*)')").matcher(text);
        if (!m.find()) return "";
        return m.group(1) != null ? m.group(1) : m.group(2);
    }

    private static List<String> parseStringList(String text, String key, List<String> fallback, String label) throws IOException {
        Matcher m = Pattern.compile("(?m)^\\s*" + Pattern.quote(key) + "\\s*=\\s*").matcher(text);
        if (!m.find()) return fallback;
        String input = text.substring(m.end());
        if (input.startsWith("\"") || input.startsWith("'")) {
            Matcher single = Pattern.compile("^(?:\"([^\"\\n]*)\"|'([^'\\n]*)')").matcher(input);
            if (!single.find()) throw new IOException("Unsupported " + label + " value in config.toml.");
            return Collections.singletonList(single.group(1) != null ? single.group(1) : single.group(2));
        }
        if (!input.startsWith("[")) throw new IOException("Expected an " + label + " list in config.toml.");
        Matcher item = Pattern.compile("\\s*(?:#[^\\n]*\\n\\s*)*(?:\\]|(?:\"([^\"\\n]*)\"|'([^'\\n]*)')\\s*(,|(?=\\])))").matcher(input);
        List<String> items = new ArrayList<>();
        int i = 1;
        for (;;) {
            if (!item.region(i, input.length()).lookingAt()) throw new IOException("Unsupported " + label + " list in config.toml.");
            if (item.group(3) == null) break;
            items.add(item.group(1) != null ? item.group(1) : item.group(2));
            i = item.end();
        }
        return items;
    }
}

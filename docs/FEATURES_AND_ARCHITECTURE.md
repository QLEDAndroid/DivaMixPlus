# DivaMix+ Fork — Features & Architecture (M1–M12.2)

## Target Baseline

| Property | Value |
| --- | --- |
| Game target | US Nintendo Switch *Hatsune Miku: Project DIVA Mega Mix* (`01001CC00FA1A000`) v1.0.6 |
| Verified `main` build ID | `179265bd41f7781dac979e7770201124` (`file_image_len=0xce8000`, `image_size=0xbea10000`, `data_off=0xc9d000`, `text_end=0x9fad40`) |
| Native host base | `shirai91/nx2android` `v0.5.0` (Android arm64, NDK r27c, minSdk 29, targetSdk 35) |
| Reference test device | Xiaomi Pad 6 (`2880×1800` @ 309 dpi, 16:10), Snapdragon 870 / Adreno 650, Turnip T31v2, Android 14 (1080p 60 FPS) |
| Dev / Public Fork package IDs | `xyz.divamix.meow.dev` (*DivaMix+ Dev*) and `xyz.divamix.meow.mmplus` (*DivaMix+ MM+*, side-by-side with `xyz.divamix.meow`) |

---

## MM+ Mod Compatibility Pipeline (Java + `hle_fs.c`)

All launcher-side mod preparation writes merged outputs into the app's disposable private `cache/song-overlay` directory (highest priority in `DM_ROMFS_OVERLAY`), leaving user mod folders strictly untouched:

- **Zero-reinstall pack auto-detection (`PreparedGame.java`):** `PreparedGame.folder(Context)` automatically scans `GameStorage.root(c)` for an existing valid `pack-[0-9a-f-]{36}` directory when `preparedDir` is unset or missing, persisting it to SharedPreferences `"library"`.
- **Native filesystem overlay (`tools/diva_plugin.py` → `nxnative/dm/host/hle_fs.c`):**
  - **High-capacity overlay stack (M8C):** Heap-allocated `char *overlay` (`strdup`) via `diva_set_overlay()` with a single boot log (`[DivaMix+] mounted %d overlay layers`), and dynamic `dir_snapshot()` array (`calloc(256)` + `realloc` doubling) supporting 256+ mod layers.
  - **Fast-path layer skip (M8A):** `layer_has_top_icase()` checks the layer's `dir_index` top-level directory before attempting `root_path` / `root_path_icase`, avoiding redundant filesystem lookups across large mod stacks.
  - Case-insensitive segment fallback inside `DM_ROMFS_OVERLAY` layers so Windows/MM+ mixed-case assets load cleanly on Android ext4/f2fs.
  - AOC (DLC) overlay interception checks `DM_ROMFS_OVERLAY` before `aoc/` mounts so mods can override `dlc*_pv_db.txt` and DLC assets.
  - `strcasecmp` deduplication in `dir_snapshot()` prevents duplicate directory listings across mixed-case layers.
- **DivaModLoader `config.toml` support (`DmlConfig.java`):** Parses `enabled`, `name`, `author`, `version`, `include`, and `dll` (case-insensitive `config.toml` lookup, null/empty-`include` guards). Classifies natively covered DLLs (`SongLimitPatch.dll`, `ExPatch.dll`, `HighRefreshRate.dll`, `ModuleTable.dll`, `SpriteLimit.dll`) vs. PC-only DLLs (logged non-fatally while still mounting `rom/` assets).
- **Mod layer resolution (`ModPacks.java`):** Case-insensitive `rom`/`rom_switch`/`rom_switch_en`/`rom_ps4` detection, `LinkedHashSet` deduplication, and `DM_ROMFS_OVERLAY` **65,535-byte** (`MAX_PATH`) length guard matching heap-allocated `mount_t.overlay`.
- **Automatic DB, FARC & StrArray merger (`ModuleLibrary.java`):**
  - Key-value text DBs (`gm_module_id.bin`, `gm_customize_item_id.bin` + `mod_*`): merges by ID (top enabled mod wins) and emits keys in strict ASCII-lexicographical order (`String::compareTo`) required by Project DIVA's binary search.
  - Character item FARCs (`chritm_prop.farc`, `*itm_tbl.farc` + `mod_*`): case-insensitive `findDir` discovery (supports uppercase `ROM/`), `FArC` (gzip, `alignment=1`) / `FArc` round-trip merge.
  - Binary asset DBs (`tex_db.bin`, `obj_db.bin`, `spr_db.bin` + `mod_*`/`mdata_*`): deduplicated Switch little-endian merge supporting the expanded 32,768 spriteset range (`packedInfo` 15-bit `setIndex` + bit-31 `isTex`).
  - `StrArray` pre-parser: reads `mod_str_array.toml` / `str_array.toml` across mods and emits `rom/lang2/divamix_str_array.tsv` so native C performs zero TOML parsing.
- **Cover / vocal merger (`CoverLibrary.java`):** Merges `another_song.*` overrides across `pv_db.txt`, `dlc*_pv_db.txt` (case-insensitive, normalized lowercase), and `mod_pv_db.txt` with accurate `.length`.
- **Wide song library & stock-PV overrides (`SongLibrary.java`, `SongSprites.java`):**
  - Lifted 150-song and 999 PV ID caps, aligned with 32,768 spritesets and isolated per-pack save profiles.
  - Case-insensitive multi-layer asset resolution across the mod's own folder, all enabled layers, base `RomFS`, and active `aoc/<num>/` directories.
  - `mod_pv_db.txt` entries targeting existing stock PV IDs merge cleanly onto the base entry without allocating duplicate `833+` slots.
- **External mod video conversion (`SongMovies.java`):** Supports both container UUID packs (`song-movies/<uuid>`) and non-UUID external mod folders (`song-movies/ext-<digest>`), caching converted `.mp4` videos strictly inside the app's private `no_backup/song-movies/` directory with zero writes to external mod folders.
- **Active DLC preservation & count banner (`InstalledDlc.java`, `Library.java`, `desktop.js`):**
  - `InstalledDlc.restoreInactiveIfUnmanaged(File game)` preserves `aoc/` packs when no SharedPreferences ROM selections exist (e.g., renamed prepared folders) and automatically restores any numeric packs previously moved to `inactive-dlc/`.
  - `InstalledDlc.countActive(File game)` counts active numeric `aoc/` packs (`[0-9]{1,4}`) and surfaces `"Base game installed · <N> DLC packs active."` (or singular / `"No DLC packs installed."`) in **Settings → ROM**.

---

## Native ARM64 Hooks & Patches (`trial/plugin.inc`)

### Hook Infrastructure
- **`diva_alloc_near`:** Probes 64 KB-aligned addresses within `±96 MiB` of `m->base` (`MAP_FIXED_NOREPLACE` with fallback) so `hook_page` (32 KiB, `hook_cap=32768`) is always within ARM64 `±128 MiB` `B` range despite Android ASLR. Logs `[DivaMix+] hook_page used %zu / %zu bytes` before `mprotect(..., PROT_READ | PROT_EXEC)`.
- **`diva_emit_reloc` & `diva_emit_mov64`:** Relocates `ADRP` and `ADR` into 48-bit (or 64-bit TBI/MTE-safe 4-instruction) `movz`/`movk` sequences.
- **`diva_hook_trampoline`:** Relocates non-PC-rel / `ADRP` / `ADR` / `B` entry instructions; safely skips (`return 0` + log) on unhandled PC-relative instructions (`CBZ`, `CBNZ`, `TBZ`, `TBNZ`, `B.cond`, `LDR literal`, `BL`).
- **`diva_hook_inline`:** Saves and restores caller-saved SIMD/FP registers (`q0..q7`), all GPRs (`x0..x30` + original `SP`), and `NZCV` flags around C callbacks, and skips safely on unhandled PC-relative displaced instructions.

### Verified US 1.0.6 Patches & Hooks

| Feature | US 1.0.6 `main` Offset(s) | Upstream Source | Default / Kill-Switch / Toggle |
| --- | --- | --- | --- |
| `pv_db` lyric limit (`150 → 1000`) | `0x4c3a18` (`DCHANGE`) | MMSP `patches.hpp` | Default ON |
| AET effects limit (`83 → 256`) | `0x17b610` (`cmp w9, #255`) | MMSP `patches.hpp` | Default ON |
| Module & Customize ID cap removal + `ng=1` hair fix | `0x0c4d58`, `0x0c8250..0x0c8260`, `0x0c4c2c`, `0x0c6b90`, `0x0c706c`, `0x0c72c8`, `0x76d8c4`, `0x519ba0`, `0x519bb0`, `0x3bbf70` | MMSP `patches.hpp` | Default ON |
| Spriteset limit (`4096 → 32768`) + `SpriteFixupHook` | `0x61c91c` inline + 13 insns (`0x1dd128`, `0x618d6c`, `0x61c3a8`, `0x61c43c`, `0x61c508`, `0x618df8`, `0x618dfc`, `0x618f90`, `0x61ddd4`, `0x614e20`, `0x6150d0`, `0x61c404`, `0x61c47c`) | MMSP `SpriteLoader.cpp` | Default ON (`DIVAMIX_DISABLE_SPRITE_32K`) |
| `StrArray` custom names | `0x15d110`, `0x15d380`, `0x21c970` + 6 sites (`0x3c3fd8`, `0x3bbda0`, `0x3b5b1c`, `0x3db664`, `0x3b76fc`, `0x3d9bd4`) | MMSP `StrArray.cpp` | Default ON (`DIVAMIX_DISABLE_STR_ARRAY`) |
| `PvLoader` unlimited song IDs | `0x4c1180`, `0x4c1190`, `0x4c1260`, `0x4c1338` + 22 insn edits (`0x4c1264..0x4c1344`, `0x5d1bd8..0x5d2a38`, `0x85c974..0x85d91c`) | MMSP `PvLoader.cpp` | Default ON (`DIVAMIX_DISABLE_PV_LOADER`) |
| `SpriteDrawLimitPatch` (null-safe `diva_spr_vtx_at`) | `0x6154c0`, `0x615520`, `0x617e40`, `0x6124b4`, `0x6155dc`, `0x615788`, `0x6157a4`, `0x619938`, `0x61a0f8`, `0x61a5f0`, `0x61a6b8` | MMSP `SpriteDrawLimitPatch.cpp` | Default ON (`DIVAMIX_DISABLE_STABILITY_PATCHES`) |
| `AetDB` 56-byte ARM64 `AetSetEntry` fix | `0x1e2540` + `0x1e1188`, `0x1e292c..0x1e2940` | MMSP `AetDB.cpp` | Default ON (`DIVAMIX_DISABLE_STABILITY_PATCHES`) |
| `PvLyric` 75-byte cutoff removal | `0x058930`, `0x175ebc` | MMSP `PvLyric.cpp` | Default ON (`DIVAMIX_DISABLE_STABILITY_PATCHES`) |
| Loading Screens clobber fix | `0x9ae20`, `0x9b0d8` | MMSP `patches.hpp` | Default ON (`DIVAMIX_DISABLE_STABILITY_PATCHES`) |
| Remove `pv_weight` limit | `0x678ef8` (verified `0x910ac821` → `nop`), `0x678f84` → `nop` | IPSwitch `1.0.6 ENG.pchtxt` | Default ON (`DIVAMIX_DISABLE_PV_WEIGHT_FIX`) |
| Restore cut song (Saturation, PV 207) | `0x5d1a64`/`0x5d1a68`, `0x5d28b0`/`0x5d28b4` | MMSP `patches.hpp` / IPSwitch | Default ON (`DIVAMIX_DISABLE_SATURATION`) |
| `OpdMakerFix` hair/cloth physics fix | `0x480040`, `0x4800c0`, `0x480080`, `0x524bf0`, `0x1eef50`, `0x037480` (bounds-checked `motion_id < 4096`, clears `diva_opd_last_player` on close, calls `diva_orig_opd_ctrl` trampoline) | MMSP `OpdMakerFix.cpp` | Default ON (`DIVAMIX_DISABLE_OPD_FIX`) |
| Background music videos (`backMV`) | `0x4cadf8` (`ClearMovieSurfaceFrontInlineHook`) | MMSP `patches.hpp` | Default OFF; live toggle (`g_diva_back_mv`, `DIVAMIX_BACK_MV`) |
| Arcade facial expressions (Future Tone) | `.rodata` tables `0xb12cec` (11), `0xb27d34` (26), `0xb12da4` (9) | IPSwitch `1.0.6 ENG.pchtxt` | Default OFF (`DIVAMIX_FT_EXPRESSIONS`, applies on restart) |
| `AutoPlay` charts (watch mode) | `0x1b7750`, `0x1b77a0`, `0x1aef20` (`GetHitState`, `[-0.032f, +0.016f]` hit window, single-slide flick SFX via `sound::PlaySoundEffect` at `0x607dc0`, `diva_valid_ptr` + 128-node guards) | MMSP `AutoPlay.cpp` + `nc/game/game.cpp` | Default OFF; live toggle (`diva_autoplay_get`/`diva_autoplay_set`, `DIVAMIX_AUTOPLAY`) |
| `MemoryHooks` (pool unification + TexDb/ObjDb sort) | `sdk` `NumberLineAllocator` BestFit + `main` pool rescue hooks | MMSP `MemoryHooks.cpp` | Opt-in OFF (`DIVAMIX_ENABLE_MEMORY_HOOKS`) |
| `SaveDataSystem` (`>= 1000` IDs to `DivaModData.dat`) | Score/module/customize save hooks | MMSP `SaveDataSystem.cpp` | Opt-in OFF (`DIVAMIX_ENABLE_EXT_SAVE`) |

---

## PlayStation Controls, Touch Layout & Live Pause Menu

- **Anti-aliased PlayStation theme atlases (`tools/gen_ps_theme.py`):** Generates 4× supersampled `tablet_ps.png` and `phone_ps.png` (matching stock border stroke, translucent dark fill, and corner radius) with crisp sans-serif `L2`/`L1`/`R1`/`R2` pills and accented `△` (green), `○` (red), `×` (blue), `□` (pink) icons.
- **Strict symmetric multi-aspect geometry (`tools/diva_controls.py` `diva_responsive_box`):**
  - Enforces exact left-right mirror symmetry across `x = 0.5`, uniform shoulder dimensions, 1:1 circular face buttons and analog sticks, and zero bounding-box overlaps across `21:9` (`2400×1080`), `16:9` (`1920×1080`), `16:10` (`2880×1800`), and `4:3` (`2048×1536`).
  - Verified by `tools/tests/tablet_layout.py` (including hit-test == render rect parity, 1:1 circular pixel deflection, 10% deadzone, and multi-touch pointer release/cancel isolation).
- **Touch drift & focus-loss hardening (`tools/diva_controls.py` → `overlay_layout.h` & `front_android.c`):**
  - Fixed-stick center anchor `(b[0], b[1])` when half-screen stick zone is OFF (preventing rim-touch drift).
  - `10%` radial deadzone (`0.10f`) with smooth `[0.10..1.0] → [0..1.0]` rescaling and uniform pixel radius `fminf(b[2], b[3])`.
  - `diva_clear_touch_state()` hard-zeroes sticks, buttons, `g_knob`, and `g_ptr_ctl` on `go_background()` (`on_pause`) and `on_window_focus(..., 0)`, plus full pointer cleanup on `ACTION_CANCEL` / final `ACTION_UP`.
- **Zero-leak live Vulkan theme reload & thread-safe flag:**
  - `int diva_ps_layout_active(void)` reads `_Atomic int g_diva_ps_layout` (no concurrent `setenv`/`unsetenv`).
  - `dm_overlay_theme_reload()` increments `g_theme_gen`; `ov_theme_upload()` waits for `vkDeviceWaitIdle`, destroys old `VkImage`/`VkImageView`/`VkDeviceMemory`/staging `VkBuffer` and CPU buffers, and reuses the existing `VkDescriptorSet` so `g_ov.pool` never exhausts.
- **Native Pause Menu 1-tap Auto-play & Quick Settings (`tools/diva_plugin.py`, `app/src/main/assets/plugin.js`, `PluginSettings.java`):**
  - **`Pause Menu → Game`:** Adds a direct 1-tap **`Auto-play [ Off | On ]`** segmented row (`OVM_AUTOPLAY`) right below `Mode` in the first 5 visible rows (no scrolling required), wired to `diva_autoplay_get()` / `diva_autoplay_set()`.
  - **`Pause Menu → Game → Graphics → Quick Settings`:** Opens the in-game **`Quick`** tab with instant live switches synced to `PluginSettings.configureLive(...)` and persisted to SharedPreferences:
    - `Auto-play charts (watch mode)`
    - `PlayStation button icons` (`Switch (X A B Y)` / `PlayStation (△ ○ × □)`)
    - `Play background music videos during songs`

---

## Zero-Copy External Mods Folder & Container Isolation (M7C / M7F.1)

- **Permission (`tools/build_dev_ci.py`):** Declares `android.permission.MANAGE_EXTERNAL_STORAGE` in the Dev manifest (`xyz.divamix.meow.dev`) so both Java and native `hle_fs.c` can read `/storage/emulated/0/...` directly without copying files.
- **Mutually exclusive mod source toggle (`PluginSettings.java` & `plugin.js`):**
  - **`App container (default)`:** Reads imported mods from private `files/data-mods/`.
  - **`Shared folder (read-only, no copy)`:** Scans a user-configurable external directory (default `/storage/emulated/0/DivaMixPlus/mods`, selectable via **`Browse…`**) via `ModPacks.discoverExternal` / `ModPacks.resolveExternalEnabled`.
  - Both modes are strictly mutually exclusive (no duplicate loading) and preserve independent priority/enable lists (`packs` vs. `externalPacks`) so switching back never deletes or alters either location.
- **Strict isolation guarantee:** The shared external folder is strictly read-only. All saves, shader caches, converted `.mp4` videos (`no_backup/song-movies/ext-<digest>`), and merged DB overlays (`cache/song-overlay`) remain strictly inside each app's own private container.

---

## Opt-In Root Shared Game Data (M9.1, `RootSharedData.java`)

- **Side-by-side only:** Active only when `getPackageName() != "xyz.divamix.meow"` (hidden in UI on original `xyz.divamix.meow`).
- **Explicit user action (`su --mount-master`):** Never runs `su` automatically unless the user clicks **Link original DivaMix+ data (Root)** in **Settings → Game** (or previously enabled `rootSharedGameData`).
- **Strict safety locks:**
  - Validates the discovered pack directory name against `^pack-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$` before any shell command.
  - Aborts if the target mountpoint already contains non-empty unmounted local files.
  - Bind-mounts `/data/media/0/Android/data/xyz.divamix.meow/files/<pack>` → `/data/media/0/Android/data/<our_pkg>/files/<pack>` so `no_backup/` (shader cache, `song-movies/`), `data-mods/`, and SharedPreferences remain completely isolated.
  - **Unlink (`rmdir`-only):** Runs `umount -l`, verifies `/proc/mounts`, and removes the empty mountpoint using `rmdir` only (never `rm -rf`).

---

## Graphics, `Record PV`, Offline `Render PV` & Instant-Boot Cache (M10–M12.2)

- **MM+ ModuleLibrary Parity & Instant-Boot Cache (`ModuleLibrary.java`, `PluginSettings.java`):**
  - Mirrors merged `tex_db.bin` / `obj_db.bin` to `rom/objset/` alongside `rom_switch/rom/objset/`, uses unsigned `maxId` comparison/formatting for FNV-1a IDs, and enforces lowercase `SprSet.file` in `mergeSprDbBytes()`.
  - `PluginSettings.prepareLibrary()` computes `.divamix_cache_fp` + `.divamix_cache_meta` to skip redundant `ModuleLibrary.build()` on unchanged launches while preserving `ModuleLibrary:` playtest diagnostics (`PlaytestLog.nativeSummary()` cap `12000`).
- **Zero-Overhead Graphics (`tools/mali_present.py`):**
  - Mali/Adreno present polish, SGSR 1.0 edge-directed upscaling, and recording status indicator with zero idle overhead.
- **`Record PV` & Offline Deterministic `Render PV` (`tools/diva_record.py`, `PvRecorder.java`, `plugin.js`):**
  - **`Record PV` (`OVM_RECORD`):** Offscreen Vulkan staging (`2` slots, `VkImageBlit` + BT.709 NEON YUV420 + `MediaCodec` H.264/HEVC + AAudio SPSC tap) with `0.00 ms` idle overhead and zero idle VRAM allocation when off.
  - **`Render PV` (`OVM_RENDER_PV`):** Offline deterministic master mode (up to `1440p` / `50 Mbps`, `AVCLevel51`), locking `hle_os.c` `dm_detclock_set_runtime` to exact `1/60 s` per game frame, muting live speaker output while pulling exact `800` stereo frames per frame, bypassing `pace_drop_take()` and `period < 0` redraws, guarding `hle_audio.c` watchdog, and upscaling via SGSR 1.0.
  - **`Remove PV watermark` (`noWatermarks` → `DIVAMIX_NO_WATERMARKS`):** Exposed under Launcher → **Record** (zeros `0xac9e1a` / `0xab7545` in `trial/plugin.inc`).

# DivaMix+ Fork — Workflow, Verification & Roadmap

## 3-Branch Git Strategy

| Branch | Purpose |
| --- | --- |
| `main` | Untouched mirror of `RE4LeonMeow/DivaMixPlus:main` for clean upstream syncs. |
| `mmplus-mod-compat` | Active development branch with Linux Dev CI (`.github/workflows/dev-build.yml`, `tools/build_dev_ci.py`) producing side-by-side `xyz.divamix.meow.dev` prereleases. |
| `master` | Clean upstream-ready PR branch off `main` without fork-only Dev CI files, with `MANAGE_EXTERNAL_STORAGE` placed directly in `trial/AndroidManifest.xml`. |

---

## 3-App On-Device Setup

| App | Package ID | Role |
| --- | --- | --- |
| Original upstream DivaMix+ | `xyz.divamix.meow` | Untouched upstream 1.01 release (signed with upstream key). |
| Public Fork (`v1.01-mmplus`) | `xyz.divamix.meow.mmplus` | Clean public fork build (*DivaMix+ MM+*) with persistent fork signing key. |
| Dev Build (CI Release `dev`) | `xyz.divamix.meow.dev` | Side-by-side nightly/milestone test build (*DivaMix+ Dev*). |

- **Zero-reinstall game pack sharing:** Rename or copy the prepared pack under `/storage/emulated/0/Android/data/<pkg>/files/pack-<uuid>/` (containing base game + 1.0.6 update + `aoc/` DLCs). `PreparedGame.folder()` auto-detects the existing `pack-*` directory on launch, and **Settings → ROM** confirms `"Base game installed · <N> DLC packs active."`
- **Zero-copy shared mods folder:** Place unpacked MM+ mods in `/storage/emulated/0/DivaMixPlus/mods/` and select **Settings → Game & Mods → Mods → Mod source: Shared folder (read-only, no copy)** + **Grant storage access**. Saves, shader caches, and merged overlays stay isolated inside each app's private container.
- **Android signing key note:** APKs signed with different keys cannot overwrite each other in place. Keep upstream synced into the fork branch and always rebuild with the persistent signing keystore so updates install cleanly over previous builds.

---

## CI, Persistent Signing & Verification Gates

- **GitHub Actions CI (`.github/workflows/dev-build.yml` + `tools/build_dev_ci.py`):**
  - Triggers on `push` to `mmplus-mod-compat` (Dev prerelease `dev`: `xyz.divamix.meow.dev`, `DivaMixPlus-Dev.apk`), `v*` tags (Public Fork release: `xyz.divamix.meow.mmplus`, `DivaMixPlus-1.01-mmplus.apk`, `prerelease: false`), and `workflow_dispatch`.
  - Builds `libdmhost.so`, `libdivashader.so`, adrenotools libs, `classes.dex`, `resources.apk`, and the signed APK.
  - **Persistent signing:** Decoded from `DEV_KEYSTORE_B64` / `DEV_KEYSTORE_PASS` / `DEV_KEY_ALIAS` / `DEV_KEY_PASS` secrets. Expected `apksigner verify --print-certs` SHA-256 digest:
    ```text
    39f72a3585d957e87ff2be673d18fa51b10625d645268a5f5be9404f6f102dff
    ```
  - **Monotonic `versionCode`:** `10000 + int(GITHUB_RUN_NUMBER)` (`10032` as of M8C), guaranteeing Android treats every new build as an in-place upgrade.
- **Mandatory local verification gates before pushing code changes:**
  1. **6 standalone Java unit tests** (`tools/tests/`): `PadBindingsTest`, `DmlConfigTest`, `ModuleLibraryTest`, `PackCopyTest`, `SaveArchiveTest`, `RcStorageTest`.
  2. **Touch layout & stick math tests:** `python3 tools/tests/tablet_layout.py` (symmetry, uniform shoulders, 1:1 circles, zero overlaps across 4 aspect ratios, hit/render parity, 10% deadzone, multi-touch release/cancel).
  3. **Python & JS syntax + Branding hash guard:** `node --check app/src/main/assets/plugin.js`, `python3 -m py_compile tools/diva_controls.py tools/diva_plugin.py tools/build_dev_ci.py`, and `build_dev_ci.verify_branding_assets()`.
  4. **Upstream host patch dry-run:** Run `build_dev_ci.apply_host_patches(...)` against a clean shallow clone of `shirai91/nx2android` `v0.5.0` → `PATCH_DRY_RUN_OK`.

---

## Hard Guardrails

- **Public repository hygiene:** NEVER commit or upload game ROMs, NSP/XCI dumps, `prod.keys`, `title.keys`, game-derived binaries, or copyrighted assets.
- **Zero guessed offsets:** Every ARM64 address and instruction word in `trial/plugin.inc` MUST be verified against upstream `lsmsmx/MikuMikuSwitchPlugin`, `oocyberkevinoo/IPSwitch-MegaMix-Patches`, or `MMPlusMods` for US 1.0.6 (`build_id 179265bd41f7781dac979e7770201124`) and guarded with instruction/bounds checks + boot logs.
- **Plain-English UI:** Keep all launcher and in-game labels in clear, user-friendly English (zero C++ or internal hook jargon).

---

## Completed Milestones (`M1`–`M8C`)

| Milestone | Commit | Summary |
| --- | --- | --- |
| **M1** | `d4b84be` | Linux Dev CI (`xyz.divamix.meow.dev`), `PreparedGame` auto-detect, `hle_fs.c` case-insensitive + AOC overlay |
| **M2** | `1195c56` | `ModuleLibrary` (ASCII-sorted DBs, FArC `alignment=1`, binary asset DBs), `CoverLibrary` `another_song` merger, `dir_snapshot` dedup |
| **M3** | `6ad0c3e` | Verified US 1.0.6 lyric limit (`1000`) & AET effects (`256`) patches, first signed `DivaMixPlus-Dev.apk` |
| **M4** | `1e522a6` | Spriteset `4096 → 32768` + `SpriteFixupHook`, module/customize ID cap removal + `ng=1` hair fix |
| **M5** | `e83b260` | AET `w9` hotfix, `DmlConfig` (`config.toml`), `StrArray` injection, `PvLoader` unlimited song IDs |
| **M6** | `bc7ed65`–`cea8c0d` | PlayStation layout (touch + gamepad), opt-in `MemoryHooks`/`SaveDataSystem`, `SpriteDrawLimitPatch`/`AetDB`/`PvLyric`, `±96 MiB` `diva_alloc_near` |
| **M6.5–6.7** | `1283438`, `d943eeb`, `56dd721` | ARM64 stub/reloc fixes, `assets/` APK packaging, `StrArray`/`PvLoader` crash fixes, plain-English Speed labels |
| **M6.8–6.9** | `b74ecbe`, `5e9e949` | Persistent Dev keystore + monotonic `versionCode`, 4× supersampled PlayStation atlases (`gen_ps_theme.py`), strict symmetric tablet layout |
| **M7A** | `e72b5bf` | Touch stick center/deadzone/focus-loss drift fixes + `OpdMakerFix`, `pv_weight`, Saturation 207, `backMV`, FT expressions, `AutoPlay` |
| **M7B** | `b9e34ec` | Fixed `AutoPlay` hook (`0x1aef20` `GetHitState`) & `pv_weight` (`0x910ac821`), SIMD/NZCV inline hook preservation, in-game live `Quick` tab + zero-leak Vulkan theme reload, Java mod pipeline audit |
| **M7C** | `6cd1835` | Zero-copy read-only shared mods folder mode (`/storage/emulated/0/DivaMixPlus/mods`), `MANAGE_EXTERNAL_STORAGE`, container toggle |
| **M7D / M7D.1** | `7e4e587`, `5995e8b` | `OpdMakerFix` bounds/re-entrancy hardening, `SpriteDrawLimitPatch` null guard, thread-safe `diva_ps_layout_active()`, uppercase `ROM/` FARC merge, `AutoPlay` 30/60 FPS window, active DLC count banner, `Branding.ASSETS` SHA-256 sync + CI guard |
| **M7F / M7F.1** | `31a5808`, `60bda01` | `InstalledDlc.restoreInactiveIfUnmanaged` (renamed-folder DLC preservation), `SongLibrary` stock-PV override & multi-layer/`RomFS`/`aoc/` asset resolution, `SongMovies.locate` support for external non-UUID mods |
| **M7G.1–7G.2** | `ee51cec`, `4909c0d` | Single-slide flick SFX via `sound::PlaySoundEffect` (`0x607dc0`), exported `diva_autoplay_get`/`diva_autoplay_set`, 1-tap `Auto-play [ Off \| On ]` row in `Pause Menu → Game` (`OVM_AUTOPLAY` under `Mode`), restored `Graphics` / `Quick Settings` |
| **M8A** | `3005cda` | `layer_has_top_icase()` fast-path mod overlay I/O, `AutoPlay` OFF instant-forward in `diva_autoplay_hit()`, `nx2android v0.5.0` descriptor-reuse audit (already optimal) |
| **M8B** | `c5f5934`, `bba0217` | US 1.0.6 HFR findings: experimental 90/120 FPS reverted to lock `30/60 FPS` baseline (Switch `60 Hz` fixed-timestep engine), preserved `diva_plugin_frame()` per-frame FT graphics check |
| **M8C** | `8d85881` | High-capacity mod overlay stack: heap-allocated `mount_t.overlay` (`strdup`) + single boot layer log, dynamic `dir_snapshot()` (256+ layers), `ModPacks.MAX_PATH = 65535`; verified & skipped `Mode2DNoMV`/`TheaterRestoration` (require exlaunch inline/trampoline runtime & external assets; `D_NOMV` already present) |
| **M9.1** | `v1.01-mmplus.1` | Deep-audit hardening (`h_fs_MountAoc` `g_lock`, `dir_snapshot` icase + dynamic `names`, `diva_thumbnails` `<=21`, `SpriteDrawLimitPatch` / `PvLoader` / `AutoPlay` / `MemoryHooks` / `SaveDataSystem` / JNI null guards, `ov_theme_upload` `ready > 0`, `InstalledDlc` / `SongLibrary` / `ModPacks` / `SongMovies` / `controls.js` / `plugin.js` fixes) + opt-in `RootSharedData.java` (`su --mount-master` bind-mount, `rmdir`-only unlink) |
| **M10–M11** | `b85db6c` | Zero-overhead Mali/Adreno graphics polish (`mali_present.py`), `Record PV` offscreen Vulkan staging + BT.709 NEON YUV420 + AAudio SPSC tap + `OVM_RECORD` pause menu (`diva_record.py`, `PvRecorder.java`) |
| **M11.9g–h** | `97dd177`–`87c413b` | `ModuleLibrary` `rom/objset/` DB mirror + unsigned `maxId` + `ModuleLibrary:` playtest log guarantee; `TexDb/ObjDb` sort hooks gated opt-in (`DIVAMIX_ENABLE_DB_SORT`), `PlaytestLog` cap raised to `12000` |
| **M12–M12.2** | `2634f75`–`mmplus-mod-compat` | `SprSet.file` lowercase guard, Instant-Boot Overlay Cache (`.divamix_cache_fp`/`.divamix_cache_meta`), Offline Deterministic `Render PV` (`OVM_RENDER_PV`, runtime 1/60 s guest clock lock, 800-sample audio lock, SGSR 1.0 upscale, up to 1440p/50 Mbps), `Remove PV watermark` toggle (`DIVAMIX_NO_WATERMARKS`), `spr_db.bin` log dedup |

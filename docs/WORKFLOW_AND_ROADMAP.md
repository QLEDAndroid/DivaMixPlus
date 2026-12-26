# DivaMix+ Fork — Workflow, Verification & Roadmap

## 3-Branch Git Strategy

| Branch | Purpose |
| --- | --- |
| `main` | Untouched mirror of `RE4LeonMeow/DivaMixPlus:main` for clean upstream syncs. |
| `mmplus-mod-compat` | Active development branch with Linux Dev CI (`.github/workflows/dev-build.yml`, `tools/build_dev_ci.py`) producing side-by-side `xyz.divamix.meow.dev` prereleases. |
| `master` *(planned)* | Clean upstream-ready PR branch off `main` without fork-only Dev CI files, with `MANAGE_EXTERNAL_STORAGE` placed directly in `trial/AndroidManifest.xml`. |

---

## 3-App On-Device Setup

| App | Package ID | Role |
| --- | --- | --- |
| Original upstream DivaMix+ | `xyz.divamix.meow` | Untouched upstream 1.01 release (signed with upstream key). |
| Public Fork *(planned)* | `xyz.divamix.meow.mmplus` | Clean fork build with persistent fork signing key. |
| Dev Build (CI Release `dev`) | `xyz.divamix.meow.dev` | Side-by-side nightly/milestone test build (*DivaMix+ Dev*). |

- **Zero-reinstall game pack sharing:** Rename or copy the prepared pack under `/storage/emulated/0/Android/data/<pkg>/files/pack-<uuid>/` (containing base game + 1.0.6 update + `aoc/` DLCs). `PreparedGame.folder()` auto-detects the existing `pack-*` directory on launch, and **Settings → ROM** confirms `"Base game installed · <N> DLC packs active."`
- **Zero-copy shared mods folder:** Place unpacked MM+ mods in `/storage/emulated/0/DivaMixPlus/mods/` and select **Settings → Game & Mods → Mods → Mod source: Shared folder (read-only, no copy)** + **Grant storage access**. Saves, shader caches, and merged overlays stay isolated inside each app's private container.
- **Android signing key note:** APKs signed with different keys cannot overwrite each other in place. Keep upstream synced into the fork branch and always rebuild with the persistent signing keystore so updates install cleanly over previous builds.

---

## CI, Persistent Signing & Verification Gates

- **GitHub Actions CI (`.github/workflows/dev-build.yml` + `tools/build_dev_ci.py`):**
  - Triggers on `push` to `mmplus-mod-compat` and `workflow_dispatch`.
  - Builds `libdmhost.so`, `libdivashader.so`, adrenotools libs, `classes.dex`, `resources.apk`, and `DivaMixPlus-Dev.apk`, publishing to GitHub Release tag `dev` (`prerelease: true`).
  - **Persistent Dev signing:** Decoded from `DEV_KEYSTORE_B64` / `DEV_KEYSTORE_PASS` / `DEV_KEY_ALIAS` / `DEV_KEY_PASS` secrets. Expected `apksigner verify --print-certs` SHA-256 digest:
    ```text
    39f72a3585d957e87ff2be673d18fa51b10625d645268a5f5be9404f6f102dff
    ```
  - **Monotonic `versionCode`:** `10000 + int(GITHUB_RUN_NUMBER)` (`10026` as of M7G.2), guaranteeing Android treats every new Dev APK as an in-place upgrade.
- **Mandatory local verification gates before pushing code changes:**
  1. **6 standalone Java unit tests** (`tools/tests/`): `PadBindingsTest`, `DmlConfigTest`, `ModuleLibraryTest`, `PackCopyTest`, `SaveArchiveTest`, `RcStorageTest`.
  2. **Touch layout & stick math tests:** `python3 tools/tests/tablet_layout.py` (symmetry, uniform shoulders, 1:1 circles, zero overlaps across 4 aspect ratios, hit/render parity, 10% deadzone, multi-touch release/cancel).
  3. **Python & JS syntax + Branding hash guard:** `node --check app/src/main/assets/plugin.js`, `python3 -m py_compile tools/diva_controls.py tools/diva_plugin.py tools/build_dev_ci.py tools/gen_ps_theme.py`, and `build_dev_ci.verify_branding_assets()`.
  4. **Upstream host patch dry-run:** Run `build_dev_ci.apply_host_patches(...)` against a clean shallow clone of `shirai91/nx2android` `v0.5.0` → `PATCH_DRY_RUN_OK`.

---

## Hard Guardrails

- **Public repository hygiene:** NEVER commit or upload game ROMs, NSP/XCI dumps, `prod.keys`, `title.keys`, game-derived binaries, or copyrighted assets.
- **Zero guessed offsets:** Every ARM64 address and instruction word in `trial/plugin.inc` MUST be verified against upstream `lsmsmx/MikuMikuSwitchPlugin`, `oocyberkevinoo/IPSwitch-MegaMix-Patches`, or `MMPlusMods` for US 1.0.6 (`build_id 179265bd41f7781dac979e7770201124`) and guarded with instruction/bounds checks + boot logs.
- **Plain-English UI:** Keep all launcher and in-game labels in clear, user-friendly English (zero C++ or internal hook jargon).

---

## Completed Milestones (`M1`–`M7G.2`)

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

---

## Next Roadmap

1. **Clean `master` upstream PR branch:** Cherry-pick/rebase clean feature commits off `main` without fork-only Dev CI files, moving `MANAGE_EXTERNAL_STORAGE` cleanly into `trial/AndroidManifest.xml`.
2. **M8A — Mobile Performance Optimization:** Descriptor-set reuse / cache pressure reduction, zero-overhead native hook hot paths, and mobile-friendly shadow, reflection, and render-scale tuning.
3. **M8B — High-FPS Out-of-Sync Motion Fix (60 / 90 / 120 / 144 Hz):** Verified US 1.0.6 ARM64 delta-time sync fixes for character motion, cloth/hair physics, camera keyframes, and PV/AET timing locked to the audio clock.
4. **M8C — Extended MM+ Mods & QoL:** `TheaterRestoration`, `GamSkin`, `Mode2DNoMV`, `OPDPlus`, optional rooted original-app pack importer, `DM_ROMFS_OVERLAY` 4,095-byte cap review, and standalone public fork build (`xyz.divamix.meow.mmplus`).

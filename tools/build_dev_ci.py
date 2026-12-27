#!/usr/bin/env python3
"""Linux CI build script for DivaMix+ Dev (patch bundle + optional side-by-side APK)."""
import argparse
import base64
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GAME_ID = "01001CC00FA1A000"
NX2A_REPO = "https://github.com/shirai91/nx2android.git"
NX2A_TAG = "v0.5.0"


def run(cmd, env=None, cwd=None):
    cmd_str = [str(x) for x in cmd]
    print("+", " ".join(cmd_str), flush=True)
    subprocess.run(cmd_str, check=True, env=env, cwd=cwd)


def find_sdk_tools(sdk_dir: Path, bt_version: str, platform_version: str):
    android_jar = sdk_dir / "platforms" / f"android-{platform_version}" / "android.jar"
    bt_dir = sdk_dir / "build-tools" / bt_version
    if not android_jar.is_file():
        raise FileNotFoundError(f"Missing android.jar at {android_jar}")
    if not bt_dir.is_dir():
        raise FileNotFoundError(f"Missing build-tools at {bt_dir}")
    return android_jar, bt_dir


def write_provisional_profile(profile_root: Path):
    gdir = profile_root / GAME_ID
    gdir.mkdir(parents=True, exist_ok=True)
    (gdir / "game.tsv").write_text(
        "\n".join([
            f"title_id\t{GAME_ID}",
            f"program_id\t{GAME_ID}",
            "name\tHatsune Miku: Project DIVA Mega Mix",
            "build\tv393216\t1.0.6\tmain=00000000000000000000000000000000",
            "modules\tmain subsdk0 subsdk1 subsdk2 sdk",
            "romfs_marker\trom_switch/rom/pv_db.txt",
            "mem_reserve\t0x140000000",
            "mem_alias\t0x40000000",
            "mem_stack\t0x10000000",
            "app_pool\t0xCD500000",
            "sys_resource\t0x2000000",
            "present_interval\tgame",
            "fps_target\t60",
            "fps_hold\ton",
            "",
        ]),
        encoding="utf-8",
    )


def apply_host_patches(engine: Path):
    # 1. gfx_vk_core.c query reset fix
    core = engine / "android/gfx_vk_core.c"
    anchor = "    VK_DEV_FNS(VK_LOADD)\n"
    fix = """    if (!v12 && V.has_hqreset) {
        vkResetQueryPool = (PFN_vkResetQueryPool)vkGetDeviceProcAddr(V.dev, "vkResetQueryPoolEXT");
        V.has_hqreset = vkResetQueryPool != NULL;
    }
"""
    code = core.read_text(encoding="utf-8")
    if fix not in code:
        if code.count(anchor) != 1:
            raise RuntimeError("Unexpected nx2android Vulkan loader revision")
        core.write_text(code.replace(anchor, anchor + fix), encoding="utf-8", newline="\n")

    # 2. hle_fs.c startup movies
    fs = engine / "host/hle_fs.c"
    code = fs.read_text(encoding="utf-8")
    begin = "/* DivaMix+ startup movies */\n"
    end = "/* End DivaMix+ startup movies */\n"
    section = begin + (ROOT / "trial/startup_movies.inc").read_text(encoding="utf-8") + "\n" + end
    if begin in code:
        start = code.index(begin)
        stop = code.index(end, start) + len(end)
        updated = code[:start] + section + code[stop:]
    else:
        updated = code
        replacements = [
            ('HLE_FORCE("_ZN2nn2fs8OpenFileEP', section),
            ("    g_fmode[fd] = (uint8_t)mode;", "    diva_audio_tag[fd] = mode == MODE_READ ? diva_find_audio_tag(fd, path, st.st_size) : 0;\n"),
            ("    *out = got;\n    if (g_fslog)", "    diva_movie_read(h, off, buf, got);\n"),
        ]
        for anc, prefix in replacements:
            if updated.count(anc) != 1:
                raise RuntimeError(f"Unexpected nx2android filesystem revision at {anc[:40]}")
            updated = updated.replace(anc, prefix + anc)
    if updated != code:
        fs.write_text(updated, encoding="utf-8", newline="\n")

    # 3. mali_present, diva_controls, diva_render, diva_plugin
    sys.path.insert(0, str(ROOT / "tools"))
    from mali_present import configure
    configure(engine / "android")
    from diva_postfx import configure as configure_postfx
    configure_postfx(engine / "android")
    from diva_controls import configure_controls
    configure_controls(engine / "android")
    from diva_render import configure_renderer
    configure_renderer(engine)
    from diva_plugin import configure_plugin
    configure_plugin(engine)
    from diva_record import configure as configure_record
    configure_record(engine / "android")

    # 4. hle_movie.c AVC slot fix
    movie = engine / "host/hle_movie.c"
    code = movie.read_text(encoding="utf-8")
    default = "d->nout = audio ? na : MD_NOUT_VIDEO;"
    limited = 'd->nout = audio ? na : (d->type == MD_TYPE_AVC && getenv("DIVAMIX_AVC_FOUR_SLOTS") ? 4 : MD_NOUT_VIDEO);'
    if limited not in code:
        if code.count(default) != 1:
            raise RuntimeError("Unexpected nx2android movie decoder revision")
        movie.write_text(code.replace(default, limited), encoding="utf-8", newline="\n")


def build_native(engine: Path, ndk_dir: Path, work_dir: Path, jobs: int):
    profile_root = work_dir / "profile"
    write_provisional_profile(profile_root)
    host_out = work_dir / "host"
    env = dict(os.environ, DM_GAMES_DIR=str(profile_root), DM_GAMES_FIRST="1")
    run(
        [
            sys.executable,
            engine / "android/build.py",
            "--game", GAME_ID,
            "--lib",
            "--release",
            "--adrenotools",
            "--ndk", ndk_dir,
            "--out", host_out,
            "--jobs", str(jobs),
        ],
        env=env,
    )

    llvm_bin = ndk_dir / "toolchains/llvm/prebuilt/linux-x86_64/bin"
    clang = llvm_bin / "clang"
    strip = llvm_bin / "llvm-strip"
    zstd = engine / "third_party/zstd"
    divashader = work_dir / "libdivashader.so"
    run([
        clang,
        "--target=aarch64-linux-android29",
        "-O2",
        "-fPIC",
        "-shared",
        "-fvisibility=hidden",
        "-Wl,-z,max-page-size=16384",
        "-I", zstd,
        ROOT / "trial/shader_zstd.c",
        zstd / "zstddeclib.c",
        "-o", divashader,
    ])
    run([strip, "--strip-unneeded", divashader])
    return host_out, divashader


def build_java_and_resources(
    android_jar: Path,
    bt_dir: Path,
    work_dir: Path,
    release_mode: bool = False,
    version_name: str = "",
):
    app = ROOT / "app/src/main"
    classes = work_dir / "classes"
    classes.mkdir(parents=True, exist_ok=True)
    java_files = sorted((app / "java").rglob("*.java"))
    run(["java", ROOT / "tools/CompileAndroid.java", android_jar, classes, *java_files])

    classes_jar = work_dir / "classes.jar"
    with zipfile.ZipFile(classes_jar, "w") as jar:
        for f in classes.rglob("*.class"):
            jar.write(f, f.relative_to(classes).as_posix())

    run([bt_dir / "d8", "--min-api", "29", "--lib", android_jar, "--output", work_dir, classes_jar])

    import re
    version_code = 10000 + int(os.environ.get("GITHUB_RUN_NUMBER", "1"))
    pkg = "xyz.divamix.meow.mmplus" if release_mode else "xyz.divamix.meow.dev"
    label = "DivaMix+ MM+" if release_mode else "DivaMix+ Dev"
    ver_name = (version_name or "1.01-mmplus") if release_mode else "1.01-dev"
    manifest_src = (ROOT / "trial/AndroidManifest.xml").read_text(encoding="utf-8")
    manifest_out = (
        manifest_src
        .replace('package="xyz.divamix.meow"', f'package="{pkg}"', 1)
        .replace('android:label="DivaMix+"', f'android:label="{label}"', 1)
        .replace('android:versionName="1.01"', f'android:versionName="{ver_name}"', 1)
    )
    if 'android.permission.MANAGE_EXTERNAL_STORAGE' not in manifest_out:
        manifest_out = manifest_out.replace(
            '<uses-permission android:name="android.permission.VIBRATE"/>',
            '<uses-permission android:name="android.permission.VIBRATE"/>\n    <uses-permission android:name="android.permission.MANAGE_EXTERNAL_STORAGE"/>',
            1,
        )
    manifest_out = re.sub(r'android:versionCode="\d+"', f'android:versionCode="{version_code}"', manifest_out, count=1)
    for expected in (
        f'package="{pkg}"',
        f'android:label="{label}"',
        f'android:versionName="{ver_name}"',
        f'android:versionCode="{version_code}"',
        'android.permission.MANAGE_EXTERNAL_STORAGE',
    ):
        if expected not in manifest_out:
            raise RuntimeError(f"Failed to patch manifest: missing {expected}")
    print(f"Manifest package={pkg} versionName={ver_name} versionCode={version_code}", flush=True)
    manifest_path = work_dir / "AndroidManifest.xml"
    manifest_path.write_text(manifest_out, encoding="utf-8")

    res_zip = work_dir / "res.zip"
    resources_apk = work_dir / "resources.apk"
    run([bt_dir / "aapt2", "compile", "--dir", app / "res", "-o", res_zip])
    run([bt_dir / "aapt2", "link", "-I", android_jar, "--manifest", manifest_path, "-o", resources_apk, res_zip])
    return work_dir / "classes.dex", resources_apk


def build_patch_zip(
    out_dir: Path,
    classes_dex: Path,
    host_out: Path,
    divashader: Path,
    resources_apk: Path,
    release_mode: bool = False,
    version_name: str = "",
):
    ver_name = (version_name or "1.01-mmplus") if release_mode else "dev"
    patch_zip = out_dir / f"divamix-{ver_name}-patch.zip"
    with zipfile.ZipFile(patch_zip, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.write(classes_dex, "classes.dex")
        z.write(host_out / "libdmhost.so", "lib/arm64-v8a/libdmhost.so")
        z.write(divashader, "lib/arm64-v8a/libdivashader.so")
        z.write(resources_apk, "resources.apk")
    print(f"Created {patch_zip} ({patch_zip.stat().st_size} bytes)", flush=True)
    return patch_zip


def prepare_keystore(work_dir: Path, release_mode: bool = False):
    ks_path = work_dir / "dev-signing.jks"
    ks_b64 = os.environ.get("DEV_KEYSTORE_B64", "").strip()
    ks_pass = os.environ.get("DEV_KEYSTORE_PASS", "").strip() or "android"
    key_alias = os.environ.get("DEV_KEY_ALIAS", "").strip() or "androiddebugkey"
    key_pass = os.environ.get("DEV_KEY_PASS", "").strip() or ks_pass
    if ks_b64:
        ks_path.write_bytes(base64.b64decode(ks_b64))
    elif release_mode:
        raise RuntimeError("DEV_KEYSTORE_B64 is required for release builds")
    else:
        run([
            "keytool", "-genkeypair", "-v",
            "-keystore", ks_path,
            "-storepass", ks_pass,
            "-alias", key_alias,
            "-keypass", key_pass,
            "-keyalg", "RSA",
            "-keysize", "2048",
            "-validity", "10000",
            "-dname", "CN=DivaMixPlus Dev, OU=Dev, O=DivaMixPlus, L=Unknown, S=Unknown, C=US",
        ])
    return ks_path, ks_pass, key_alias, key_pass


def build_dev_apk(
    base_url: str,
    engine: Path,
    bt_dir: Path,
    work_dir: Path,
    out_dir: Path,
    classes_dex: Path,
    host_out: Path,
    divashader: Path,
    resources_apk: Path,
    release_mode: bool = False,
    version_name: str = "",
):
    base_apk = work_dir / "base.apk"
    print(f"Downloading base APK from BASE_APK_URL...", flush=True)
    urllib.request.urlretrieve(base_url, base_apk)

    files = {}
    with zipfile.ZipFile(base_apk, "r") as z:
        for name in z.namelist():
            if name.startswith("META-INF/"):
                continue
            files[name] = z.read(name)

    with zipfile.ZipFile(resources_apk, "r") as res:
        files["AndroidManifest.xml"] = res.read("AndroidManifest.xml")
        files["resources.arsc"] = res.read("resources.arsc")
    assets_dir = ROOT / "app/src/main/assets"
    for asset in sorted(assets_dir.rglob("*")):
        if asset.is_file():
            rel = asset.relative_to(assets_dir).as_posix()
            files[f"assets/{rel}"] = asset.read_bytes()
    if all(k in files for k in ("assets/overlay/theme.tsv", "assets/overlay/tablet.png", "assets/overlay/phone.png")):
        sys.path.insert(0, str(ROOT / "tools"))
        from gen_ps_theme import build_ps_atlases
        ps_atlases = build_ps_atlases(
            files["assets/overlay/theme.tsv"],
            files["assets/overlay/tablet.png"],
            files["assets/overlay/phone.png"],
        )
        for name, png_bytes in ps_atlases.items():
            files[f"assets/overlay/{name}"] = png_bytes
            print(f"Generated assets/overlay/{name} ({len(png_bytes)} bytes)", flush=True)
    files["classes.dex"] = classes_dex.read_bytes()
    files["lib/arm64-v8a/libdmhost.so"] = (host_out / "libdmhost.so").read_bytes()
    files["lib/arm64-v8a/libdivashader.so"] = divashader.read_bytes()

    sys.path.insert(0, str(engine / "android/apk"))
    from apksign import build_zip

    entries = [(name, data, 16384 if name.endswith(".so") else 4) for name, data in files.items()]
    zip_entries, cd, eocd = build_zip(entries)
    unsigned_apk = work_dir / "unsigned.apk"
    unsigned_apk.write_bytes(zip_entries + cd + eocd)

    ks_path, ks_pass, key_alias, key_pass = prepare_keystore(work_dir, release_mode=release_mode)
    ver_name = (version_name or "1.01-mmplus") if release_mode else "Dev"
    dev_apk = out_dir / f"DivaMixPlus-{ver_name}.apk"
    run([
        bt_dir / "apksigner", "sign",
        "--ks", ks_path,
        "--ks-pass", f"pass:{ks_pass}",
        "--ks-key-alias", key_alias,
        "--key-pass", f"pass:{key_pass}",
        "--out", dev_apk,
        unsigned_apk,
    ])
    run([bt_dir / "apksigner", "verify", "--print-certs", dev_apk])
    badging = subprocess.check_output([str(bt_dir / "aapt2"), "dump", "badging", str(dev_apk)], text=True)
    for line in badging.splitlines()[:3]:
        print(line, flush=True)
    with zipfile.ZipFile(dev_apk, "r") as apk:
        for info in apk.infolist():
            if info.filename.endswith(".mp4") and info.compress_type != zipfile.ZIP_STORED:
                raise RuntimeError(f"Video asset {info.filename} must remain uncompressed")
        controls_html = apk.read("assets/controls.html").decode("utf-8")
        plugin_js = apk.read("assets/plugin.js").decode("utf-8")
        if "Reset all" not in controls_html or "togglePs" not in controls_html:
            raise RuntimeError(f"{dev_apk.name} assets/controls.html missing Reset all or PlayStation toggle")
        if "Expanded mod memory" not in plugin_js or "controlLayout" not in plugin_js:
            raise RuntimeError(f"{dev_apk.name} assets/plugin.js missing Expanded mod memory or controlLayout toggle")
        for ps_name in ("assets/overlay/tablet_ps.png", "assets/overlay/phone_ps.png"):
            png_data = apk.read(ps_name)
            if not png_data.startswith(b"\x89PNG\r\n\x1a\n"):
                raise RuntimeError(f"{dev_apk.name} {ps_name} is not a valid PNG")
    print(f"Created and verified {dev_apk} ({dev_apk.stat().st_size} bytes)", flush=True)
    return dev_apk


def verify_branding_assets():
    import hashlib
    import re
    branding_java = ROOT / "app/src/main/java/org/megamix/launcher/Branding.java"
    assets_dir = ROOT / "app/src/main/assets"
    src = branding_java.read_text(encoding="utf-8")
    m = re.search(r"ASSETS\s*=\s*\{(.*?)\};", src, re.S)
    if not m:
        raise RuntimeError(f"Could not parse Branding.ASSETS in {branding_java}")
    pairs = re.findall(r'\{\s*"([^"]+)"\s*,\s*"([0-9a-f]{64})"\s*\}', m.group(1))
    if not pairs:
        raise RuntimeError(f"No asset hashes found in {branding_java}")
    for rel, expected in pairs:
        p = assets_dir / rel
        if not p.is_file():
            raise RuntimeError(f"Branding asset missing: {p}")
        actual = hashlib.sha256(p.read_bytes()).hexdigest()
        if actual != expected:
            raise RuntimeError(
                f"Branding.ASSETS SHA-256 mismatch for {rel}: expected {expected}, actual {actual}"
            )
    print(f"Verified {len(pairs)} Branding.ASSETS SHA-256 hashes", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sdk", default=os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT"))
    ap.add_argument("--ndk", default=os.environ.get("ANDROID_NDK_HOME"))
    ap.add_argument("--out", default=str(ROOT / "dist"))
    ap.add_argument("--build-tools", default="34.0.0")
    ap.add_argument("--platform", default="35")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    ap.add_argument("--release", action="store_true")
    ap.add_argument("--version-name", default="")
    args = ap.parse_args()

    ref_name = os.environ.get("GITHUB_REF_NAME", "")
    if not args.release and os.environ.get("GITHUB_REF_TYPE") == "tag" and ref_name.startswith("v"):
        args.release = True
        if not args.version_name:
            args.version_name = ref_name[1:]

    verify_branding_assets()

    if not args.sdk or not args.ndk:
        sys.exit("ANDROID_HOME/ANDROID_SDK_ROOT and ANDROID_NDK_HOME (or --sdk/--ndk) are required")

    sdk_dir = Path(args.sdk)
    ndk_dir = Path(args.ndk)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    android_jar, bt_dir = find_sdk_tools(sdk_dir, args.build_tools, args.platform)

    with tempfile.TemporaryDirectory(prefix="divamix-ci-") as tmp:
        work_dir = Path(tmp)
        nx2a_dir = work_dir / "nx2android"
        run(["git", "clone", "--depth", "1", "--branch", NX2A_TAG, NX2A_REPO, nx2a_dir])
        engine = nx2a_dir / "nxnative/dm"

        apply_host_patches(engine)
        host_out, divashader = build_native(engine, ndk_dir, work_dir, args.jobs)
        classes_dex, resources_apk = build_java_and_resources(
            android_jar, bt_dir, work_dir, release_mode=args.release, version_name=args.version_name
        )
        build_patch_zip(
            out_dir, classes_dex, host_out, divashader, resources_apk,
            release_mode=args.release, version_name=args.version_name,
        )

        base_url = os.environ.get("BASE_APK_URL", "").strip()
        if base_url:
            build_dev_apk(
                base_url, engine, bt_dir, work_dir, out_dir, classes_dex, host_out, divashader, resources_apk,
                release_mode=args.release, version_name=args.version_name,
            )
        else:
            print("BASE_APK_URL not set; skipping APK repackaging.", flush=True)


if __name__ == "__main__":
    main()

"""Bundle and smoke-test the current platform's built desktop preview."""

import argparse
import hashlib
import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import sysconfig
import tarfile
import tempfile
from importlib.metadata import distribution
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAC = sys.platform == "darwin"
WINDOWS = sys.platform == "win32"
NAME = "Ear Tuner"
MAC_MINIMUM = "14.2"


def notices(directory: Path) -> None:
    directory.mkdir()
    sources = {
        "Ear-Tuner": ROOT / "LICENSE",
        "EACP": ROOT / "tmp/eacp/LICENSE",
        "React": ROOT / "node_modules/react/LICENSE",
        "React-DOM": ROOT / "node_modules/react-dom/LICENSE",
        "Scheduler": ROOT / "node_modules/.pnpm/node_modules/scheduler/LICENSE",
        "Python": Path(sysconfig.get_path("stdlib")) / "LICENSE.txt",
    }
    if WINDOWS:
        sources["Python"] = Path(sys.base_prefix) / "LICENSE.txt"
    installer = distribution("pyinstaller")
    sources["PyInstaller"] = next(
        Path(installer.locate_file(file))
        for file in installer.files or ()
        if file.name == "COPYING.txt"
    )
    for path in ROOT.glob("tmp/eacp/ThirdParty/*/LICENSE"):
        sources[path.parent.name] = path
    for path in ROOT.glob("tmp/gui/_deps/*-src/LICENSE*"):
        if path.is_file():
            sources[path.parent.name] = path
    for name, source in sources.items():
        shutil.copyfile(source, directory / f"{name}.txt")


def mac_release_settings() -> tuple[str, str, str]:
    identity = os.environ.get("EAR_TUNER_SIGN_IDENTITY", "").strip()
    profile = os.environ.get("EAR_TUNER_NOTARY_PROFILE", "").strip()
    version = os.environ.get("EAR_TUNER_MAC_VERSION", "").strip()
    if not MAC:
        raise RuntimeError("Mac distribution requires macOS")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise RuntimeError("Set EAR_TUNER_MAC_VERSION to the release version (X.Y.Z)")
    if not profile:
        raise RuntimeError(
            "Set EAR_TUNER_NOTARY_PROFILE to a notarytool Keychain profile"
        )
    identities = subprocess.check_output(
        ["security", "find-identity", "-v", "-p", "codesigning"], text=True
    )
    if (
        not identity.startswith("Developer ID Application: ")
        or f'"{identity}"' not in identities
    ):
        raise RuntimeError(
            "EAR_TUNER_SIGN_IDENTITY must name a valid Developer ID Application identity"
        )
    return identity, profile, version


def notarize(archive: Path, target: Path, profile: str) -> None:
    result = json.loads(
        subprocess.check_output(
            [
                "xcrun",
                "notarytool",
                "submit",
                archive,
                "--keychain-profile",
                profile,
                "--wait",
                "--output-format",
                "json",
            ],
            text=True,
        )
    )
    if result["status"] != "Accepted":
        raise RuntimeError(f"Apple notarization {result['id']}: {result['status']}")
    for action in ("staple", "validate"):
        subprocess.run(["xcrun", "stapler", action, target], check=True)


def stage(
    work: Path,
    identity: str | None = None,
    version: str | None = None,
    *,
    live_filter: bool = False,
) -> Path:
    args = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--onedir",
        "--name",
        NAME,
        "--paths",
        "src",
        "--distpath",
        str(work),
        "--workpath",
        str(work / "build"),
        "--specpath",
        str(work),
        "--noupx",
    ]
    if MAC:
        args.extend(
            [
                "--windowed",
                "--target-architecture",
                "arm64",
                "--icon",
                str(ROOT / "experiments/eacp/EarTuner.icns"),
                "--osx-bundle-identifier",
                "com.collinschupman.EarTuner.live"
                if live_filter
                else "com.collinschupman.EarTuner.preview",
            ]
        )
        if identity:
            args.extend(["--codesign-identity", identity])
    subprocess.run([*args, "experiments/eacp/launcher.py"], cwd=ROOT, check=True)
    app = work / ("Ear Tuner.app" if MAC else NAME)
    assets = app / "Contents/Resources" if MAC else app
    shutil.copytree(ROOT / "dist-web", assets / "dist-web")
    notices(assets / "Notices")
    files = {
        "darwin": ["native/build-current/ear_tuner_macos", "tmp/gui/desktop"],
        "win32": [
            "native/build-current/bin/Release/ear_tuner_windows.exe",
            "tmp/gui/Release/desktop.exe",
        ],
        "linux": [
            "native/build-current/decky_ear_tuner_backend",
            "tmp/gui/desktop",
            "tmp/gui/eacp-webkit-helper",
            "service.sh",
        ],
    }
    for relative in files[sys.platform]:
        target = assets / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if live_filter and target.name == "ear_tuner_macos":
            shutil.copy2(
                ROOT / "tmp/live/ear_tuner_live", target.with_name("ear_tuner_live")
            )
        else:
            shutil.copy2(ROOT / relative, target)
    if MAC:
        plist = app / "Contents/Info.plist"
        info = plistlib.loads(plist.read_bytes())
        info.update(
            NSAudioCaptureUsageDescription="Ear Tuner uses system audio to tune playback on your current output. Audio is processed locally, not saved. Turn off Ear Tuner to stop.",
            LSMinimumSystemVersion=MAC_MINIMUM,
            CFBundleShortVersionString=version
            or json.loads((ROOT / "package.json").read_text())["version"].split("-")[0],
            LSUIElement=True,
        )
        info["CFBundleVersion"] = info["CFBundleShortVersionString"]
        plist.write_bytes(plistlib.dumps(info))
        if identity:
            sign = [
                "codesign",
                "--force",
                "--options",
                "runtime",
                "--timestamp",
                "--sign",
                identity,
            ]
            for relative in files["darwin"]:
                subprocess.run([*sign, assets / relative], check=True)
            subprocess.run([*sign, app], check=True)
        else:
            subprocess.run(
                ["codesign", "--force", "--deep", "--sign", "-", app], check=True
            )
    return app


def check_mac_target(binary: Path) -> None:
    commands = subprocess.check_output(
        ["xcrun", "vtool", "-arch", "arm64", "-show-build", binary], text=True
    )
    for line in commands.splitlines():
        if line.strip().startswith("minos "):
            version = line.split()[1]
            if tuple(map(int, version.split(".")[:2])) > tuple(
                map(int, MAC_MINIMUM.split("."))
            ):
                raise RuntimeError(
                    f"{binary.name} requires macOS {version}; expected {MAC_MINIMUM} or earlier"
                )
            return
    raise RuntimeError(f"Missing arm64 deployment target for {binary}")


def mac_disk_image(work: Path, app: Path, identity: str | None = None) -> Path:
    folder = work / "installer"
    folder.mkdir()
    subprocess.run(["ditto", app, folder / app.name], check=True)
    (folder / "Applications").symlink_to("/Applications")
    guide = (ROOT / "experiments/eacp/mac-start.txt").read_text()
    if not identity:
        guide = (
            "Local test build: ad-hoc signed, not notarized. If macOS blocks it, stop here.\n\n"
            + guide
        )
    (folder / "Start Here.txt").write_text(guide)
    image = work / "Ear-Tuner-macOS.dmg"
    subprocess.run(
        [
            "hdiutil",
            "create",
            "-volname",
            NAME,
            "-srcfolder",
            folder,
            "-format",
            "UDZO",
            image,
        ],
        check=True,
    )
    if identity:
        subprocess.run(
            ["codesign", "--timestamp", "--sign", identity, image], check=True
        )
    subprocess.run(["hdiutil", "verify", image], check=True)
    return image


def check_mac_install(work: Path, image: Path, distribution: bool) -> None:
    mount = work / "mounted"
    installed = work / "Applications" / f"{NAME}.app"
    installed.parent.mkdir()
    subprocess.run(
        ["hdiutil", "attach", "-readonly", "-nobrowse", "-mountpoint", mount, image],
        check=True,
    )
    try:
        if (mount / "Applications").readlink() != Path("/Applications"):
            raise RuntimeError("Missing Applications shortcut")
        if not (mount / "Start Here.txt").read_text().strip():
            raise RuntimeError("Empty Mac installation guide")
        subprocess.run(["ditto", mount / installed.name, installed], check=True)
    finally:
        subprocess.run(["hdiutil", "detach", mount], check=True)
    subprocess.run(
        ["codesign", "--verify", "--deep", "--strict", installed], check=True
    )
    if distribution:
        subprocess.run(["xcrun", "stapler", "validate", installed], check=True)
        subprocess.run(
            ["spctl", "--assess", "--type", "execute", installed], check=True
        )
    subprocess.run(
        [installed / "Contents/MacOS" / NAME, "--smoke"],
        cwd=installed.parent,
        timeout=60,
        check=True,
    )


def package(work: Path, app: Path) -> Path:
    test = work / "unpacked"
    test.mkdir()
    if MAC:
        archive = work / "Ear-Tuner-macOS.zip"
        subprocess.run(["ditto", "-c", "-k", "--keepParent", app, archive], check=True)
        subprocess.run(["ditto", "-x", "-k", archive, test], check=True)
        bundle = test / app.name
        subprocess.run(
            ["codesign", "--verify", "--deep", "--strict", bundle], check=True
        )
        executable = bundle / "Contents/MacOS" / NAME
        resources = bundle / "Contents/Resources"
        for binary in (
            executable,
            resources / "native/build-current/ear_tuner_macos",
            resources / "tmp/gui/desktop",
        ):
            check_mac_target(binary)
        subprocess.run(
            [executable, "--list-devices"],
            stdout=subprocess.DEVNULL,
            timeout=30,
            check=True,
        )
    elif WINDOWS:
        archive = Path(
            shutil.make_archive(
                str(work / "Ear-Tuner-Windows-x64"), "zip", work, app.name
            )
        )
        shutil.unpack_archive(archive, test)
        executable = test / app.name / "Ear Tuner.exe"
    else:
        (app / NAME).rename(app / "AppRun")
        (app / "ear-tuner.desktop").write_text(
            "[Desktop Entry]\nType=Application\nName=Ear Tuner\nExec=AppRun\n"
            "Icon=ear-tuner\nCategories=AudioVideo;Audio;\n"
        )
        (app / "ear-tuner.svg").write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">'
            '<rect width="128" height="128" rx="26" fill="#15283b"/>'
            '<path d="M24 55v18 M44 36v56 M64 20v88 M84 42v44 M104 54v20" '
            'stroke="#75dcff" stroke-width="10" stroke-linecap="round"/></svg>'
        )
        image = work / "Ear-Tuner-x86_64.AppImage"
        subprocess.run(
            [
                ROOT / "tmp/appimagetool",
                "--appimage-extract-and-run",
                "--runtime-file",
                ROOT / "tmp/runtime-x86_64",
                app,
                image,
            ],
            check=True,
        )
        archive = work / "Ear-Tuner-Linux-x86_64.tar.gz"
        with tarfile.open(archive, "w:gz") as output:
            output.add(image, arcname=image.name)
        with tarfile.open(archive) as packed:
            packed.extractall(test, filter="data")
        executable = test / image.name
    args = [str(executable)]
    if sys.platform == "linux":
        args.append("--appimage-extract-and-run")
    subprocess.run([*args, "--smoke"], cwd=test, timeout=60, check=True)
    return archive


def mac_filter_test(work: Path) -> None:
    if not MAC:
        raise RuntimeError("The filter comparison requires macOS")
    destination = ROOT / "tmp/live-test" / f"{NAME}.app"
    if destination.exists():
        raise FileExistsError(
            f"Move the previous test app before rebuilding: {destination}"
        )
    app = stage(work, live_filter=True)
    subprocess.run(["codesign", "--verify", "--deep", "--strict", app], check=True)
    subprocess.run(
        [app / "Contents/MacOS" / NAME, "--smoke"],
        timeout=60,
        check=True,
        env={**os.environ, "EAR_TUNER_CHECK_FILTER_TEST": "1"},
    )
    destination.parent.mkdir(exist_ok=True)
    app.rename(destination)
    print(f"Local filter test: {destination}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--mac-filter-test",
        action="store_true",
        help="Build a local app with the live crossover switch",
    )
    mode.add_argument(
        "--mac-distribution",
        action="store_true",
        help="Sign and submit the app and DMG to Apple for notarization",
    )
    args = parser.parse_args()
    identity, profile, version = (
        mac_release_settings() if args.mac_distribution else (None, None, None)
    )
    out = ROOT / "tmp/packages"
    if version:
        out = out / "distribution" / version
        if out.exists():
            raise FileExistsError(
                f"Refusing to overwrite a previous distribution: {out}"
            )
    with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as directory:
        work = Path(directory)
        if args.mac_filter_test:
            mac_filter_test(work)
            raise SystemExit(0)
        app = stage(work, identity, version)
        archive = package(work, app)
        archives = [archive]
        if MAC:
            if profile:
                notarize(archive, app, profile)
                subprocess.run(
                    ["spctl", "--assess", "--type", "execute", app], check=True
                )
                # The pre-stapling ZIP is only for Apple's submission service.
                archives.clear()
            image = mac_disk_image(work, app, identity)
            if profile:
                notarize(image, image, profile)
                subprocess.run(
                    [
                        "spctl",
                        "--assess",
                        "--type",
                        "open",
                        "--context",
                        "context:primary-signature",
                        image,
                    ],
                    check=True,
                )
            check_mac_install(work, image, args.mac_distribution)
            archives.append(image)
        out.mkdir(parents=True, exist_ok=not args.mac_distribution)
        for archive in archives:
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            shutil.copy2(archive, out / archive.name)
            (out / f"{archive.name}.sha256").write_text(
                f"{digest}  {archive.name}\n", encoding="ascii", newline="\n"
            )
            print(f"Verified {archive.name}: {digest}")

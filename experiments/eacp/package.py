"""Bundle and smoke-test the current platform's built desktop preview."""

import hashlib
import plistlib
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


def stage(work: Path) -> Path:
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
                "--osx-bundle-identifier",
                "com.collinschupman.EarTuner.preview",
            ]
        )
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
        shutil.copy2(ROOT / relative, target)
    if MAC:
        plist = app / "Contents/Info.plist"
        info = plistlib.loads(plist.read_bytes())
        info.update(
            NSAudioCaptureUsageDescription="Ear Tuner uses system audio to tune playback on your current output. Audio is processed locally, not saved. Turn off Ear Tuner to stop.",
            LSMinimumSystemVersion="14.2",
            LSUIElement=True,
        )
        plist.write_bytes(plistlib.dumps(info))
        subprocess.run(
            ["codesign", "--force", "--deep", "--sign", "-", app], check=True
        )
    return app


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
        subprocess.run([executable, "--list-devices"], timeout=30, check=True)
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


if __name__ == "__main__":
    out = ROOT / "tmp/packages"
    out.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / "tmp") as directory:
        work = Path(directory)
        archive = package(work, stage(work))
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        shutil.copy2(archive, out / archive.name)
        (out / f"{archive.name}.sha256").write_text(
            f"{digest}  {archive.name}\n", encoding="ascii", newline="\n"
        )
        print(f"Verified {archive.name}: {digest}")

"""Verify and package the standalone bank. Run on Windows with Python 3."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from verify_playback_soundpack import audit


ROOT = Path(__file__).resolve().parents[1]


def add(archive, name, data, executable=False):
    entry = ZipInfo(name)
    entry.create_system = 3
    entry.external_attr = (0o100755 if executable else 0o100644) << 16
    archive.writestr(entry, data, compress_type=ZIP_DEFLATED)


def package(output):
    bank = ROOT / "soundpack"
    metadata = json.loads((bank / "provenance.json").read_text(encoding="utf-8"))
    version = metadata["version"]
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("Invalid release version in provenance.json")
    digest = audit(bank, None, {}, None)
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    target = output / ("Eopneunbyeol-SoundPack-" + version + ".zip")
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output) as working:
        stage = Path(working)
        constants = stage / "PackRelease.cs"
        constants.write_text(
            f'internal static class PackRelease {{ internal const string Version = "{version}"; '
            f'internal const string Hash = "{digest}"; }}\n', encoding="ascii"
        )
        windows = stage / "Install-Windows.exe"
        subprocess.run([str(compiler), "/nologo", "/target:winexe", "/optimize+",
                        "/codepage:65001", "/reference:System.Windows.Forms.dll",
                        "/out:" + str(windows), str(constants),
                        str(ROOT / "installer/InstallWindows.cs")], check=True)
        mac = (ROOT / "installer/Install-macOS.command").read_text(encoding="utf-8")
        mac = mac.replace("@PACK_SHA256@", digest).replace("@PACK_VERSION@", version)
        with ZipFile(stage / target.name, "w") as archive:
            add(archive, windows.name, windows.read_bytes(), executable=True)
            add(archive, "Install-macOS.command", mac.encode("utf-8"), executable=True)
            add(archive, "README.md", (ROOT / "README.md").read_bytes())
            for path in sorted(bank.iterdir()):
                if path.is_file():
                    add(archive, "soundpack/" + path.name, path.read_bytes())
        (stage / target.name).replace(target)
    print(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    package(parser.parse_args().output.resolve())

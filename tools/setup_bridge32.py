"""Install official CPython x86 into this project only."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from can_tool.sdk_paths import PROJECT_ROOT, PYTHON32

VERSION = "3.13.11"
NUGET_URL = f"https://api.nuget.org/v3-flatcontainer/pythonx86/{VERSION}/pythonx86.{VERSION}.nupkg"


def verify_runtime(path):
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    result = subprocess.run([str(path), "-c", "import ctypes; print(ctypes.sizeof(ctypes.c_void_p)*8)"],
                            capture_output=True, text=True, timeout=10, creationflags=flags, check=True)
    if result.stdout.strip() != "32":
        raise RuntimeError("通信运行环境不是 32 位 Python")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", type=Path, help="Use an official pythonx86 NuGet package or win32 embed ZIP")
    args = parser.parse_args()
    if os.name != "nt":
        raise RuntimeError("32 位通信环境仅用于 Windows")
    if PYTHON32.exists():
        verify_runtime(PYTHON32)
        print(f"32-bit Python is ready: {PYTHON32}")
        return
    PYTHON32.parent.mkdir(parents=True, exist_ok=True)
    # Temporary downloads/extraction stay in the project; no system installation.
    with tempfile.TemporaryDirectory(dir=PROJECT_ROOT / ".runtime") as directory:
        archive = args.archive
        source_url = "local archive"
        if archive is None:
            archive = Path(directory) / "python32.zip"
            # pythonx86 is CPython's official NuGet distribution for Windows.
            source_url = NUGET_URL
            print(f"Downloading {source_url}", flush=True)
            request = urllib.request.Request(source_url, headers={"User-Agent": "CANCommander-setup/1"})
            with urllib.request.urlopen(request, timeout=30) as response, archive.open("wb") as destination:
                while chunk := response.read(1024 * 1024):
                    destination.write(chunk)
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        staging = Path(directory) / "python32"
        staging.mkdir()
        with zipfile.ZipFile(archive) as bundle:
            for member in bundle.infolist():
                target = (staging / member.filename).resolve()
                if not target.is_relative_to(staging.resolve()):
                    raise RuntimeError("ZIP 包含越界路径")
            bundle.extractall(staging)
        runtime = staging / "tools" if (staging / "tools" / "python.exe").exists() else staging
        verify_runtime(runtime / "python.exe")
        for source in runtime.iterdir():
            source.replace(PYTHON32.parent / source.name)
        (PYTHON32.parent / "runtime.json").write_text(
            json.dumps({"version": VERSION, "url": source_url, "sha256": digest}, indent=2), encoding="utf-8")
    print(f"32-bit Python is ready: {PYTHON32}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Setup failed: {exc}", file=sys.stderr)
        raise SystemExit(1)

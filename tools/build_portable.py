"""Build, relocate-test, and ZIP a complete Windows portable application."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from can_tool.sdk_paths import PROJECT_ROOT, PYTHON32, dll_architecture
from can_tool.storage import read_document, write_document
from tools.setup_bridge32 import verify_runtime


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-file", type=Path, help="Include an existing command table")
    parser.add_argument("--driver-dir", type=Path, help="Include the vendor USB driver installer directory")
    parser.add_argument("--name", default="CANCommander_Portable")
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("Windows is required")
    if not args.name or Path(args.name).name != args.name or args.name in (".", ".."):
        parser.error("--name must be a single folder name")
    dll = PROJECT_ROOT / "sdk" / "ControlCAN.dll"
    if not dll.is_file() or dll_architecture(dll) != 32:
        parser.error("Place the vendor 32-bit ControlCAN.dll and dependencies in sdk/ first")
    verify_runtime(PYTHON32)
    # Validate inputs before building; incomplete command edits are allowed.
    commands, settings = read_document(args.data_file) if args.data_file else (None, {})
    if args.driver_dir and not args.driver_dir.is_dir():
        parser.error("--driver-dir does not exist")
    dist_root = (PROJECT_ROOT / "dist").resolve()
    build_root = (PROJECT_ROOT / "build").resolve()
    destination = (dist_root / args.name).resolve()
    archive_path = (dist_root / f"{args.name}.zip").resolve()
    if not destination.is_relative_to(dist_root) or not archive_path.is_relative_to(dist_root):
        parser.error("Output must stay inside dist/")
    if destination.exists() or archive_path.exists():
        parser.error("Output already exists; choose a new --name to preserve the existing package")
    dist_root.mkdir(exist_ok=True)
    build_root.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="portable-build-", dir=build_root) as temporary:
        staging = Path(temporary).resolve()
        if not staging.is_relative_to(build_root):
            raise RuntimeError("Build staging must stay inside build/")
        subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm",
                        "--distpath", str(staging / "frozen"), "--workpath", str(staging / "work"),
                        str(PROJECT_ROOT / "tools" / "portable.spec")],
                       cwd=PROJECT_ROOT, check=True)
        package = staging / args.name
        shutil.copytree(staging / "frozen" / "CANCommander", package)
        ignore = shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo")
        shutil.copytree(PYTHON32.parent, package / ".runtime" / "python32", ignore=ignore)
        shutil.copytree(PROJECT_ROOT / "sdk", package / "sdk", ignore=ignore)
        (package / "tools").mkdir()
        shutil.copy2(PROJECT_ROOT / "tools" / "controlcan_server.py", package / "tools")
        (package / "can_tool").mkdir()
        for name in ("__init__.py", "backends.py", "models.py", "bridge_protocol.py", "sdk_paths.py"):
            shutil.copy2(PROJECT_ROOT / "can_tool" / name, package / "can_tool" / name)
        (package / "data").mkdir()
        if commands is not None:
            settings["dll_path"] = "sdk/ControlCAN.dll"
            write_document(package / "data" / "commands.json", commands, settings)
        if args.driver_dir:
            shutil.copytree(args.driver_dir, package / "drivers", ignore=ignore)
        shutil.copy2(PROJECT_ROOT / "LICENSE", package / "LICENSE")
        shutil.copy2(PROJECT_ROOT / "tools" / "portable_README.txt", package / "使用说明.txt")
        # Test the shipped EXE with source Python/SDK paths removed and an unrelated CWD.
        relocated = staging / "换目录 验证" / args.name
        shutil.copytree(package, relocated)
        unrelated = staging / "unrelated-cwd"
        unrelated.mkdir()
        report_path = staging / "self-test.json"
        environment = os.environ.copy()
        for variable in ("PYTHONHOME", "PYTHONPATH", "CAN_PYTHON32", "QT_PLUGIN_PATH",
                         "QT_QPA_PLATFORM_PLUGIN_PATH", "QML2_IMPORT_PATH"):
            environment.pop(variable, None)
        environment["PATH"] = str(Path(os.environ["SystemRoot"]) / "System32")
        environment["QT_QPA_PLATFORM"] = "offscreen"
        result = subprocess.run([str(relocated / "CANCommander.exe"), "--self-test", str(report_path)],
                                cwd=unrelated, env=environment, timeout=60, capture_output=True,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.is_file() else {}
        if result.returncode or not report.get("ok") or not report.get("frozen"):
            failure = build_root / f"{args.name}-failed-self-test.json"
            failure.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            raise RuntimeError(f"Relocated EXE self-test failed: {failure}; exit={result.returncode}")
        if Path(report["application_root"]) != relocated or Path(report["data_dir"]) != relocated / "data":
            raise RuntimeError("Relocated EXE used files from outside its portable folder")
        if commands is not None and read_document(relocated / "data" / "commands.json")[0] != commands:
            raise RuntimeError("Self-test changed the shipped command table")
        manifest = {"built_at_utc": datetime.now(timezone.utc).isoformat(), "platform": "Windows 10/11 x64",
                    "checks": report["checks"], "command_count": len(commands) if commands is not None else 0,
                    "driver_installer_included": bool(args.driver_dir),
                    "sdk_sha256": hashlib.sha256(dll.read_bytes()).hexdigest(),
                    "python32": json.loads((PYTHON32.parent / "runtime.json").read_text(encoding="utf-8"))}
        (package / "build-info.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        # Create the archive fully in checked staging before publishing the output.
        staged_zip = staging / f"{args.name}.zip"
        with zipfile.ZipFile(staged_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
            for file in sorted(package.rglob("*")):
                if file.is_file():
                    bundle.write(file, file.relative_to(staging).as_posix())
            if commands is None:
                bundle.writestr(f"{args.name}/data/", "")
        with zipfile.ZipFile(staged_zip) as bundle:
            if bundle.testzip() is not None:
                raise RuntimeError("ZIP integrity check failed")
        shutil.move(str(package), str(destination))
        shutil.move(str(staged_zip), str(archive_path))
    digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    archive_path.with_suffix(".zip.sha256").write_text(f"{digest}  {archive_path.name}\n", encoding="ascii")
    print(json.dumps({"folder": str(destination), "zip": str(archive_path),
                      "zip_bytes": archive_path.stat().st_size, "sha256": digest,
                      "checks": manifest["checks"], "command_count": manifest["command_count"]},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

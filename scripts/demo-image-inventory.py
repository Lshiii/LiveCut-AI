"""Canonical dependency inventory for the fixed demo image; no writes or downloads.

Run as /app/.venv/bin/python - < this-file. This records installed identities and
notice-file digests; it does not determine license compliance. No host details,
timestamps, credentials or unfiltered environment values enter the output.
"""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

DOC_ROOT = Path("/usr/share/doc")
COMMON_LICENSES = Path("/usr/share/common-licenses")
JAVA_ROOT = Path("/opt/java/openjdk")
VENV_ROOT = Path("/app/.venv")
BOOT_JAR = Path("/app/livecut-workbench.jar")
MAX_ENTRIES = 10_000
MAX_NOTICE_BYTES = 4 * 1024 * 1024
NOTICE_NAME = re.compile(r"^(?:copyright|licen[cs]e|copying|notice)(?:[._-].*)?$", re.I)
SAFE_ENV = {"PATH": "/app/.venv/bin:/opt/java/openjdk/bin:/usr/local/bin:/usr/bin:/bin",
            "HOME": "/tmp", "LANG": "C", "LC_ALL": "C"}
JAVA_FIELDS = {"IMPLEMENTOR", "IMPLEMENTOR_VERSION", "JAVA_VERSION", "JAVA_VERSION_DATE",
               "JAVA_RUNTIME_VERSION", "FULL_VERSION", "OS_ARCH", "OS_NAME"}


class InventoryError(RuntimeError):
    """A fixed image input is missing, malformed or outside its expected roots."""


def canonical(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def command_output(arguments: list[str], maximum: int = 2 * 1024 * 1024) -> str:
    result = subprocess.run(arguments, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, env=SAFE_ENV, timeout=30, check=False)
    if result.returncode or len(result.stdout) > maximum:
        raise InventoryError("Inventory command failed or exceeded its output limit")
    return result.stdout.decode("utf-8").replace("\r\n", "\n").rstrip("\n")


def checked_path(path: Path, roots: tuple[Path, ...]) -> Path:
    resolved = path.resolve(strict=True)
    if not any(resolved.is_relative_to(root.resolve(strict=True)) for root in roots):
        raise InventoryError("An inventory input leaves its fixed image roots")
    return resolved


def file_record(path: Path, roots: tuple[Path, ...], maximum: int = MAX_NOTICE_BYTES) -> dict:
    resolved = checked_path(path, roots)
    if not resolved.is_file() or resolved.stat().st_size > maximum:
        raise InventoryError("An inventory file exceeds its type or size limit")
    with resolved.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    result = {"path": str(path), "size_bytes": resolved.stat().st_size, "sha256": digest}
    if resolved != path:
        result["resolved_path"] = str(resolved)
    return result


def notice_files(directory: Path, roots: tuple[Path, ...]) -> list[dict]:
    if not directory.exists():
        return []
    checked_path(directory, roots)
    return [file_record(path, roots) for path in sorted(directory.iterdir())
            if NOTICE_NAME.fullmatch(path.name) and path.is_file()]


def dpkg_inventory(run=command_output) -> list[dict]:
    fields = ("${db:Status-Status}", "${binary:Package}", "${Version}", "${Architecture}",
              "${source:Package}", "${source:Version}")
    output = run(["/usr/bin/dpkg-query", "--show", "--showformat=" + "\t".join(fields) + "\n"])
    packages, seen = [], set()
    for line in output.splitlines():
        columns = line.split("\t")
        if len(columns) != 6:
            raise InventoryError("Unexpected dpkg-query output")
        status, name, version, architecture, source, source_version = columns
        if status != "installed":
            continue
        if (not re.fullmatch(r"[a-z0-9][a-z0-9+.-]*(?::[a-z0-9-]+)?", name)
                or not all((version, architecture, source, source_version)) or name in seen):
            raise InventoryError("Invalid or duplicate installed package identity")
        seen.add(name)
        packages.append({"name": name, "version": version, "architecture": architecture,
                         "source_package": source, "source_version": source_version,
                         "notices": notice_files(DOC_ROOT / name.split(":", 1)[0], (DOC_ROOT, COMMON_LICENSES))})
    if not 1 <= len(packages) <= MAX_ENTRIES:
        raise InventoryError("Invalid installed package count")
    return sorted(packages, key=lambda item: (item["name"], item["architecture"]))


def openjdk_inventory() -> dict:
    if os.environ.get("JAVA_HOME", str(JAVA_ROOT)) != str(JAVA_ROOT):
        raise InventoryError("JAVA_HOME does not match the fixed demo JDK location")
    release_path, fields = JAVA_ROOT / "release", {}
    release = file_record(release_path, (JAVA_ROOT,))
    for line in release_path.read_text(encoding="utf-8").splitlines():
        key, separator, value = line.partition("=")
        if separator and key in JAVA_FIELDS:
            parsed = shlex.split(value)
            if key in fields or len(parsed) != 1 or len(parsed[0]) > 1024:
                raise InventoryError("Invalid OpenJDK release field")
            fields[key] = parsed[0]
    if not {"JAVA_VERSION", "IMPLEMENTOR"} <= fields.keys():
        raise InventoryError("OpenJDK vendor/version is missing")
    legal_root = JAVA_ROOT / "legal"
    paths = sorted(checked_path(legal_root, (JAVA_ROOT,)).rglob("*"))
    if len(paths) > MAX_ENTRIES:
        raise InventoryError("OpenJDK legal tree exceeds its entry limit")
    entries = []
    for path in paths:
        checked_path(path, (JAVA_ROOT,))
        if path.is_file():
            record = file_record(path, (JAVA_ROOT,))
            record["path"] = str(path.relative_to(legal_root))
            entries.append(record)
    if not entries:
        raise InventoryError("OpenJDK legal notices are missing")
    return {"release": release, "fields": fields, "legal": {"path": str(legal_root), "entries": entries,
            "tree_sha256": hashlib.sha256(canonical(entries)).hexdigest()}}


def tool_inventory(run=command_output) -> dict:
    tools = {}
    for name in ("ffmpeg", "ffprobe"):
        output = run(["/usr/bin/" + name, "-version"])
        if not output.startswith(name + " version "):
            raise InventoryError("Unexpected FFmpeg version output")
        configuration = next((line.partition(":")[2].strip() for line in output.splitlines()
                              if line.startswith("configuration:")), None)
        if configuration is None:
            raise InventoryError("FFmpeg build configuration is missing")
        options = shlex.split(configuration)
        tools[name] = {"version_output": output, "build_configuration": options,
                       "license_flags": [flag for flag in options if flag in
                                         {"--enable-gpl", "--enable-version3", "--enable-nonfree"}]}
    uv = run(["/usr/local/bin/uv", "--version"])
    if not re.fullmatch(r"uv [^\n]{1,200}", uv):
        raise InventoryError("Unexpected uv version output")
    tools["uv"] = {"version_output": uv}
    return tools


def python_inventory() -> dict:
    sites = sorted((VENV_ROOT / "lib").glob("python*/site-packages"))
    if not sites:
        raise InventoryError("The fixed demo Python environment is missing")
    for site in sites:
        checked_path(site, (VENV_ROOT,))
    distributions = []
    for distribution in importlib.metadata.distributions(path=[str(site) for site in sites]):
        name, version = distribution.metadata.get("Name"), distribution.version
        expression, files = distribution.metadata.get("License-Expression"), distribution.files or []
        if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name)
                or not isinstance(version, str) or not 1 <= len(version) <= 200
                or expression is not None and len(expression) > 4096 or len(files) > MAX_ENTRIES):
            raise InventoryError("Invalid installed Python distribution metadata")
        notices = [file_record(Path(distribution.locate_file(file)), (VENV_ROOT,)) for file in files
                   if NOTICE_NAME.fullmatch(file.name) and Path(distribution.locate_file(file)).exists()]
        distributions.append({"name": name, "version": version, "license_expression": expression,
                              "notices": sorted(notices, key=lambda item: item["path"])})
    if not 1 <= len(distributions) <= MAX_ENTRIES:
        raise InventoryError("Invalid Python distribution count")
    return {"version": ".".join(map(str, sys.version_info[:3])),
            "distributions": sorted(distributions, key=lambda item: (item["name"].lower(), item["version"]))}


def boot_jar_inventory() -> dict:
    result = file_record(BOOT_JAR, (BOOT_JAR.parent,), maximum=512 * 1024 * 1024)
    dependencies, names, total = [], set(), 0
    with ZipFile(BOOT_JAR) as archive:
        entries = archive.infolist()
        if len(entries) > 50_000:
            raise InventoryError("Boot JAR exceeds its entry limit")
        for entry in entries:
            if not entry.filename.startswith("BOOT-INF/lib/") or entry.is_dir():
                continue
            basename = entry.filename.removeprefix("BOOT-INF/lib/")
            total += entry.file_size
            if (not re.fullmatch(r"[^/\\]+\.jar", basename) or basename in names
                    or entry.file_size > 64 * 1024 * 1024 or total > 512 * 1024 * 1024):
                raise InventoryError("Unexpected Boot dependency basename or size")
            names.add(basename)
            with archive.open(entry) as source:
                digest = hashlib.file_digest(source, "sha256").hexdigest()
            dependencies.append({"basename": basename, "entry": entry.filename,
                                 "size_bytes": entry.file_size, "sha256": digest})
    if not dependencies:
        raise InventoryError("The demo Boot JAR has no bundled dependencies")
    result["dependencies"] = sorted(dependencies, key=lambda item: item["basename"])
    return result


def collect_inventory(run=command_output) -> dict:
    return {"schema_version": 1, "data_kind": "demo_image_dependency_inventory",
            "dpkg_packages": dpkg_inventory(run), "openjdk": openjdk_inventory(),
            "tools": tool_inventory(run), "python": python_inventory(), "boot_jar": boot_jar_inventory()}


if __name__ == "__main__":
    try:
        if len(sys.argv) != 1:
            raise InventoryError("The inventory script accepts no arguments")
        payload = canonical(collect_inventory())
        if len(payload) > 8 * 1024 * 1024:
            raise InventoryError("The inventory exceeds its JSON size limit")
        sys.stdout.buffer.write(payload + b"\n")
    except Exception as error:
        message = str(error) if isinstance(error, InventoryError) else "A fixed image input could not be inventoried"
        print("Demo inventory failed: " + message, file=sys.stderr)
        raise SystemExit(1) from None

"""Read the library package graph without running Git or accessing the network."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

MANIFEST = "kicad-blocks.toml"
LOCK = "kicad-blocks.lock"
CACHE = Path(".cache/kicad-blocks")
MAX_PACKAGES = 128
_COMMIT = re.compile(r"[0-9a-f]{40}")
_NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}")
_VERSION = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", re.ASCII)


def _read(path: Path) -> dict:
    if path.is_symlink() or path.stat().st_size > 1_048_576:
        raise ValueError(f"Expected a regular TOML file of at most 1 MiB at {path}")
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ValueError(f"Invalid {path}: {exc}") from exc


def check_name(name):
    if (not isinstance(name, str) or not _NAME.fullmatch(name)
            or re.fullmatch(r"con|aux|prn|nul|com\d|lpt\d", name, re.IGNORECASE)):
        raise ValueError(f"Invalid library package name {name!r}. Use letters, numbers, - or _.")
    return name


def check_source(url, *, allow_local=False):
    if not isinstance(url, str) or any(c.isspace() or ord(c) < 32 or c == "\\" for c in url):
        raise ValueError("Expected a Git HTTPS URL without whitespace.")
    parts = urlsplit(url)
    if (parts.scheme == "https" and parts.hostname and parts.username is None
            and not parts.query and not parts.fragment and parts.path.strip("/")):
        return url
    if allow_local and parts.scheme == "file" and not parts.netloc and parts.path.startswith("/"):
        return url
    raise ValueError("Use a Git HTTPS URL without embedded credentials, query or fragment.")


def ref_for(spec):
    selectors = [key for key in ("rev", "tag", "branch") if key in spec]
    if len(selectors) > 1:
        raise ValueError("Choose only one of rev, tag or branch.")
    if not selectors:
        return "HEAD"
    key = selectors[0]
    value = spec[key]
    if key == "rev":
        if not isinstance(value, str) or not _COMMIT.fullmatch(value):
            raise ValueError("rev must be a full lowercase 40-character Git commit ID.")
        return value
    if (not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_./+-]{0,199}", value)
            or ".." in value or any(not part or part.startswith(".") or part.endswith((".", ".lock"))
                                    for part in value.split("/"))):
        raise ValueError(f"Invalid Git {key} {value!r}.")
    return ("refs/heads/" if key == "branch" else "refs/tags/") + value


def check_version(name, version, requirement):
    """Check a Git checkout's declared stable version, without guessing Git tags."""
    if not isinstance(requirement, str) or not re.fullmatch(r"[=~^]?\d+(\.\d+){0,2}", requirement, re.ASCII):
        raise ValueError(f"Invalid version requirement for {name}. Use e.g. 1.2, ^1.2.3, ~1.2 or =1.2.3.")
    if not version:
        raise ValueError(f"{name} needs a [package] version to check {requirement}.")
    current = tuple(map(int, version.split(".")))
    components = tuple(map(int, requirement.lstrip("=~^").split(".")))
    minimum = components + (0,) * (3 - len(components))
    if requirement.startswith("="):
        keep = len(components)
    elif requirement.startswith("~"):
        keep = min(2, len(components))
    else:
        keep = next((i + 1 for i, n in enumerate(components) if n), len(components))
    if current < minimum or current[:keep] != minimum[:keep]:
        raise ValueError(f"{name} {version} does not satisfy {requirement}. Select a compatible Git ref.")


def read_package(root: Path, text=None) -> tuple[dict, dict]:
    path = root / MANIFEST
    if text is None and not path.exists():
        return {}, {}
    data = _read(path) if text is None else tomllib.loads(text)
    package = data.get("package", {})
    deps = data.get("dependencies", {})
    if set(data) - {"package", "dependencies"} or not isinstance(package, dict) or not isinstance(deps, dict):
        raise ValueError(f"Expected [package] and [dependencies] tables in {path}.")
    if "package" in data:
        check_name(package.get("name"))
        if "version" in package and (not isinstance(package["version"], str)
                                     or not _VERSION.fullmatch(package["version"])):
            raise ValueError(f"Expected a stable version such as 1.0.0 in {path}.")
    for name, spec in deps.items():
        check_name(name)
        if (not isinstance(spec, dict) or not isinstance(spec.get("git"), str)
                or set(spec) - {"git", "tag", "branch", "rev", "version"}):
            raise ValueError(f"Invalid dependency {name} in {path}. Supply git and optionally a ref and version.")
        ref_for(spec)
    return package, deps


def manifest_id(root, text=None):
    data = json.dumps(read_package(root, text), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(data.encode()).hexdigest()


def read_lock(root):
    path = root / LOCK
    if not path.exists():
        return {}
    data = _read(path)
    entries = data.get("package", [])
    if data.get("format") != 1 or not isinstance(entries, list) or len(entries) > MAX_PACKAGES:
        raise ValueError(f"Invalid or unsupported package lock at {path}.")
    seen = set()
    for entry in entries:
        if (not isinstance(entry, dict)
                or not all(isinstance(entry.get(k), str) for k in ("name", "commit", "git", "ref", "version", "digest"))
                or not _COMMIT.fullmatch(entry["commit"]) or not re.fullmatch("[0-9a-f]{64}", entry["digest"])
                or check_name(entry["name"]).casefold() in seen
                or not isinstance(entry.get("dependencies"), list)
                or not all(isinstance(n, str) for n in entry["dependencies"])):
            raise ValueError(f"Malformed or duplicate package in {path}.")
        seen.add(entry["name"].casefold())
    data.setdefault("package", [])
    return data


def package_owner(root):
    """Map a dependency checkout back to the root whose lock controls it."""
    root = Path(root).resolve()
    if (root.parent.parent.name == "kicad-blocks" and root.parent.parent.parent.name == ".cache"
            and _COMMIT.fullmatch(root.parent.name)):
        return root.parents[3]
    return root


def checkout_path(root, entry):
    target = root / CACHE / entry["commit"] / entry["name"]
    if target.resolve() != target:
        raise ValueError(f"Refusing a symbolic link in the package cache at {target}.")
    return target


def installed_roots(root, *, strict=True):
    """Return one locked family. Browser discovery must still allow repairing a broken root."""
    root = package_owner(root)
    if not (root / MANIFEST).is_file():
        return [root]
    try:
        data = read_lock(root)
        if not data and not read_package(root)[1]:
            return [root]
        if data.get("manifest") != manifest_id(root):
            raise ValueError(f"{root.name} needs dependency installation. Use Manage → Libraries → Dependencies.")
        roots = [root]
        for entry in data.get("package", []):
            path = checkout_path(root, entry)
            if not path.is_dir():
                raise FileNotFoundError(f"Missing package {path.name}. Install dependencies for {root.name}.")
            roots.append(path)
        return roots
    except (OSError, ValueError):
        if strict:
            raise
        return [root]


def implementation_input(record, scratch):
    """Keep KiCad's project and session side effects out of the verified package tree."""
    source = record.implementation
    if package_owner(record.path.parent) == record.path.parent:
        return source
    # Keep the sheet hierarchy intact. Copying a single .kicad_sch breaks
    # relative sheet references when KiCad opens the temporary project.
    shutil.copytree(record.path, scratch)
    return scratch / source.relative_to(record.path)


def require_editable(root):
    root = Path(root).resolve()
    if package_owner(root) != root:
        raise ValueError(f"{root.name} is a locked Git dependency. Make a project-local copy to edit it "
                         "or edit the original Git library and update the dependency.")


def needs_install(root):
    if not (root / MANIFEST).is_file():
        return False
    try:
        installed_roots(root)
    except (ValueError, OSError):
        return True
    return False


def expand_roots(roots, *, strict=True):
    return list(dict.fromkeys(p for root in roots for p in installed_roots(root, strict=strict)))


def describe(root):
    root = package_owner(root)
    meta, deps = read_package(root)
    data = read_lock(root)
    lines = [f"{meta.get('name', root.name)} {meta.get('version', '')}".strip(),
             "Direct dependencies — " + (", ".join(sorted(deps)) or "none")]
    if (deps or data) and data.get("manifest") != manifest_id(root):
        lines.append("The manifest has changed or needs installation.")
    for entry in data.get("package", []):
        state = "" if checkout_path(root, entry).is_dir() else " (missing)"
        children = ", ".join(entry["dependencies"])
        lines.append(f"{entry['name']} {entry['version']}  {entry['commit'][:12]}{state}"
                     + (f" → {children}" if children else "") + f"\n    {entry['git']}  {entry['ref']}")
    return "\n".join(lines)

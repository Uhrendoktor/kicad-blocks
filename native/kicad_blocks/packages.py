"""Read the library package graph without running Git or accessing the network."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

from .versions import check_version, parse_requirement, parse_version

MANIFEST = "kicad-blocks.toml"
LOCK = "kicad-blocks.lock"
CACHE = Path(".cache/kicad-blocks")
MAX_PACKAGES = 128
_COMMIT = re.compile(r"[0-9a-f]{40}")
_NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}")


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


def _folder_name(root):
    name = re.sub(r"[^A-Za-z0-9_-]+", "-", root.name).lstrip("-_")[:64]
    return check_name(name or "library")


def manifest_template(root, version="0.1.0"):
    """Use one starter manifest for the native editor and command line."""
    parse_version(version)
    return (f'[package]\nname = "{_folder_name(root)}"\nversion = "{version}"\n\n[dependencies]\n'
            '# control = { path = "../control", version = "0.3" }\n'
            '# power = { git = "https://github.com/owner/power.git", version = "1.2" }\n')


def init(root, version="0.1.0"):
    root = Path(root).expanduser().resolve(strict=True)
    text = manifest_template(root, version)
    with (root / MANIFEST).open("x", encoding="utf-8") as file:
        file.write(text)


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
        if "version" in package:
            try:
                parse_version(package["version"])
            except ValueError as exc:
                raise ValueError(f"Invalid [package] version in {path}. {exc}") from exc
    for name, spec in deps.items():
        check_name(name)
        # A version-only dependency uses the named sibling folder. The same
        # download boundary and manifest checks apply as for an explicit path.
        if isinstance(spec, str):
            spec = {"version": spec}
        if isinstance(spec, dict) and set(spec) == {"version"}:
            deps[name] = spec = {"path": f"../{name}", **spec}
        if not isinstance(spec, dict) or ("git" in spec) == ("path" in spec):
            raise ValueError(f"{name} in {path} needs exactly one source, git or path.")
        if "version" in spec:
            parse_requirement(name, spec["version"])
        if "path" in spec:
            raw = spec["path"]
            if (not isinstance(raw, str) or not raw.strip() or any(ord(c) < 32 for c in raw)
                    or set(spec) - {"path", "version"}):
                raise ValueError(f"{name} needs a nonempty directory path and optionally a version.")
        elif not isinstance(spec["git"], str) or set(spec) - {"git", "tag", "branch", "rev", "version"}:
            raise ValueError(f"Invalid Git dependency {name} in {path}.")
        else:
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
                or not isinstance(entry.get("version"), str)
                or check_name(entry.get("name")).casefold() in seen
                or not isinstance(entry.get("dependencies"), list)
                or not all(isinstance(n, str) for n in entry["dependencies"])):
            raise ValueError(f"Malformed or duplicate package in {path}.")
        if "path" in entry:
            if ("git" in entry or not isinstance(entry["path"], str)
                    or not isinstance(entry.get("manifest"), str)):
                raise ValueError(f"Malformed path lock in {path}.")
        elif (not all(isinstance(entry.get(k), str) for k in ("commit", "git", "ref", "digest"))
              or not _COMMIT.fullmatch(entry["commit"]) or not re.fullmatch("[0-9a-f]{64}", entry["digest"])):
            raise ValueError(f"Malformed Git lock in {path}.")
        seen.add(entry["name"].casefold())
    data.setdefault("package", [])
    return data


def _git_checkout(root):
    for folder in (root, *root.parents):
        if (folder.parent.parent.name == "kicad-blocks" and folder.parent.parent.parent.name == ".cache"
                and _COMMIT.fullmatch(folder.parent.name)):
            return folder
    return None


def package_owner(root):
    """Return the editable library that owns this Git snapshot, including vendored subfolders."""
    root = Path(root).resolve()
    checkout = _git_checkout(root)
    return checkout.parents[3] if checkout else root


def path_source(folder, raw, *, boundary=None):
    """Resolve from the declaring manifest, never the process working directory or a lockfile."""
    boundary = _git_checkout(folder) or boundary
    target = Path(raw)
    if boundary and target.is_absolute():
        raise ValueError(f"Downloaded library paths must stay inside their Git repository: {raw}")
    target = (folder / target).resolve()
    if boundary and (not target.is_relative_to(boundary) or target.is_relative_to(boundary / CACHE)):
        raise ValueError(f"Downloaded library path escapes its repository: {raw}")
    if not target.is_dir():
        raise FileNotFoundError(f"Missing path dependency {raw} declared in {folder / MANIFEST}.")
    return target


def relative_path(root, destination):
    try:
        return Path(os.path.relpath(destination, root)).as_posix()
    except ValueError:  # The folder is on another Windows volume.
        return destination.as_posix()


def link_folder(root, text, destination):
    """Add a relative dependency to an unsaved draft, preserving comments and other tables."""
    target = Path(destination).resolve(strict=True)
    if target == root or not target.is_dir():
        raise ValueError("Choose a different block library folder.")
    require_editable(target)
    meta, deps = read_package(root, text)
    package, _ = read_package(target)
    name = package.get("name") or _folder_name(target)
    if name in deps or name == meta.get("name"):
        raise ValueError(f"{name} already appears in this manifest. Edit its existing entry.")
    spec = {"path": relative_path(root, target)}
    if "version" in package:
        spec["version"] = package["version"]
    fields = ", ".join(f"{key} = {json.dumps(value, ensure_ascii=False)}" for key, value in spec.items())
    entry = f"{name} = {{ {fields} }}\n"
    section = re.search(r"(?m)^[ \t]*\[[ \t]*dependencies[ \t]*\][ \t]*(?:#.*)?$", text)
    if section:
        index = section.end()
        draft = text[:index] + "\n" + entry + text[index:].removeprefix("\n")
    else:
        draft = text.rstrip() + "\n\n[dependencies]\n" + entry
    if read_package(root, draft) != (meta, {**deps, name: spec}):
        raise ValueError("Add the path manually under [dependencies].")
    return draft


def checkout_path(root, entry):
    target = root / CACHE / entry["commit"] / entry["name"]
    if target.resolve() != target:
        raise ValueError(f"Refusing a symbolic link in the package cache at {target}.")
    return target


def installed_packages(root):
    """Map dependency keys to folders using the owning library's lock."""
    if not (root / MANIFEST).is_file():
        return {}
    data = read_lock(root)
    if not data and not read_package(root)[1]:
        return {}
    if data.get("manifest") != manifest_id(root):
        raise ValueError(f"{root.name} needs dependency installation. Use Manage → Libraries → Dependencies.")
    by_name = {row["name"]: row for row in data.get("package", [])}
    found = {}
    visiting = {root}
    seen_paths = set()
    # Follow paths only from declarations. A lockfile alone must never
    # cause an arbitrary directory to be loaded as a library.
    def visit(folder, requirements):
        for name, spec in requirements.items():
            entry = by_name.get(name)
            if not entry or ("path" in spec) != ("path" in entry):
                raise ValueError(f"Install dependencies for {root.name} to resolve {name}.")
            if "path" in spec:
                path = path_source(folder, spec["path"])
                if entry["manifest"] != manifest_id(path):
                    raise ValueError(f"Requirements changed for {name}. Install dependencies for {root.name}.")
            else:
                ref = ref_for(spec)
                if ((entry["git"], entry["ref"]) != (spec["git"], ref)
                        or ("rev" in spec and entry["commit"] != ref)):
                    raise ValueError(f"Git lock for {name} conflicts with its manifest. "
                                     f"Install dependencies for {root.name}.")
                path = checkout_path(root, entry)
                if not path.is_dir():
                    raise FileNotFoundError(f"Missing package {name}. Install dependencies for {root.name}.")
            if "version" in spec:
                check_version(name, entry["version"], spec["version"])
            if path in visiting:
                raise ValueError(f"Library dependency cycle through {path}. Install dependencies for {root.name}.")
            if name in found:
                if found[name] != path:
                    raise ValueError(f"Conflicting installed paths for {name}.")
                continue
            if path in seen_paths:
                raise ValueError(f"Package folder {path} is declared under multiple names.")
            package, children = read_package(path)
            if package and package["name"] != name:
                raise ValueError(f"Expected package {name}, got {package['name']} from {path}.")
            if package.get("version", "") != entry["version"]:
                raise ValueError(f"Version changed for {name}. Install dependencies for {root.name}.")
            found[name] = path
            seen_paths.add(path)
            visiting.add(path)
            visit(path, children)
            visiting.remove(path)

    visit(root, read_package(root)[1])
    return found


def installed_roots(root, *, strict=True):
    """Return one locked family. Browser discovery must still allow repairing a broken root."""
    root = package_owner(root)
    try:
        found = installed_packages(root)
        return [root, *(found[key] for key in sorted(found))]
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
    direct = [f"{name} {spec.get('version', '')}".strip() for name, spec in sorted(deps.items())]
    lines = [f"{meta.get('name', root.name)} {meta.get('version', '')}".strip(),
             "Direct requirements — " + (", ".join(direct) or "none")]
    if (deps or data) and data.get("manifest") != manifest_id(root):
        lines.append("The manifest has changed or needs installation.")
    for entry in data.get("package", []):
        children = ", ".join(entry["dependencies"])
        label = f"{entry['name']} {entry['version']}".strip()
        if "path" in entry:
            source = f"Local folder · {entry['path']}"
        else:
            label += f"  {entry['commit'][:12]}"
            if not checkout_path(root, entry).is_dir():
                label += " (missing)"
            source = f"{entry['git']}  {entry['ref']}"
        lines.append(label + (f" → {children}" if children else "") + f"\n    {source}")
    return "\n".join(lines)

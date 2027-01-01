"""Read-only checks and comment-preserving edits for the modal library editor.

Only copied strings and positions cross the wx boundary. Git and recursive
resolution run in the existing worker after the user accepts the draft.
"""
from __future__ import annotations

import re
import tomllib
from pathlib import Path

from . import packages
from .versions import check_version, parse_version


def _entry(root, name, spec, locked):
    """Provide one row and a diagnostic without downloading anything."""
    kind = "Git" if "git" in spec else "Folder"
    source = spec.get("git") or spec.get("path", "")
    selector = next((key for key in ("tag", "branch", "rev") if key in spec), "")
    version = spec.get("version", "")
    row = {"name": name, "kind": kind, "source": source, "version": version, "selector": selector,
               "ref": spec.get(selector, ""), "installed": "", "state": "Not installed", "error": ""}
    match = locked.get(name, {})
    try:
        if kind == "Git":
            packages.check_source(source, allow_local=match.get("git") == source)
            if match.get("git") != source or match.get("ref") != packages.ref_for(spec):
                row["state"] = "Check on install"
            elif not packages.checkout_path(root, match).is_dir():
                row["state"] = "Download needed"
            else:
                row["installed"] = match["version"] or "Unversioned"
                row["state"] = "Locked"
                if version:
                    try:
                        check_version(name, match["version"], version)
                    except ValueError:
                        if selector == "rev":
                            raise
                        row["state"] = "Refresh needed"
        else:
            folder = packages.path_source(root, source)
            if folder == root:
                raise ValueError("A library cannot depend on itself.")
            package, _ = packages.read_package(folder)
            if package and package["name"] != name:
                raise ValueError(f'This library declares the name "{package["name"]}".')
            declared = package.get("version", "")
            row["installed"] = declared or "Unversioned"
            if version:
                check_version(name, declared, version)
            row["state"] = "Local"
    except (ValueError, OSError) as exc:
        row.update(state="Needs attention", error=str(exc))
    return row


class ManifestEditor:
    def __init__(self, root):
        self.root = Path(root).resolve()

    def installed(self):
        """Show the last resolved graph independently of the current draft."""
        root = packages.package_owner(self.root)
        try:
            lock = packages.read_lock(root)
            rows = []
            for entry in lock.get("package", []):
                ref = entry.get("commit", "")[:12]
                if ref and not packages.checkout_path(root, entry).is_dir():
                    ref += " (missing)"
                rows.append([entry["name"], entry["version"] or "—", ref or "Local",
                             ", ".join(entry["dependencies"]) or "—",
                             entry.get("path") or f'{entry["git"]}  {entry["ref"]}'])
            if lock and lock["manifest"] != packages.manifest_id(root):
                return rows, "Requirements changed since the last install."
            return rows, "" if rows else "No dependencies installed."
        except (ValueError, OSError) as exc:
            return [], str(exc)

    def inspect(self, text):
        try:
            if not text.strip():
                raise ValueError("Enter a [package] or [dependencies] table.")
            meta, deps = packages.read_package(self.root, text)
            lock = packages.read_lock(self.root)
            locked = {p["name"]: p for p in lock.get("package", [])}
            raw = tomllib.loads(text).get("dependencies", {})
            rows = []
            for name, spec in deps.items():
                row = _entry(self.root, name, spec, locked)
                if isinstance(raw[name], str) or set(raw[name]) == {"version"}:
                    row["kind"] = "Sibling"
                if name == meta.get("name"):
                    row.update(state="Needs attention", error="A library cannot depend on itself.")
                rows.append(row)
            return meta.get("name", ""), meta.get("version", ""), rows, ""
        except (ValueError, OSError) as exc:
            return "", "", [], str(exc)

    def change(self, text, action, original, values):
        """Mutate only the selected declaration. A rejected edit leaves the input intact."""
        import tomlkit

        try:
            doc = tomlkit.parse(text)
            name = values.get("name", "").strip()
            version = values.get("version", "").strip()
            if action == "package":
                packages.check_name(name)
                parse_version(version)
                if "package" not in doc:
                    doc["package"] = tomlkit.table()
                doc["package"].update(name=name, version=version)
            else:
                if "dependencies" not in doc:
                    doc["dependencies"] = tomlkit.table()
                deps = doc["dependencies"]
                if action == "remove":
                    del deps[original]
                else:
                    packages.check_name(name)
                    if any(key.casefold() == name.casefold() and key != original for key in deps):
                        raise ValueError(f"A dependency named {name} already exists.")
                    kind = values["kind"]
                    spec = {}
                    if kind == "Sibling":
                        if not version:
                            raise ValueError("Enter a version requirement or choose Folder.")
                    elif kind == "Git":
                        source = values["source"].strip()
                        packages.check_source(source)
                        spec["git"] = source
                        selector = values.get("selector", "")
                        if selector:
                            spec[selector] = values["ref"].strip()
                    else:
                        source = values["source"].strip()
                        if not source:
                            raise ValueError("Choose a local folder.")
                        spec["path"] = packages.relative_path(self.root, (self.root / source).resolve())
                    if original and original != name:
                        del deps[original]
                    if kind == "Sibling":
                        deps[name] = version
                    else:
                        if version:
                            spec["version"] = version
                        if name not in deps or not isinstance(deps[name], dict):
                            deps[name] = tomlkit.inline_table()
                        table = deps[name]
                        for key in set(table) - set(spec):
                            del table[key]
                        table.update(spec)
            draft = doc.as_string()
            _, _, rows, error = self.inspect(draft)
            if error:
                raise ValueError(error)
            for row in rows:
                if row["name"] == name and row["error"] and action != "remove":
                    raise ValueError(row["error"])
            return draft, ""
        except (ValueError, KeyError, OSError, tomlkit.exceptions.TOMLKitError) as exc:
            return text, str(exc)

    @staticmethod
    def styles(text):
        """Group adjacent tokens to keep native rich-text updates inexpensive."""
        from pygments.lexers.configs import TOMLLexer
        from pygments.token import Comment, Keyword, Name, String

        result = []
        if len(text) > 50000:
            return result
        for start, token, value in TOMLLexer().get_tokens_unprocessed(text):
            style = next((i for i, group in enumerate((Keyword, Name, String, Comment)) if token in group), -1)
            if style < 0:
                continue
            end = start + len(value)
            if result and result[-1][2] == style and result[-1][1] == start:
                result[-1] = (result[-1][0], end, style)
            else:
                result.append((start, end, style))
        # Scintilla positions count UTF-8 bytes, including text before each token.
        if text.isascii():
            return result
        offsets = [0]
        for char in text:
            offsets.append(offsets[-1] + len(char.encode("utf-8")))
        return [(offsets[start], offsets[end], style) for start, end, style in result]

    @staticmethod
    def help_for(key, before):
        if key == "version":
            if before.rfind("[package]") > before.rfind("[dependencies"):
                return "Package version, e.g. 1.4.0"
            return "Version requirement\n1.2    compatible releases\n~1.2   patch releases\n=1.2.0 exact release"
        return {
            "package": "Name and version of this library",
            "dependencies": "Libraries used by this package",
            "name": "Package name used by other libraries",
            "path": "Library folder relative to this manifest",
            "git": "Public HTTPS repository URL",
            "branch": "Git branch to follow on update",
            "tag": "Git release tag, e.g. v1.2.0",
            "rev": "Exact 40-character Git commit ID",
        }.get(key, "")

    @staticmethod
    def problem_line(text, message, dependency):
        """Return a one-based location only when it belongs to this draft."""
        if not dependency:
            if packages.LOCK in message:
                return 0
            match = re.search(r"\(at line (\d+), column \d+\)", message)
            if match:
                return int(match[1])
            if "(at end of document)" in message:
                return max(1, len(text.splitlines()))
            requirement = re.search(r"^Invalid version requirement for ([\w-]+)[.:]", message)
            if not requirement:
                return 0
            dependency = requirement[1]
        key = r"""["']?""" + re.escape(dependency) + r"""["']?"""
        in_dependencies = False
        for number, line in enumerate(text.splitlines(), 1):
            if line.lstrip().startswith("["):
                if re.match(r"\s*\[\s*dependencies\s*\.\s*" + key + r"\s*\]", line):
                    return number
                in_dependencies = bool(re.match(r"\s*\[\s*dependencies\s*\]", line))
            elif in_dependencies and re.match(r"\s*" + key + r"\s*=", line):
                return number
        return 0

    @staticmethod
    def complete(before):
        """Suggest keys valid for this table, excluding conflicting source selectors."""
        previous, _, line = before.rpartition("\n")
        prefix = re.search(r"[a-zA-Z0-9_-]*$", line)[0]
        headers = list(re.finditer(r"(?m)^\s*\[\s*([\w.-]+)\s*\]", previous))
        section = headers[-1][1] if headers else ""
        existing = {match[1] for match in headers}
        sections = [key for key in ("package", "dependencies") if key not in existing]
        inline = line.count("{") > line.count("}")
        if line.lstrip().startswith("[") and "]" not in line:
            options = [key + "]" for key in sections]
        elif inline or section.startswith("dependencies.") or section == "package":
            fields = line.split("{", 1)[1] if inline else previous[headers[-1].end():]
            keys = set(re.findall(r"(?:^|,)\s*([\w-]+)\s*=", fields, re.MULTILINE))
            if section == "package" and not inline:
                options = [item for item in ('name = ""', 'version = "0.1.0"') if item.split()[0] not in keys]
                options.extend("[" + key + "]" for key in sections)
            else:
                refs = {"branch", "tag", "rev"}
                candidates = ["version"]
                if not keys.intersection({"path", "git"}):
                    candidates.extend(["git"] if keys & refs else ["path", "git"])
                if "path" not in keys and not keys & refs:
                    candidates.extend(["branch", "tag", "rev"])
                options = [f'{key} = ""' for key in candidates if key not in keys]
        else:
            options = ["[" + key + "]" for key in sections]
            if section == "dependencies":
                # Keep the user's own package name when expanding a dependency.
                name = prefix or "power"
                options.extend([f'{name} = "1.2"',
                                f'{name} = {{ path = "../{name}", version = "1.2" }}',
                                f'{name} = {{ git = "https://github.com/owner/{name}.git", version = "1.2" }}'])
        return len(prefix), [option for option in options if option.startswith(prefix)]

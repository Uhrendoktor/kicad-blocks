# Install and share Git libraries

A library can declare the other block libraries it uses in `kicad-blocks.toml`. KiCad Blocks fetches their dependencies too. Once installed, the resulting set works offline. Git must be on the worker's PATH for a first download or an update. Use trusted public HTTPS repositories.

## Use someone else's library

1. Open **Preferences → Manage KiCad Blocks Libraries** in Eeschema or **Manage → Libraries…** in the floating browser.
2. Choose **Add from Git…**, enter the repository's HTTPS URL and select a parent directory. KiCad Blocks creates a new folder named after the repository. An existing folder is never overwritten.
3. After the worker finishes, expand the library in the browser. The installed child libraries appear with a **(Git)** label. Place blocks as usual. The project catalog includes their facades.

Already cloned the library? Choose **Add library…** and select its root. If the folder contains a manifest, registration waits for dependency installation. Opening or refreshing the browser restores missing packages and picks up changed requirements after a pull. Typing in the search box never runs Git.

Select the top-level library and choose **Dependencies…** to see its direct requirements, resolved versions, Git sources, abbreviated commit IDs and the children of each package. Removing a library registration removes its dependencies from discovery unless another library supplies them. The files remain on disk.

## Declare dependencies

Choose **Dependencies…** and edit the TOML in the top pane. For example, a motor-drive library might use a tagged power stage and a control library maintained on a branch. Replace the example URLs with your own.

```toml
[package]
name = "motor-drive"
version = "1.0.0"

[dependencies]
power = { git = "https://github.com/example/power.git", tag = "v1.4.0", version = "1.4" }
control = { git = "https://github.com/example/control.git", branch = "main" }
```

Choose **Save and install**. Commit both `kicad-blocks.toml` and the generated `kicad-blocks.lock` with the library. Keep the existing `KBlocks.kicad_sym` catalog and all `.kicad_block` directories under version control. The local download cache is disposable. Each dependency repository contains a library at its root and can have its own manifest. An existing library with no TOML can be used as a leaf.

Add the declared child facade to an implementation and publish it as described in [nested blocks](nesting-and-validation.md). The TOML declares where packages come from. KiCad's saved schematic still determines which blocks occur, which pins are connected and how often a component appears in the recursive BOM.

### Choose a Git revision

| Requirement | Resolution |
| --- | --- |
| `git` alone | Follow the remote default branch on first install and update. |
| `branch = "main"` | Follow that branch on first install and update. |
| `tag = "v1.4.0"` | Resolve this exact tag. |
| `rev` | Use a full lowercase 40-character commit ID. |
| Optional `version` | Check the selected checkout's declared stable version. A version requirement never selects a tag. |

Use at most one of `branch`, `tag` and `rev`. If a dependency declares a package name it must match its key in the parent's table. Use letters, digits, hyphens and underscores. A declared package version is a stable three-part number. For requirements, `1.4` or `^1.4` accepts 1.4.0 through the end of 1.x, `0.3` accepts 0.3.x, `~1.4` accepts 1.4.x and `=1.4.2` requires exactly 1.4.2. Prereleases and compound ranges are outside this first implementation.

### Install versus update

- **Save and install** reuses the root lockfile's exact commits for unchanged sources. It resolves new or changed Git selectors. Commit the lockfile so a teammate gets the same graph.
- **Save and update** checks all dependency refs again. The top-level library is your own local Git checkout. Pull its changes separately.
- A package shared by several parents is installed once per root. Every parent must agree on its name, Git URL and selector. Each version constraint must accept the selected commit. Conflicts and cycles stop installation.
- An updated package can contain a newer revision of a block. If a parent still requires the earlier revision, installation stops. Keep the original commit or deliberately review and republish the parent against the new block. Failed resolution leaves the previous lock in place.

Snapshots live under `.cache/kicad-blocks/<commit>/<package>`. Keep edits in a working library or a project-local copy. The installer refuses to overwrite a modified snapshot. Preserve your edits before removing a damaged cache and reinstalling. The lockfile describes the entire dependency graph of the top-level library. Nested lockfiles do not override it.

## Command line

From the repository's `plugin/kicad-blocks` folder, use the project's Python environment. The command line installs and inspects files without changing KiCad's library preferences.

```sh
python -m kicad_blocks.package_manager init /path/to/existing-library
python -m kicad_blocks.package_manager install /path/to/existing-library
python -m kicad_blocks.package_manager tree /path/to/existing-library
python -m kicad_blocks.package_manager update /path/to/existing-library
python -m kicad_blocks.package_manager install /path/to/existing-library --locked --offline
python -m kicad_blocks.package_manager clone https://github.com/example/motor-drive.git /path/to/new-folder
```

Use `--locked` in CI to reject any lockfile change and `--offline` to forbid downloading. For trusted local Git mirrors and tests, the CLI also accepts absolute `file://` URLs with `--allow-local`. Libraries downloaded over HTTPS cannot request local file access. Git credentials, SSH, submodules, symlinks and registry lookup are unsupported.

This manager installs **KiCad Blocks libraries**. It does not install KiCad itself or discover unrelated system symbol libraries, external footprints, 3D models or simulation resources referenced outside those repositories.

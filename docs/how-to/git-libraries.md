# Install and share local and Git libraries

A library can declare the other block libraries it uses in `kicad-blocks.toml`. KiCad Blocks follows nested dependencies automatically. Local folders work offline without Git. For a first download or a Git update, put Git on the worker's PATH and use trusted public HTTPS repositories.

## Link a local folder

Open **Manage → Libraries…** in the floating browser. Select your library and choose **Dependencies… → Link folder…**. Pick the other library’s root folder. Review the relative path in the draft or enter it directly in `kicad-blocks.toml`. For example, if the folders `drive` and `power` sit next to each other, put this in `drive/kicad-blocks.toml`.

```toml
[dependencies]
power = { path = "../power" }
```

Choose **Save and install**. The browser lists blocks from both folders. Refresh it after editing a local library. A path links to the original library in place. It needs no Git repository, copy or separate registration. A library with no dependencies can omit its own manifest.

Each path is relative to the manifest containing it. If `power/kicad-blocks.toml` declares `filter = { path = "../filter" }`, KiCad Blocks looks for `filter` next to `power`. The top-level lock tracks the resolved paths and dependency declarations. Local block files stay editable. Existing parent blocks still check the revision of each child.

For portability, share the whole folder layout together. Local manifests also accept absolute paths, which depend on your machine. A downloaded Git library can use a relative path to a subfolder in its repository. For a dependency outside the checkout, publish that dependency separately and use its Git URL.

## Use someone else's library

1. Open **Preferences → Manage KiCad Blocks Libraries** in Eeschema or **Manage → Libraries…** in the floating browser.
2. Choose **Add from Git…**, enter the repository's HTTPS URL and select a parent directory. KiCad Blocks creates a new folder named after the repository. An existing folder is never overwritten.
3. After the worker finishes, expand the library in the browser. The installed child libraries appear with a **(Git)** label. Place blocks as usual. The project catalog includes their facades.

Already cloned the library? Choose **Add library…** and select its root. If the folder contains a manifest, registration waits for dependency installation. Opening or refreshing the browser restores missing packages and picks up changed requirements after a pull. Typing in the search box never runs Git.

Select the top-level library and choose **Dependencies…** to see its direct requirements, resolved versions, local paths, Git sources, abbreviated commit IDs and the children of each package. Removing a library registration removes its dependencies from discovery unless another library supplies them. The files remain on disk.

## Declare dependencies

Choose **Dependencies…** and edit the TOML in the top pane. For example, a motor-drive library might use a tagged power stage and a local control library. Replace the example URL and path with your own.

```toml
[package]
name = "motor-drive"
version = "1.0.0"

[dependencies]
power = { git = "https://github.com/example/power.git", tag = "v1.4.0", version = "1.4" }
control = { path = "../control" }
```

Choose **Save and install**. Commit both `kicad-blocks.toml` and the generated `kicad-blocks.lock` with the library. Keep the existing `KBlocks.kicad_sym` catalog and all `.kicad_block` directories under version control. The local download cache is disposable. Each dependency points to a library root. Choose exactly one of `git` and `path` for each entry. Both accept an optional `version` requirement if the library declares its version in `[package]`.

Add the declared child facade to an implementation and publish it as described in [nested blocks](nesting-and-validation.md). The TOML declares where packages come from. KiCad's saved schematic still determines which blocks occur, which pins are connected and how often a component appears in the recursive BOM.

### Choose a source and version

| Requirement | Resolution |
| --- | --- |
| `path` | Read the local library directly. Git selectors do not apply. |
| `git` alone | Follow the remote default branch on first install and update. |
| `branch = "main"` | Follow that branch on first install and update. |
| `tag = "v1.4.0"` | Resolve this exact tag. |
| `rev` | Use a full lowercase 40-character commit ID. |
| Optional `version` | Check the selected library's declared stable version. A version requirement never selects a tag. |

Use at most one of `branch`, `tag` and `rev`. If a dependency declares a package name it must match its key in the parent's table. Use letters, digits, hyphens and underscores. A declared package version is a stable three-part number. For requirements, `1.4` or `^1.4` accepts 1.4.0 through the end of 1.x, `0.3` accepts 0.3.x, `~1.4` accepts 1.4.x and `=1.4.2` requires exactly 1.4.2. Prereleases and compound ranges are outside this first implementation.

### Install versus update

- **Save and install** reuses the root lockfile's exact commits for unchanged sources. It resolves new or changed Git selectors. Commit the lockfile so a teammate gets the same graph.
- **Save and update** checks all dependency refs again. For a top-level Git checkout, pull its changes separately.
- A package shared by several parents is installed once per root. Every parent must agree on its name and source, including any Git selector. Each version constraint must accept the selected version. Conflicts and cycles stop installation.
- An updated package can contain a newer revision of a block. If a parent still requires the earlier revision, installation stops. Keep the original commit or deliberately review and republish the parent against the new block. Failed resolution leaves the previous lock in place.

Git snapshots live under `.cache/kicad-blocks/<commit>/<package>`. Keep edits in a working library or a project-local copy. The installer refuses to overwrite a modified snapshot. Preserve your edits before removing a damaged cache and reinstalling. The lockfile describes the entire dependency graph of the top-level library. Nested lockfiles do not override it.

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

Use `--locked` in CI to reject any lockfile change and `--offline` to forbid downloading. For trusted local Git mirrors and tests, the CLI also accepts absolute `file://` URLs with `--allow-local`. Git dependencies cannot reference folders outside their own repositories. Git credentials, SSH, submodules, symlinks in downloads and registry lookup are unsupported.

This manager installs **KiCad Blocks libraries**. It does not install KiCad itself or discover unrelated system symbol libraries, external footprints, 3D models or simulation resources referenced outside those repositories.

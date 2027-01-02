# Install and share local and Git libraries

A library can declare the other block libraries it uses in `kicad-blocks.toml`. KiCad Blocks follows nested dependencies automatically. Local folders work offline without Git. For a first download or a Git update, put Git on the worker's PATH and use trusted public HTTPS repositories.

## Set the library version

Open **Libraries…** in the floating browser. **Add library → Create library…** writes a new manifest with version `0.1.0`. Double-click the library or select it and choose **Dependencies…**. Use **Edit library…** to change its package name and version. Keep the existing name if other libraries already depend on it. Each block keeps its own revision for checking schematic and layout changes.

Older libraries still work without a manifest. Opening **Dependencies…** prepares a draft for them. If a library already has dependencies but no version, **Edit library…** adds the package details.

## Manage dependencies without writing TOML

1. On **Dependencies**, choose **Add → Link folder…** for a local library or **Add → Add Git…** for a remote dependency. For Git, enter the package name and public HTTPS repository URL. Leave **Default branch** selected or specify a tag, branch or full commit ID.
2. Double-click a row to edit it. **Required version** accepts a Cargo requirement. With a known installed version, the menu offers compatible, exact and patch-level choices. Leave it blank for an unversioned folder or Git repository.
3. Compare **Requires** and **Installed**. Select a row to see its source and any conflict. **Needs attention** prevents saving until the problem is fixed. **Check on install**, **Download needed** and **Refresh needed** indicate a Git check that requires the installer.
4. Choose **Save and install** to reuse compatible commits. To check all Git sources again, select **Update Git versions** and choose **Save and update**. **Remove** edits the draft and keeps the library files on disk.

**Installed versions** shows the last installed dependency graph, including indirect dependencies. Both editable tabs share one draft. **Cancel** discards it. If installation fails, reopen **Dependencies…** to correct the draft while the original manifest remains unchanged.

### Edit the manifest directly

Open **kicad-blocks.toml** to edit the same declarations as text. Start typing a key for suggestions, or press **Ctrl+Space**. Hover over a key for its meaning. Under `[dependencies]`, type a package name and request suggestions for sibling, folder and Git entries. Inside an inline table, the suggestions omit keys that conflict with an existing source or revision.

The editor checks syntax, package fields, local versions and the existing lock file as you type. Errors appear below the affected line. Use **Show line** from the table to jump to the declaration. These checks do not contact Git. Saving starts the full dependency and nested block checks. To keep large drafts responsive, syntax colouring is limited to 50,000 characters.

## Link a local folder

Open **Libraries…** in the floating browser. Select your library and choose **Dependencies… → Add → Link folder…**. Pick the other library’s root folder. The draft includes its relative path and declared version. You can also edit the TOML directly. For example, these settings link `drive` to a sibling folder whose package is named `power` and declares version `1.4.2`.

```toml
[package]
name = "drive"
version = "0.1.0"

[dependencies]
power = { path = "../power", version = "1.4.2" }
```

Choose **Save and install**. The browser lists blocks from both folders. Refresh it after editing a local library. A path links to the original library in place. It needs no Git repository, copy or separate registration. For an unversioned folder the picker adds only `path`. You can still link it using `power = { path = "../power" }`.

Each path is relative to the manifest containing it. If `power/kicad-blocks.toml` declares `filter = { path = "../filter" }`, KiCad Blocks looks for `filter` next to `power`. The top-level lock tracks the resolved paths and dependency declarations. Local block files stay editable. Existing parent blocks still check the revision of each child.

For a versioned library in the adjacent folder with the same name, use the short form below or choose **Sibling** in the edit form. Here `power = "1.2"` means `power = { path = "../power", version = "1.2" }`. KiCad Blocks looks beside the declaring library. It has no central registry. Use an explicit `path` for any other location.

```toml
[dependencies]
power = "1.2"
```

For portability, share the whole folder layout together. Local manifests also accept absolute paths, which depend on your machine. A downloaded Git library can use a relative path to a subfolder in its repository. For a dependency outside the checkout, publish that dependency separately and use its Git URL.

## Use someone else's library

1. Open **Preferences → Manage KiCad Blocks Libraries** in Eeschema or **Libraries…** in the floating browser.
2. Choose **Add library → Add from Git…**, enter the repository's HTTPS URL and select a parent directory. KiCad Blocks creates a new folder named after the repository. An existing folder is never overwritten.
3. After the worker finishes, expand the library in the browser. The installed child libraries appear with a **(Git)** label. Place blocks as usual. The project catalog includes their facades.

Already cloned the library? Choose **Add library → Existing folder…** and select its root. If the folder contains a manifest, registration waits for dependency installation. Opening or refreshing the browser restores missing packages and picks up changed requirements after a pull. Typing in the search box never runs Git.

Select the top-level library and choose **Dependencies…** to see its direct requirements, resolved versions, local paths, Git sources, abbreviated commit IDs and the children of each package. Removing a library registration removes its dependencies from discovery unless another library supplies them. The files remain on disk.

## Declare dependencies

Choose **Dependencies… → kicad-blocks.toml**. For example, a motor-drive library might use a tagged power stage and a local control library. Replace the example URL and path with your own.

```toml
[package]
name = "motor-drive"
version = "1.0.0"

[dependencies]
power = { git = "https://github.com/example/power.git", tag = "v1.4.0", version = "1.4" }
control = { path = "../control", version = ">=0.3.2, <0.5" }
```

Choose **Save and install**. Commit both `kicad-blocks.toml` and the generated `kicad-blocks.lock` with the library. Keep the existing `KBlocks.kicad_sym` catalog and all `.kicad_block` directories under version control. The local download cache is disposable. Each dependency points to a library root. For an explicit source, choose either `git` or `path`. Both accept an optional `version` requirement if the library declares its version in `[package]`.

Add the declared child facade to an implementation and publish it as described in [nested blocks](nesting-and-validation.md). The TOML declares where packages come from. KiCad's saved schematic still determines which blocks occur, which pins are connected and how often a component appears in the recursive BOM.

### Choose a source and version

| Requirement | Resolution |
| --- | --- |
| `power = "1.2"` | Check the version of the sibling library in `../power`. |
| `path` | Read the local library directly. Git selectors do not apply. |
| `git` alone | Follow the remote default branch on first install and update. |
| `branch = "main"` | Follow that branch on first install and update. |
| `tag = "v1.4.0"` | Resolve this exact tag. |
| `rev` | Use a full lowercase 40-character commit ID. |
| Optional `version` | Check the selected library’s declared version. To select a specific Git tag, use `tag`. |

Use at most one of `branch`, `tag` and `rev`. If a dependency declares a package name it must match its key in the parent's table. Use letters, digits, hyphens and underscores. Use a full semantic version such as `1.4.2` for the library itself. Dependency requirements follow these Cargo-style rules.

| Dependency version | Accepted releases |
| --- | --- |
| `1.4.2` or `^1.4.2` | At least 1.4.2 and below 2.0.0 |
| `0.3` | 0.3.x |
| `~1.4.2` | At least 1.4.2 and below 1.5.0 |
| `1.4.*` | 1.4.x |
| `=1.4.2` | Exactly 1.4.2 |
| `>=1.2, <1.5` | At least 1.2.0 and below 1.5.0 |

A prerelease needs an explicit requirement for that release series. For example, `1.4.2-rc.1` accepts `1.4.2-rc.2` and `1.4.2`, and excludes `1.4.3-rc.1`. Build metadata such as `+board.3` has no effect on comparisons. A version requirement needs a declared package version. A version check applies to the selected source. It does not search remote tags for a matching version.

### Install versus update

- **Save and install** reuses compatible locked commits. When a new requirement excludes the locked version, it checks that Git source again and keeps unrelated pins. A fixed `rev` always selects the specified commit. Commit the lockfile so a teammate gets the same graph.
- **Update Git versions** switches the primary action to **Save and update** and checks all dependency refs again. For a top-level Git checkout, pull its changes separately.
- A package shared by several parents is installed once per root. Every parent must agree on its name and source, including any Git selector. Each version constraint must accept the selected version. Conflicts and cycles stop installation.
- An updated package can contain a newer revision of a block. If a parent still requires the earlier revision, installation stops. Keep the original commit or deliberately review and republish the parent against the new block. Failed resolution leaves the previous lock in place.

Git snapshots live under `.cache/kicad-blocks/<commit>/<package>`. If a lockfile does not match the declared Git source, selector or explicit commit, the browser marks dependencies as needing installation instead of loading the inconsistent snapshot. Keep edits in a working library or a project-local copy. The installer refuses to overwrite a modified snapshot. Preserve your edits before removing a damaged cache and reinstalling. The lockfile describes the entire dependency graph of the top-level library. Nested lockfiles do not override it.

## Command line

From the repository's `native` folder, use the project's Python environment. The command line installs and inspects files without changing KiCad's library preferences.

```sh
python -m kicad_blocks.package_manager init /path/to/existing-library --version 1.0.0
python -m kicad_blocks.package_manager install /path/to/existing-library
python -m kicad_blocks.package_manager tree /path/to/existing-library
python -m kicad_blocks.package_manager update /path/to/existing-library
python -m kicad_blocks.package_manager install /path/to/existing-library --locked --offline
python -m kicad_blocks.package_manager clone https://github.com/example/motor-drive.git /path/to/new-folder
```

Use `--locked` in CI to reject any lockfile change and `--offline` to forbid downloading. For trusted local Git mirrors and tests, the CLI also accepts absolute `file://` URLs with `--allow-local`. Git dependencies cannot reference folders outside their own repositories. Git credentials, SSH, submodules, symlinks in downloads and registry lookup are unsupported.

This manager installs **KiCad Blocks libraries**. It does not install KiCad itself or discover unrelated system symbol libraries, external footprints, 3D models or simulation resources referenced outside those repositories.

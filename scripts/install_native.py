"""Install the staged Blocks extension with KUA after closing all KiCad processes."""

from __future__ import annotations

import argparse
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install-dir", type=Path, required=True, help="KiCad KIFACE directory")
    parser.add_argument("--proxy-dir", type=Path, required=True, help="Matching KUA proxies")
    parser.add_argument(
        "--manifest", type=Path,
        default=Path("build/native/plugins/kicad_blocks_native/kua-plugin.toml"),
    )
    args = parser.parse_args()
    if not args.manifest.is_file():
        parser.error(f"Build the native extension first. No staged manifest at {args.manifest}")
    from kicad_unstable_api import read_plugin_manifest
    from kicad_unstable_api.plugin import install_plugin_now

    manifest = read_plugin_manifest(args.manifest)
    if (manifest.extension_id != "org.uhrendoktor.kicadblocks"
            or manifest.python_entry != "extension" or not manifest.kua_version):
        parser.error("Expected the staged KiCad Blocks KUA manifest.")
    install_plugin_now(
        install_dir=args.install_dir,
        proxy_dir=args.proxy_dir,
        kua_version=manifest.kua_version,
        plugin_manifest=manifest.path,
    )
    print(f"Installed KiCad Blocks {manifest.plugin_version} in {args.install_dir}")


if __name__ == "__main__":
    main()

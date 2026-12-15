"""Build the thing you drop into Firebase Hosting so NOVA can update itself.

    python ota_publish.py --version 0.14.0 --site nova-a9206.web.app --notes "..."

It writes ota-deploy/, which holds exactly what has to be published:

    ota/manifest.json          the release list
    ota/files/<path>           every file of the release, at the path NOVA expects

and a zip of that folder for drag-and-drop. It prints the file list with sizes so
the publish is a known quantity, not a guess. Nothing here talks to the network;
uploading is a separate, deliberate step.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.core import ota


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Build a NOVA OTA deploy folder.")
    parser.add_argument("--version", required=True, help="release version, e.g. 0.14.0")
    parser.add_argument("--site", default="nova-a9206.web.app",
                        help="Hosting site, hostname or full manifest URL")
    parser.add_argument("--notes", default="", help="one line shown in Settings")
    parser.add_argument("--source", default=".", help="code folder to publish")
    parser.add_argument("--out", default="ota-deploy", help="deploy folder to write")
    parser.add_argument("--base-url", default="",
                        help="override the file base URL (defaults to the site)")
    parser.add_argument("--zip", default="", help="zip path (defaults beside the folder)")
    args = parser.parse_args(argv)

    source = Path(args.source).resolve()
    manifest_url = ota.manifest_url_from_site(args.site)
    if not manifest_url:
        print("That site or URL could not be read as a Hosting site.", file=sys.stderr)
        return 2
    site_host = manifest_url.split("://", 1)[1].split("/", 1)[0]
    base_url = args.base_url or ("https://" + site_host + "/ota/files/")

    out = Path(args.out).resolve()
    manifest = ota.build_manifest(source, args.version, base_url, args.notes,
                                  skip_extra=(out.name,))
    tree = ota.publish_tree(source, manifest)

    if out.exists():
        shutil.rmtree(out)
    for relative, path in tree.items():
        target = out / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if path is None:
            target.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        else:
            shutil.copy2(path, target)

    zip_path = Path(args.zip).resolve() if args.zip else out.with_suffix(".zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(out.rglob("*")):
            if path.is_file():
                bundle.write(path, path.relative_to(out).as_posix())

    total = sum(item["size"] for item in manifest["files"])
    print("Release %s for %s" % (manifest["version"], site_host))
    print("Manifest URL : %s" % manifest_url)
    print("Base URL     : %s" % manifest["base_url"])
    print("Files        : %d (%s total)" % (len(manifest["files"]), _human(total)))
    print("Folder       : %s" % out)
    print("Zip          : %s (%s)" % (zip_path, _human(zip_path.stat().st_size)))
    print("")
    print("Files in the deploy, under ota/:")
    for item in manifest["files"]:
        print("  %-60s %8s  %s" % (item["path"], _human(item["size"]),
                                   item["sha256"][:12]))
    print("")
    print("Drop the zip into the Firebase console for %s (Hosting, then the upload "
          "box), or unzip it and drag the ota folder in." % site_host)
    return 0


def _human(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return ("%d %s" % (value, unit)) if unit == "B" else ("%.1f %s" % (value, unit))
        value /= 1024.0
    return "%d B" % size


if __name__ == "__main__":
    raise SystemExit(main())

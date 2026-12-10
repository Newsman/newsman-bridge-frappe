"""Writes sites/assets of a bench from the bundles already built in its apps.

The frappe/erpnext image has the built bundles in apps/<app>/<app>/public/dist but keeps
sites/assets on a volume of its own. Without sites/assets/assets.json the website pages cannot
be rendered, which some tests do. Run from the bench folder: python3 frappe_assets_manifest.py
"""

import json
import os
import re
from pathlib import Path

bench = Path.cwd()
assets = bench / "sites" / "assets"
assets.mkdir(exist_ok=True)
manifest: dict[str, str] = {}
rtl: dict[str, str] = {}
for app in (bench / "sites" / "apps.txt").read_text().split():
    public = bench / "apps" / app / app / "public"
    if not public.is_dir():
        continue
    link = assets / app
    if not link.exists():
        os.symlink(public, link)
    for folder, target in (("js", manifest), ("css", manifest), ("css-rtl", rtl)):
        for built in sorted((public / "dist" / folder).glob("*.bundle.*")):
            name = re.sub(r"\.bundle\.[A-Z0-9]+\.", ".bundle.", built.name)
            if name.endswith(".map"):
                continue
            target[name] = f"/assets/{app}/dist/{folder}/{built.name}"
(assets / "assets.json").write_text(json.dumps(manifest, indent=1))
(assets / "assets-rtl.json").write_text(json.dumps(rtl, indent=1))
print(f"{len(manifest)} bundles, {len(rtl)} right-to-left")

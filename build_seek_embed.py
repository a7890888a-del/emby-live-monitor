#!/usr/bin/env python3
"""Build the Shadow DOM stylesheet + body fragment for the embedded seek station."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "seek-panel" / "static"
PUBLIC = ROOT / "public"

style = (STATIC / "style.css").read_text(encoding="utf-8")
# The embedded module always follows the portal's dark theme; drop the legacy
# html[data-theme="dark"] override lines so they cannot beat the portal layer.
style = "\n".join(line for line in style.splitlines() if 'data-theme="dark"' not in line)
style = style.replace(":root{", ":host{", 1)
style = style.replace("html{font-size:15px;-webkit-text-size-adjust:100%}", ":host{font-size:15px;-webkit-text-size-adjust:100%}")
style = re.sub(r"(^|\n)body\{", r"\1:host{", style, count=1)
override = (STATIC / "embed-override.css").read_text(encoding="utf-8")
(PUBLIC / "seek-embed.css").write_text(style + "\n\n" + override, encoding="utf-8")

html = (STATIC / "index.html").read_text(encoding="utf-8")
body = html.split("<body>", 1)[1].split("<script", 1)[0].strip()
(PUBLIC / "seek-fragment.html").write_text(body + "\n", encoding="utf-8")
print("built seek-embed.css and seek-fragment.html")

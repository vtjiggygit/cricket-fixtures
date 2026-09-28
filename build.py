"""Inline data.json into index.src.html -> site/index.html (one request, no JS fetch)."""
import json
import pathlib

here = pathlib.Path(__file__).parent
data = json.loads((here / "data.json").read_text(encoding="utf-8"))
blob = json.dumps(data, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
html = (here / "index.src.html").read_text(encoding="utf-8").replace("/*DATA*/", blob)
out = here / "site" / "index.html"
out.parent.mkdir(exist_ok=True)
out.write_text(html, encoding="utf-8")
print(f"wrote {out} ({len(html):,} bytes, {len(data['matches'])} matches)")

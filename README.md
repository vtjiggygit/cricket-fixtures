# India men's cricket fixtures

Mobile-first schedule and results page for India men's internationals, times in Pacific.
Served by Caddy at https://cricket.vtjiggy.duckdns.org from `site/`.

- `data.json` — schedule snapshot copied from ESPNcricinfo's India fixtures page
- `index.src.html` — page template (styles, rendering, Open-Meteo weather)
- `build.py` — inlines `data.json` into the template and writes `site/index.html`

Rebuild after editing data or template:

    python build.py

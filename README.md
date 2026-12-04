# India men's cricket fixtures

Mobile-first schedule and results page for India men's internationals, times in Pacific.
Served by Caddy at https://cricket.vtjiggy.duckdns.org from `site/`.

- `data.json` — schedule snapshot copied from ESPNcricinfo's India fixtures page
- `index.src.html` — page template (styles, rendering, Open-Meteo weather)
- `build.py` — inlines `data.json` into the template and writes `site/index.html`
- `server.py` — score service on 127.0.0.1:5210 (`/api/match/<series>/<match>`), a trimmed copy of ESPN's public
  match summary, cached 15 s while play is on; Caddy routes `/api/*` to it. Tapping a match opens its scorecard
  in the page (`#m/<series>/<match>`), refreshing every 30 s while live.
- `start_cricket.ps1` — starts `server.py` if it isn't answering; run every 5 min by the `CricketScores-App`
  scheduled task, so it also restarts it after a crash or reboot

Rebuild after editing data or template:

    python build.py

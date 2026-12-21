# Czech sandstone climbing

Site: <https://sandstone-czech.fyi/>

Hourly rain data from CHMI open data → drying estimates for Czech sandstone
crags, plus practical dossiers (getting there, where to sleep, what to climb).

**Note:** verdicts are estimates. Climbing on Czech sandstone is only allowed on
dry rock — «Lezení je povoleno jen na suchých skalách».

## What it does

- Pulls hourly precipitation for CHMI stations near each crag.
- Computes whether the rock is likely dry, drying, or stale (data age matters).
- Renders a static site: index table + one page per crag.
- Deploys automatically to Cloudflare via `git push`; a launchd job refreshes
  the data twice a day.

## Crags

Adršpach, Broumov, Děčín (Labské pískovce), Harrachov, Hrubá Skála, Prachov,
Srbsko / Karlštejn, Teplice nad Metují, Tisá.

## Files

- `sandstone_rain.py` — data ingestion (CHMI → `rain.db`) and `conditions()`.
- `export_pages.py` — static HTML export into `_site/`.
- `deploy.sh` — pipeline (`update` / `recent` / `export` / `full` / `publish`).
- `assets/favicon.svg` — site icon.
- `infra/` — launchd plists + installer for the schedule.
- `_site/` — generated site (committed for deployment).

## Run locally

```sh
python3 sandstone_rain.py update
python3 sandstone_rain.py recent --days 7
python3 export_pages.py
```

## Data

CHMI open data (Czech Hydrometeorological Institute). Route/status references
point to [theCrag](https://www.thecrag.com/) and the official ČHS rules
([horosvaz.cz](https://www.horosvaz.cz/)).

## License

MIT — see [LICENSE](LICENSE).

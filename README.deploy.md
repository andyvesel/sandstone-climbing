# Deploy (task 7) — Cloudflare Pages + scheduled ingestion

Static export architecture. No Node/wrangler required for building; Cloudflare
Pages servers plain HTML.

## What the pipeline does

1. **`python3 sandstone_rain.py update`** — ingests current CHMI data into
   `rain.db` (stations, hourly precipitation, meteo).
2. **`python3 sandstone_rain.py recent --days 7`** — backfills the rolling daily
   window (required — the root daily file retains only ~1 week).
3. **`python3 export_pages.py`** — reads `rain.db` and renders one static HTML
   page per crag into `_site/`, plus `_site/index.html`.
4. **`deploy.sh`** runs steps 1–3 together.

## Deploying to Cloudflare Pages

Option A — Git integration (recommended):

- Put the repo on GitHub/GitLab (or any provider Cloudflare Pages supports).
- Cloudflare Pages → Create project → connect the repo.
- Build settings:
  - **Framework preset**: None
  - **Build command**: `chmod +x deploy.sh && ./deploy.sh`
  - **Build output directory**: `_site`
- Every push redeploys; the build runs ingestion + export server-side (the CI
  has Python 3.9+).

Option B — Wrangler CLI (requires Node):

```bash
npm install -g wrangler
wrangler login
npx wrangler pages deploy _site --project-name your-project
```

## Scheduled freshness (task 8 / cron)

Static pages are only as fresh as the last build. Keep conditions current with
a scheduled rebuild.

**Status: prepared but not activated.** A complete macOS `launchd` schedule is
bundled under `infra/` (see below), but the current project lives under
`~/Documents/...`, and on macOS that folder is protected by TCC even for the
user's own launchd jobs — `deploy.sh` fails with `Operation not permitted`.
The jobs were tested, unloaded, and their installed plists removed.

**To activate later, one of:**

- **Move the working project out of TCC-protected paths** (recommended), e.g.
  to `~/Library/Application Support/sandstone-rain/` or outside `~/Documents`,
  then:

  ```bash
  ./install-schedule.sh          # copies infra/*.plist -> ~/Library/LaunchAgents + launchctl load
  launchctl list | grep sandstonerain
  ```

- **Grant the launcher Full Disk Access / Documents access** in
  System Settings → Privacy & Security (depends on how the GUI agent is run).

- **Cloudflare/Git scheduled path**: e.g. GitHub Actions cron that runs
  `./deploy.sh full` and pushes fresh `_site/`; Cloudflare Pages rebuilds from
  git. Works without this machine.

The bundled schedule (handoff section 10 physics of the data):

| Job | Schedule | Action |
|---|---|---|
| `com.sandstonerain.update` | every 3600 s (`StartInterval`) + at load | `./deploy.sh update` — ingest CHMI |
| `com.sandstonerain.recent` | daily 04:40 (`StartCalendarInterval`) | `./deploy.sh recent` — backfill rolling 7-day window |

`update` is hourly because the root daily file retains only ~1 week and the
current month is only written forward. See `infra/*.plist` and
`install-schedule.sh`.

Logs: `.deploy/launchd-*.{out,err}.log` and dated `.deploy/YYYY-MM-DD.log`.

## Files

| File | Role |
|---|---|
| `export_pages.py` | Renders `_site/*.html` from `rain.db` |
| `deploy.sh` | Modes: `update` / `recent` / `export` / `full` (ingest + export) |
| `install-schedule.sh` | Installs the two launchd plists and loads them |
| `infra/com.sandstonerain.{update,recent}.plist` | launchd job definitions |
| `_site/` | Build output — commit it for Git-integration deploy |
| `pages/srbsko.html` | Original static pilot (EDITABLE SOURCE only) |

Do not hand-edit `_site/`; regenerate with `deploy.sh full`.
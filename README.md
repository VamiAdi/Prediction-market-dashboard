# Prediction-market dashboard with calibration analysis

AI in Practice homework.

The project tracks live probabilities on **Polymarket** and **Manifold Markets** and answers two questions:
*are 70% markets right about 70% of the time?* and *which platform is better calibrated?*

- **Live dashboard:** [Public Dashboard](https://<username>.github.io/<repo>/) (GitHub Pages, served from `/docs`)
- **Data:** public read-only APIs (Polymarket Gamma + CLOB, Manifold). No API keys are needed.
- **Analysis:** reliability diagram with Wilson intervals, Brier score with Murphy decomposition, log loss, ECE,
  logistic calibration slope, bootstrap test of the platform difference.

---

## 1. README on usage

### Requirements

Python 3.11+ and a public GitHub repo (for Pages and the scheduled data updates).

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows (Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt
```

### Step 0: check API access

```bash
python check_access.py
```

The script probes every endpoint the project needs (Polymarket Gamma `/events`, `/markets`, `/public-search`;
Polymarket CLOB `/prices-history`; Manifold `/v0/markets`, `/v0/search-markets`, `/v0/bets`) and checks that the
fields the code relies on are present. It writes `access_report.json` and exits with code 1 if a required probe fails.
`/midpoint` (CLOB) and the Data API `/trades` are optional and not used by the pipeline.

### Collect data

```bash
python -m pmcal.collect resolved    # calibration dataset from resolved markets (10-20 min)
python -m pmcal.collect snapshot    # one live snapshot of current probabilities
```

- `resolved` lists resolved YES/NO markets on both platforms (most traded first, `--pm` / `--mf` cap the count, default 1500 each)
  and records each market's price at 25%, 50% and 90% of its lifetime. Output: `data/resolved.csv`.
- `snapshot` logs the current probability of the top markets plus markets matching the keywords in `config.json`.
  Output: `data/snapshots.csv` (appended; rows older than `keep_days` are dropped).

`config.json`:

| key | meaning |
|---|---|
| `top_n` | markets logged per platform in every snapshot |
| `keywords` | selected events to track (searched on both platforms) |
| `keep_days` | how long snapshot rows are kept |

### Build and view the dashboard

```bash
python -m pmcal.analysis                 # writes docs/data/summary.json
python -m http.server -d docs 8000       # open http://localhost:8000
pytest -q                                # unit tests of the statistics
```

The page must be opened through a web server (not `file://`), because it loads `data/summary.json` with `fetch`.
Offline test with synthetic data (the page then shows a "Demo data" banner):

```bash
python -m pmcal.demo && python -m pmcal.analysis --data-dir data_demo --demo
```

### What the dashboard shows

- **Calibration of resolved markets:** reliability diagram (10 bins, 95% Wilson intervals) per platform, a selector for the
  forecast horizon (25% / 50% / 90% of market lifetime), the share of 65-75% markets that resolved YES, a metrics table
  (n, base rate, Brier, log loss, ECE, calibration slope) and the bootstrap Brier difference between platforms.
- **Live probabilities:** latest snapshot of the most traded markets, filterable by platform.
- **Tracked time series:** every logged market with at least **5 snapshots**, in a searchable, scrollable list sorted by volume;
  hovering anywhere on the chart shows the nearest data point. Markets that dropped out of the latest snapshot (for example
  because they were resolved) stay in the list and are marked as inactive, so the list does not shrink from run to run.

#### How the tracked list stays stable

The number of tracked markets used to change from run to run, because each snapshot logs the currently most traded events
(Polymarket `top_n` counts *events*, and one event can contain dozens of markets) and the list only showed markets present
in the latest snapshot. Three rules make it stable:

1. **All logged markets are kept.** A market is listed if it appears in the log, even if it is no longer in the latest snapshot.
2. **At least 5 snapshots are required** (`min_snapshots` in `pmcal/analysis.py`), so new or briefly listed markets do not
   produce one- or two-point "charts".
3. **The list only grows within the log window.** Snapshot rows older than `keep_days` (default 21) are deleted, so a market leaves
   the list only when fewer than 5 of its rows remain in that window. Increase `keep_days` in `config.json` to keep markets longer.

The size of the list therefore depends on `top_n`, the `keywords` and `keep_days`; for a fixed set of events, restrict logging to
selected keywords and lower `top_n`.

### Automatic updates and deployment

1. Pushed the repo to GitHub and made it public.
2. *Settings -> Actions -> General -> Workflow permissions -> Read and write permissions*.
3. *Settings -> Pages -> Deploy from a branch -> `main` / `/docs`*.

`.github/workflows/update.yml` runs three times a day at 06:15, 14:15 and 22:15 Budapest time (the cron is in UTC, so
these are `15 5`, `15 13` and `15 21` in winter time) and every Sunday it also rebuilds the resolved-market dataset. Each run:
API access check, live snapshot, (weekly) resolved dataset, `pmcal.analysis`, then commit of `data/` and `docs/data/`.
It can also be started manually (*Actions -> update-data -> Run workflow*, which includes the `resolved` step).

### Repository layout

```
check_access.py        API access probe
config.json            tracked-markets configuration
pmcal/api.py           Polymarket + Manifold clients (retry/backoff, defensive parsing)
pmcal/collect.py       snapshot + resolved-market dataset builder
pmcal/analysis.py      statistics + docs/data/summary.json builder
pmcal/demo.py          synthetic data for offline testing
docs/index.html        dashboard (GitHub Pages root)
tests/                 pytest unit tests
.github/workflows/     scheduled data update
```

---

## 2. Method in brief

- **Forecast definition.** The final price of a resolved market is 0 or 1 and carries no information, so each market's forecast
  is its price at a fixed fraction (25%, 50%, 90%) of its lifetime (creation to close).
  Polymarket prices come from CLOB `/prices-history` (YES token), Manifold prices from the bet log (`probAfter`).
- **Sample.** Binary YES/NO markets that resolved to YES or NO (cancelled and 50/50 markets are dropped), with a minimum
  volume filter (Polymarket $1000, Manifold 500 mana), most traded first. My run produced roughly 1,450-1,500 markets per
  platform and horizon.
- **Metrics.** Brier score (0.25 = always saying 50%), log loss, expected calibration error (ECE), and the slope `b` of
  `y ~ a + b*logit(p)` (`b < 1`: overconfident, `b > 1`: underconfident). The platform comparison is an unpaired bootstrap of the
  Brier difference.
- **Limitations.** Manifold uses play money and Polymarket real money; the question mixes differ; the volume filter makes the
  sample selective (the Polymarket sample is dominated by large, well-known events); a price at a fixed lifetime fraction mixes
  markets of very different duration; the 90% horizon is nearly trivial because many prices have already moved close to 0 or 1.
  Differences between platforms are descriptive, not causal.

---

## 3. Experiences and lessons learned

### AI tools used

- **Claude (Anthropic), in the claude.ai chat:** the only copilot, used for planning, writing code and debugging.
- **GitHub Actions** as the automation and data-collection environment.

### Key prompts (translated from Hungarian)

1. *"Build a project from this description. The most important thing first: check whether we can reach the required
   APIs (and any additional ones), report to me, then build the project. Ask if something is unclear."* 
   -> led to `check_access.py` before any other code.
2. *"Is there another way to reach the failing endpoints and retry, or is it not worth it? Are the failing ones
   essential, can they be replaced?"* -> separated required endpoints from optional ones and led to the "run collection in GitHub Actions" decision.
3. *"Each market should be in the "Tracked time-series" list and it should be scrollable, also make the hover area on the chart bigger."* -> searchable list and
   index-mode tooltip.
4. *"The Action should run every day at 6:15, 14:15 and 22:15 so the data is consistent. What should I write for the scheduling?"* -> UTC conversion of the cron schedule.

### What had to be fixed by hand or after diagnosis

| Problem | Cause | Fix |
|---|---|---|
| Real API behaviour unknown | Assistant had no internet access | Wrote `check_access.py` first; ran it locally and in Actions |
| CLOB (`clob.polymarket.com`) unreachable from home network (TLS handshake reset, also with IPv4) while Gamma and Manifold worked | Network path, not the code | Ran the collection in GitHub Actions, where `/prices-history` works, and pulled the CSVs |
| `check_access` failed on Manifold `/v0/bets` | Probe used the newest market, which often has no bets yet (empty list) | Probe a busy market from `search-markets` |
| `check_access` failed on Manifold `/v0/markets` | Probe required `probability`, which non-binary markets do not have | Removed the field from the required list |
| Polymarket resolved dataset had **0 rows** (only Manifold rows) | Gamma caps the page size at 100 (the code stepped the offset by 500, skipping pages), and `order=volume` does not sort by volume (`volumeNum` does) | Rewrote `pm_resolved`: 100-row pages, correct offset step, auto-detection of a working order field. Found with a small diagnostic script |
| `UnicodeEncodeError` when writing `summary.json` on Windows | Default `cp1252` encoding and a market title with a special character | `encoding="utf-8"` when writing JSON and reading `config.json` |
| Time-series list showed only 12 markets | Hard-coded limit in `_live_and_series` | Include every market with at least five snapshots (points thinned to 120 per series) and add a search box |
| Hard-to-hit chart tooltip | Default Chart.js hover needs the pointer on the point | `interaction: {mode: 'index', intersect: false}` and a larger hit radius |
| Cron times | GitHub Actions cron runs in UTC | Converted Budapest times to UTC (changes by one hour with summer time) |

### Lessons learned

- **Probe the external services before building on them.** A 30-line access check saved days of guessing and separated "my network is the problem"
  from "my code is the problem".
- **Silent failures are dangerous.** The first collector returned an empty list when a request failed, so a whole platform could disappear
  from the dataset without any error. The one-line check `groupby(['platform','frac']).size()` after every collection is what exposed it.
- **Do not trust an API parameter just because it exists.** Sorting and paging parameters of the Gamma API behaved differently from what the code assumed
  (`limit` cap, ordering field). A small diagnostic that prints a few raw records answers such questions faster than reading documentation.
- **AI-generated code is fast but untested against reality.** The assistant's statistics were verified with synthetic data and unit tests, but the data
  collection only became correct after several rounds of running it and feeding the output back.
- **Platform details matter on Windows:** default file encodings, `curl` being an alias for `Invoke-WebRequest` in PowerShell (use `curl.exe`),
  and `.venv` paths.
- **Calibration depends on the definition of the forecast.** Choosing the price at a fixed fraction of lifetime, and showing several horizons,
  matters more for the result than the choice of metric. The late horizon is easy by construction.
- **Scheduling:** UTC cron, possible delays of scheduled workflows, and daylight-saving changes make "exactly 06:15" only approximate.
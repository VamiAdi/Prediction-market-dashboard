# Prediction-market dashboard with calibration analysis

BME MSc "AI in Practice" homework #25. Tracks live probabilities on **Polymarket** and **Manifold Markets**,
and answers: *are 70% markets right 70% of the time?* - and which platform is better calibrated.

* Live dashboard: `docs/index.html` (static page, Chart.js; deploy with GitHub Pages from `/docs`)
* Data: free public read-only APIs, **no API keys needed**
* Analysis: reliability diagram with Wilson CIs, Brier score (+ Murphy decomposition), log loss, ECE,
  logistic calibration slope, bootstrap test of the platform difference

## 0. Check API access first (checkpoint before Nov 20)

```bash
pip install -r requirements.txt
python check_access.py        # writes access_report.json, exit code 1 if a required probe fails
```

Probes: Polymarket Gamma (`/events`, `/markets`, `/public-search`), Polymarket CLOB (`/prices-history`, `/midpoint`),
Polymarket Data API (`/trades`), Manifold (`/v0/markets`, `/v0/search-markets`, `/v0/bets`) and checks that the
fields the code relies on exist.

> **Access status:** _paste the output of `python check_access.py` here after running it on your machine._
> (The project was scaffolded in a sandbox without internet access, so the endpoints were validated against the
> official docs only. The analysis code was tested on synthetic data.)

## 1. Run it

```bash
python -m pmcal.collect resolved          # ~10-20 min: resolved markets + price at 25/50/90% of lifetime
python -m pmcal.collect snapshot          # one live snapshot (run hourly -> time series)
python -m pmcal.analysis                  # builds docs/data/summary.json
python -m http.server -d docs 8000        # open http://localhost:8000
pytest -q                                 # unit tests of the statistics
```

Offline demo with synthetic data (shows a banner on the page):
`python -m pmcal.demo && python -m pmcal.analysis --data-dir data_demo --demo`

## 2. Deploy

1. Push to a public GitHub repo.
2. *Settings -> Pages -> Deploy from branch -> `main` / `/docs`*.
3. `.github/workflows/update.yml` runs hourly: access check, snapshot, rebuild `docs/data/summary.json`, commit.
   Weekly (and on manual dispatch) it also rebuilds the resolved-market dataset.
   Start it early: forecasting-style tasks need 1-2 weeks of logged data.

`config.json`: `top_n` (markets per platform logged each hour), `keywords` (selected events to track), `keep_days`.

## 3. Method

* **Forecast definition.** Final prices of resolved markets are 0/1, so the forecast for a market is its price at a
  fixed fraction of its lifetime (creation -> close; for Manifold min(close, resolution)): 25%, 50%, 90%.
  Polymarket prices come from CLOB `/prices-history` (YES token), Manifold from the bet log (`probAfter`).
* **Sample.** Binary YES/NO markets resolved to YES or NO (cancelled / 50-50 dropped), min volume (Polymarket $1000,
  Manifold 500 mana), most traded first (`--pm`, `--mf` caps).
* **Reliability diagram.** 10 equal-width bins; observed YES frequency with 95% Wilson interval.
* **Brier score** = mean (p - y)^2; reference values: 0.25 (always 50%), `base_rate*(1-base_rate)` (climatology).
  Murphy decomposition (binned): Brier ~ reliability - resolution + uncertainty.
* **ECE** = sample-weighted mean |observed - predicted| over bins.
* **Calibration slope** b from `y ~ a + b*logit(p)`: b < 1 overconfident, b > 1 underconfident, a != 0 systematic bias.
* **Platform comparison.** Bootstrap (2000 resamples) of Brier(Polymarket) - Brier(Manifold), unpaired.
* **Limitations.** Different question populations; play money (Manifold) vs real money (Polymarket);
  volume filter -> selection bias; price at a fixed lifetime fraction mixes questions of very different duration;
  within-bin variance makes the Murphy identity approximate.

## 4. Oral-defence cheat sheet

| Question | Short answer |
|---|---|
| What is calibration? | Among events forecast at probability p, a fraction ~p happen. |
| Why not use the final price? | It is 0/1 after resolution - no information. We sample earlier in the market's life. |
| Brier vs log loss? | Brier is bounded and robust; log loss punishes confident wrong answers extremely (clipped at 0.001). |
| What does slope 0.8 mean? | Probabilities are too extreme: shrink logit by 20% to be calibrated. |
| Why Wilson, not normal CI? | Works for small n and frequencies near 0/1. |
| Is the platform gap significant? | See bootstrap CI: if it contains 0, no evidence of a difference. |
| Biggest threat to validity? | Selection (only resolved, high-volume markets) and different question mix. |

## 5. Experiences and lessons learned

_To fill in (required by the assignment):_ which copilots/agents were used, the key prompts, what had to be fixed by hand,
what surprised you in the data.

## Layout

```
check_access.py      API access probe
pmcal/api.py         Polymarket + Manifold clients (retry/backoff, defensive parsing)
pmcal/collect.py     snapshot + resolved-market dataset builder
pmcal/analysis.py    statistics + docs/data/summary.json builder
pmcal/demo.py        synthetic data for offline testing
docs/index.html      dashboard (GitHub Pages root)
tests/               pytest unit tests
.github/workflows/   hourly data update
```

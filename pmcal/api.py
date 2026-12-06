"""Thin, defensive clients for the public Polymarket and Manifold APIs (no API keys needed)."""
from __future__ import annotations

import json
import time

import pandas as pd
import requests

UA = {"User-Agent": "pm-calibration-homework/1.0 (BME AI in Practice)"}
GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"
DATA = "https://data-api.polymarket.com"
MANI = "https://api.manifold.markets/v0"


def get(url, params=None, retries=4, timeout=30):
    """GET -> JSON with exponential backoff on 429/5xx and network errors."""
    for i in range(retries):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=timeout)
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(2 ** i)
                continue
            r.raise_for_status()
            return r.json()
        except requests.RequestException:
            if i == retries - 1:
                raise
            time.sleep(2 ** i)
    raise RuntimeError(f"gave up on {url}")


def jl(x):
    """Polymarket returns some list fields as JSON-encoded strings."""
    if isinstance(x, str):
        try:
            return json.loads(x)
        except ValueError:
            return []
    return x or []


def to_ts(x):
    if x in (None, ""):
        return None
    t = pd.to_datetime(x, utc=True, errors="coerce")
    return None if pd.isna(t) else int(t.timestamp())


def _fnum(x, default=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


# ----------------------------------------------------------------- Polymarket
def _pm_rows_from_events(events, tag=None):
    out = []
    for e in events:
        for m in e.get("markets", []) or []:
            if m.get("closed") or m.get("active") is False:
                continue
            outs = [str(o).lower() for o in jl(m.get("outcomes"))]
            prices = jl(m.get("outcomePrices"))
            if outs[:2] != ["yes", "no"] or len(prices) < 2:
                continue
            p = _fnum(prices[0], None)
            if p is None:
                continue
            out.append(dict(
                platform="polymarket",
                id=str(m.get("conditionId") or m.get("id")),
                question=m.get("question") or e.get("title"),
                prob=p,
                volume=_fnum(m.get("volumeNum") or m.get("volume")),
                url=f"https://polymarket.com/event/{e.get('slug')}",
                tag=tag,
            ))
    return out


def pm_active(limit=100):
    params = {"active": "true", "closed": "false", "limit": limit,
              "order": "volume24hr", "ascending": "false"}
    try:
        events = get(f"{GAMMA}/events", params)
    except requests.RequestException:  # ordering param may change -> fall back to plain listing
        events = get(f"{GAMMA}/events", {"active": "true", "closed": "false", "limit": limit})
    return _pm_rows_from_events(events)


def pm_search(q, limit=10):
    d = get(f"{GAMMA}/public-search", {"q": q, "limit_per_type": limit})
    return _pm_rows_from_events(d.get("events", []), tag=q)


def _pm_vol(m):
    return _fnum(m.get("volumeNum") or m.get("volume"))


def _pm_order_field():
    """Find a Gamma `order` value that really sorts closed markets by volume, descending."""
    for field in ("volumeNum", "volume_num", "volume"):
        try:
            b = get(f"{GAMMA}/markets", {"closed": "true", "order": field,
                                          "ascending": "false", "limit": 20})
        except requests.RequestException:
            continue
        v = [_pm_vol(m) for m in b]
        if len(v) >= 5 and v == sorted(v, reverse=True) and v[0] > 100_000:
            return field
    return None


def pm_resolved(max_n=1500, min_volume=1000, page=100, max_pages=80):
    """Resolved Yes/No markets, highest volume first (page size is capped at 100 by the API)."""
    field = _pm_order_field()
    print(f"polymarket order field: {field}")
    rows, offset = [], 0
    for _ in range(max_pages):
        params = {"closed": "true", "limit": page, "offset": offset}
        if field:
            params.update(order=field, ascending="false")
        batch = get(f"{GAMMA}/markets", params)
        if not batch:
            break
        for m in batch:
            outs = [str(o).lower() for o in jl(m.get("outcomes"))]
            pr, tok = jl(m.get("outcomePrices")), jl(m.get("clobTokenIds"))
            if outs[:2] != ["yes", "no"] or len(pr) < 2 or not tok:
                continue
            p0 = _fnum(pr[0], None)
            if p0 is None:
                continue
            if p0 >= 0.99:
                y = 1
            elif p0 <= 0.01:
                y = 0
            else:
                continue  # 50/50 or cancelled
            vol = _pm_vol(m)
            if vol < min_volume:
                continue
            start = to_ts(m.get("startDate") or m.get("createdAt"))
            end = to_ts(m.get("closedTime") or m.get("endDate"))
            if not start or not end or end <= start:
                continue
            rows.append(dict(platform="polymarket", id=str(m.get("conditionId") or m.get("id")),
                             question=m.get("question"), y=y, volume=vol, start=start,
                             end=end, token=str(tok[0])))
        offset += len(batch)
        if len(rows) >= max_n:
            break
        if field and _pm_vol(batch[-1]) < min_volume:
            break  # sorted by volume: nothing bigger follows
    return rows[:max_n]


def pm_history(token):
    """[(unix_ts, price_of_YES)] ascending; [] if the CLOB has no history."""
    for fidelity in (720, 1440):
        try:
            d = get(f"{CLOB}/prices-history", {"market": token, "interval": "max", "fidelity": fidelity})
        except requests.RequestException:
            continue
        h = [(int(x["t"]), float(x["p"])) for x in d.get("history", [])]
        if h:
            return sorted(h)
    return []


# ------------------------------------------------------------------- Manifold
def mf_active(limit=100, term=""):
    d = get(f"{MANI}/search-markets", {"term": term, "filter": "open", "sort": "24-hour-vol",
                                        "contractType": "BINARY", "limit": limit})
    out = []
    for m in d:
        if m.get("probability") is None:
            continue
        out.append(dict(platform="manifold", id=m["id"], question=m.get("question"),
                        prob=float(m["probability"]), volume=_fnum(m.get("volume")),
                        url=m.get("url"), tag=term or None))
    return out


def mf_resolved(max_n=1500, min_volume=500, pages=30):
    """Resolved binary YES/NO markets (listing is newest first; we keep the most traded)."""
    rows, before = [], None
    for _ in range(pages):
        params = {"limit": 1000}
        if before:
            params["before"] = before
        batch = get(f"{MANI}/markets", params)
        if not batch:
            break
        for m in batch:
            if m.get("outcomeType") != "BINARY" or not m.get("isResolved"):
                continue
            if m.get("resolution") not in ("YES", "NO"):
                continue
            vol = _fnum(m.get("volume"))
            if vol < min_volume:
                continue
            ends = [x / 1000 for x in (m.get("closeTime"), m.get("resolutionTime")) if x]
            start = m["createdTime"] / 1000
            if not ends or min(ends) <= start:
                continue
            rows.append(dict(platform="manifold", id=m["id"], question=m.get("question"),
                             y=int(m["resolution"] == "YES"), volume=vol, start=int(start),
                             end=int(min(ends)), token=None))
        before = batch[-1]["id"]
        if len(batch) < 1000:
            break
    rows.sort(key=lambda r: -r["volume"])
    return rows[:max_n]


def mf_history(market_id, pages=6):
    """[(unix_ts, prob_after_bet)] ascending, from the bet log."""
    out, before = [], None
    for _ in range(pages):
        params = {"contractId": market_id, "limit": 1000}
        if before:
            params["before"] = before
        b = get(f"{MANI}/bets", params)
        if not b:
            break
        out += [(x["createdTime"] / 1000, float(x["probAfter"])) for x in b if "probAfter" in x]
        if len(b) < 1000:
            break
        before = b[-1]["id"]
    return sorted(out)

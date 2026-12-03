"""API access check - run this FIRST (before the Nov 20 checkpoint):  python check_access.py

Probes every endpoint the project needs, plus the fields the code relies on, and writes
access_report.json. Exit code 1 if any REQUIRED probe fails.
Neither Polymarket (Gamma/CLOB/Data) nor Manifold needs an API key for the read-only calls used here.
"""
import json
import sys
import time

import requests

from pmcal import api

results = []


def probe(name, required, url, params=None, check=None):
    t0 = time.time()
    status, ok, note, data = None, False, "", None
    try:
        r = requests.get(url, params=params, headers=api.UA, timeout=25)
        status = r.status_code
        r.raise_for_status()
        data = r.json()
        ok, note = check(data) if check else (True, "")
    except Exception as e:  # noqa: BLE001
        note = f"{type(e).__name__}: {str(e)[:120]}"
    ms = int((time.time() - t0) * 1000)
    results.append(dict(name=name, required=required, ok=ok, http=status, ms=ms, note=note))
    print(f"{'PASS' if ok else 'FAIL':4} {'req' if required else 'opt'} {name:<42} HTTP {status}  {ms:>5} ms  {note}")
    return data


def need(*fields):
    def chk(d):
        row = d[0] if isinstance(d, list) and d else d
        missing = [f for f in fields if not isinstance(row, dict) or f not in row]
        return (not missing, f"missing fields: {missing}" if missing else "fields ok")
    return chk


# ---- Polymarket
sm = probe("manifold /v0/search-markets (open, BINARY)", True, f"{api.MANI}/search-markets",
           {"term": "", "filter": "open", "sort": "24-hour-vol", "contractType": "BINARY", "limit": 3},
           need("id", "probability", "volume"))
ev = probe("polymarket gamma  /events (active)", True, f"{api.GAMMA}/events",
           {"active": "true", "closed": "false", "limit": 3}, need("title", "markets"))
cl = probe("polymarket gamma  /markets (closed)", True, f"{api.GAMMA}/markets",
           {"closed": "true", "limit": 3, "order": "volume", "ascending": "false"},
           need("outcomes", "outcomePrices", "clobTokenIds", "startDate"))
probe("polymarket gamma  /public-search", False, f"{api.GAMMA}/public-search", {"q": "bitcoin"}, need("events"))
token = None
for m in cl if isinstance(cl, list) else []:
    t = api.jl(m.get("clobTokenIds"))
    if t:
        token = str(t[0])
        break
if token:
    probe("polymarket clob   /prices-history", True, f"{api.CLOB}/prices-history",
          {"market": token, "interval": "max", "fidelity": 720},
          lambda d: (bool(d.get("history")), f"{len(d.get('history', []))} points"))
    probe("polymarket clob   /midpoint", False, f"{api.CLOB}/midpoint", {"token_id": token}, need("mid"))
else:
    results.append(dict(name="polymarket clob /prices-history", required=True, ok=False, http=None, ms=0,
                        note="no token id to test with (gamma probe failed)"))
    print("FAIL req polymarket clob   /prices-history  (no token id)")
probe("polymarket data   /trades", False, f"{api.DATA}/trades", {"limit": 1})

# ---- Manifold
mk = probe("manifold /v0/markets", True, f"{api.MANI}/markets", {"limit": 3},
           need("id", "question", "probability", "outcomeType", "isResolved"))
probe("manifold /v0/search-markets (open, BINARY)", True, f"{api.MANI}/search-markets",
      {"term": "", "filter": "open", "sort": "24-hour-vol", "contractType": "BINARY", "limit": 3},
      need("id", "probability", "volume"))
probe("manifold /v0/search-markets (resolved)", False, f"{api.MANI}/search-markets",
      {"term": "", "filter": "resolved", "contractType": "BINARY", "limit": 3}, need("resolution"))
if isinstance(sm, list) and sm:
    probe("manifold /v0/bets (probAfter history)", True, f"{api.MANI}/bets",
          {"contractId": sm[0]["id"], "limit": 5},
          lambda d: (False, "empty bet list") if not d else need("createdTime", "probAfter")(d))

# ---- summary
bad = [r for r in results if r["required"] and not r["ok"]]
with open("access_report.json", "w") as f:
    json.dump(results, f, indent=2)
print(f"\n{len(results)} probes, {sum(r['ok'] for r in results)} passed, {len(bad)} required failed -> access_report.json")
sys.exit(1 if bad else 0)

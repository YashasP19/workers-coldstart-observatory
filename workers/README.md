# Workers measurement tools

Install and usage are in the [main README](../README.md).

| Path | Purpose |
|---|---|
| `observe.py` | Takes measurements: `deploy`, `startup`, `visit`, `destroy` |
| `report.py` | Summaries, comparisons and the dashboard's data |
| `stats.py` | Percentiles, bootstrap interval, verdict rules |
| `why.py` | Bundle size by package and a rough local startup profile |
| `delay.py` | One-off experiment: does pausing after upload remove the version URL delay? |
| `comparisons.json` | Which variants are compared |
| `results/` | Raw measurements |
| `pilot/` | The visitor experiment: plan, scripts, raw data and result |

| Test Worker | What it is |
|---|---|
| `js-baseline` | No setup: the floor |
| `rust-eager` / `rust-lazy` | Stand-in setup (counting primes) at startup, or on first request |
| `app-before` / `app-slim-import` / `app-lazy` | Small app using lodash and zod, then two fixes |

Lazy setup moves CPU time into a request, which counts against the free plan's 10 ms per-request limit.

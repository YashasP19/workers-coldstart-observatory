# Architecture

    test Workers ──▶ observe.py ──▶ results/*.json ──▶ report.py ──▶ docs/data.js ──▶ docs/index.html
                        │                                 │
                  Wrangler, curl                      stats.py

There is no server or database. Results are files, and the dashboard is a static page.

## Two separate measurements

**Startup** (`observe.py startup`): uploads a version and records `startup_time_ms` from Wrangler.

**Visit** (`observe.py visit`): calls each deployed Worker on a new connection, then again on the same one.
Requests on separate connections often reach a new isolate, so only a reused connection gives a warm sample.
Cold and warm are compared by wait time alone, because the warm request has no handshake.
`visit_ms` = first response byte minus end of DNS lookup, so it includes TCP and TLS. Phases are stored too.
The Worker reports `cold`; a first call counts only if `true`, a second only if `false`. First calls are
never retried.

Startup time is not a part you can subtract from a visit: they are measured by different means.

## Comparability

- Variants are interleaved, and their order rotates each round.
- A comparison takes both sides from the same run file.
- Failed samples are recorded in `errors` and do not stop a run.

## Verdicts

Median difference with a 95% bootstrap interval (2000 resamples, fixed seed). Fewer than 10 samples a side
gives no verdict. The whole interval must clear 10 ms for visits or 1 ms for startup. These thresholds are
judgement calls, and the interval does not cover differences between networks, places or days.

## Result files

Schema 2: `{schema, kind: "startup"|"visit", started, idle_s?, samples: {variant: [...]}, errors: [...]}`.
Older files from the first experiments are still read by `report.normalise`. Their waits on brand-new
version URLs are never used as visit times.

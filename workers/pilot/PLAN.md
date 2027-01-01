# First-visit experiment: plan

Written and committed before any of these Workers were deployed.

## Question

Is the median first-visit time of `app-lazy` different from that of `app-before`?
`visit_ms` (end of DNS lookup to first response byte), first visits that the Worker reports as `cold: true`.

## Design

Identically built copies of each app under separate names, prefixed `cspilot-0101-`.
Each round visits every copy once (first and second request), in an order shuffled with a fixed seed.
Wait 10 minutes after the last deploy, make one round that is marked discarded, then rest 240 s before each measured round.
All samples are kept: discarded round, warm visits and errors.

- `before`, `lazy`: the unchanged `index.js` of `app-before` and `app-lazy`.
- `heavy`: positive control with synthetic startup work (`heavy/index.js`). Not a typical app.
- A/A check: odd-numbered against even-numbered `before` copies.

The 240 s rest above applies to the pilot. For the main run see the change below.

## Pilot (5 copies of each, 3 measured rounds)

Tests the method only. `before` is not compared with `lazy`, and pilot data never enters the main result.
If any criterion fails: stop and report. No adjusting and retrying.

1. At least 80% of measured first visits are cold.
2. Median cold wait for first byte, `before` and `lazy` copies pooled, is at most 200 ms
   (rested deployed Workers gave about 126 ms, new version URLs about 705 ms).
3. No errors, in deploying or visiting.
4. Noise: interquartile range of cold `visit_ms`, each arm's own median subtracted, `before` and `lazy` pooled,
   is at most 70 ms (46 ms was assumed when sizing the main run).
5. Median startup time Wrangler reports for the `heavy` copies is between 150 and 500 ms.

## Main run (needs separate approval)

30 `before`, 30 `lazy`, 10 `heavy` copies (the pilot's 15 plus 55). 12 measured rounds, about 300 cold visits
per app. The number of rounds does not depend on results: no extending, repeating or dropping. An interrupted
run is reported as it stands.

Analysis (`pilot.py analyse`): difference of medians (`lazy` minus `before`, nearest rank), 95% bootstrap
interval, 2000 resamples, seed 1. Computed twice, resampling whole rounds and resampling single visits;
the wider interval is used. One of four outcomes is reported, whichever it is:

| Interval | Report |
|---|---|
| entirely below -10 ms | the first visit got faster |
| entirely above +10 ms | the first visit got slower |
| entirely within -10 to +10 ms | any difference is under 10 ms |
| anything else | inconclusive, with the range |

Checks, reported beside the result:

- A/A: if its whole interval is beyond 10 ms either way, the run is faulty and the result is inconclusive.
- `heavy` minus `lazy`: expected to be "slower". If it is not, the method has not been shown to see a startup
  difference (for example because startup overlaps the connection handshake), so a "no difference" result for
  the main question is not evidence that the fix cannot help.

One laptop, one location, one day. Fresh copies of a tiny app may not behave like a busy real one.

## Change before the main run (2027-01-01, no main-run data yet)

**Rest 120 s instead of 240 s, on a rolling schedule.** Each round still visits every copy once in a seeded
shuffled order. Visits now run concurrently, at most 15 at a time, and a batch starts only when every Worker in
it has rested at least 120 s since its last request. 12 measured rounds after one discarded round, as before.

Reasons:
- Time limit: the project owner limits this run to 55 minutes. With 240 s rests it would take about 85.
- Calibration (`data/calibrate-*.json`): 120 s gave 27 of 30 cold (90%), but the evidence is weak. The likely
  range is about 74 to 97%; 90 s gave 83%, 60 s 60% and 15 s 73%, so chance variation is large.

Not tested by the pilot, which ran at 240 s with one visit at a time. A lower cold share means fewer samples.

**Unchanged:** the primary measure (`visit_ms`), the analysis, the outcomes, the checks and the 12 rounds.

This is the only main run. It is not extended or repeated, whatever the result. A larger run later would be a
separate experiment, and both results would be reported. If the result is inconclusive or a check fails (the
A/A check, or `heavy` not coming out slower), no visitor claim is published.

## Rust and slim-import comparisons

Not tested: their startup differences (about 8 and 6 ms) are below the 10 ms margin.

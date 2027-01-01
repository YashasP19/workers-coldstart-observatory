# Main run result: inconclusive

Run once, 2027-01-01, one laptop in one location, as set out in PLAN.md (including the change to 120 s rests).
Raw data: `data/main-20270101T144914Z.json`. Reproduce with `./pilot.py analyse` on that file.

**No clear difference was established.** `app-lazy` minus `app-before`, median first-visit time: -8 ms, 95% interval
-19 to +9 ms (315 cold visits each). The interval includes no change, and also a gain larger than 10 ms.

| Check | Result | |
|---|---|---|
| A/A: two halves of `before` | -9 ms, -34 to +9 ms (157 and 158) | not faulty by the plan's rule |
| `heavy` minus `lazy` | +193 ms, +171 to +217 ms (103 and 315) | slower, as expected |

Cold share 87% (733 of 840 measured visits). No errors in deploying or visiting. Shortest rest 120.01 s.

Visit times varied more than assumed when sizing the run (interquartile range 61 to 79 ms against 46 to 54 ms).
Per the plan the run is not extended or repeated. A larger run would be a separate experiment, reported as well.

## Wording published

PLAN.md said an inconclusive result would publish no visitor claim. After seeing the result, the project owner chose to
publish the numbers and range, with "no clear difference was established" and "any gain is likely under about 20 ms".

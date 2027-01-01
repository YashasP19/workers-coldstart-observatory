# Did your cold start fix actually help?

Measurements from Cloudflare Workers' free plan, 2027-01-01, one laptop in one location.

## Findings
1. Two fixes together (a slim import and lazy schemas) lowered the startup time Cloudflare reports for our test app from 44 to
   25 ms, and moving Rust setup to the first request lowered it from 8 ms to under 1 ms. The slim import alone showed no clear
   change (44 to 38 ms, 95% interval −13 to +15 ms).
2. Our first "first request wait", taken on brand-new version URLs, was far longer than on rested deployed Workers, so we no longer treat it as a cold start wait. Deployed
   Workers left idle 4 minutes answered a first request on a new isolate in 126 ms (p50, n=21, wait for first
   byte only), against about 705 ms on new version URLs (n=300).
3. For the slim import plus lazy schemas app, a later experiment with 315 cold first visits per version found lazy minus before
   at −8 ms (95% range −19 to +9 ms): no clear difference was established, and any gain is likely under about 20 ms.
   See [the result](workers/pilot/RESULT.md). The other comparisons have no visitor result.

An earlier version of this page also said rested cold requests were close to second requests. That was wrong:
those second requests opened new connections and were usually cold too.

The tool now measures visits to rested deployed Workers and includes connection setup. The tables below are
from the first method: **their request waits are not visitor waits,** and their second requests were not confirmed warm. Only their
startup rows should be used.

## Cold against warm (current method)
40 rounds over six deployed Workers, 5 s apart. The warm request reuses the connection and every one was confirmed warm.

| wait for first byte, ms | p50 | p95 | n |
|---|---|---|---|
| new isolate (cold) | 134 | 184 | 45 |
| same isolate (warm) | 120 | 157 | 240 |

Cold minus warm: 15 ms at the median (95% bootstrap interval 6 to 26 ms). Pooled across variants, so this is not a comparison between them. Only 45 of 240 first requests were cold at this
spacing, too few per variant for a before/after visitor verdict (the later experiment in finding 3 was built for that). "New isolate" also does not mean long idle:
the code may still have been on the machine.

## Artificial setup work (100 runs each, p50 ms)
| | no setup | setup at startup | setup delayed |
|---|---|---|---|
| startup time | 0 | 8 | 0 |
| first request wait | 705 | 687 | 733 |
| second request wait | 235 | 244 | 245 |

## App using lodash and zod (20 runs each, p50 ms)
| | before | slim lodash import | plus lazy schemas |
|---|---|---|---|
| startup time | 44 | 38 | 25 |
| first request wait | 753 | 698 | 720 |
| second request wait | 294 | 281 | 263 |

Startup time fell by 19 ms (about 43%).

## Pause test (10 runs each, p50 ms)
| | called at once | called after 60 s |
|---|---|---|
| first request | 661 | 722 |
| second request | 202 | 226 |

## Limits
- One location, network and day. Network noise is larger than most differences above.
- The 20 and 10 run samples are early signals, not final numbers.
- All the test Workers are ours, not a real user's.
- The app builds 200 schemas but only ever uses one, so lazy building skips the other 199 altogether. An app that needs them all
  would pay for them later, in requests.
- The first-request numbers in the tables below come from new version URLs; do not read them as visitor waits.
- What exactly makes a new version URL slow is not known.

## Reproduce
See [README.md](README.md). `workers/report.py` reads every saved run.

## Local Lambda emulator (separate, not AWS)
Jitter entropy in AWS-LC added about 23 ms to Rust's startup. See [lambda/README.md](lambda/README.md).

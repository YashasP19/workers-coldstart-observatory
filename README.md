# ColdStart Observatory

**Did your cold start fix actually change anything?** A measuring tool for Cloudflare Workers that records
the platform's startup time and the time a first visit takes, and keeps the two apart.

![ColdStart Observatory. Headline: Did your cold start fix actually change anything? Three key findings: reported startup time 44 to 25 ms on our test app; no clear difference in visitor time; the first method was misleading, 705 against 126 ms. Below, the first comparison with bars: startup got faster, baseline 44 ms, optimised 25 ms.](docs/screenshot-desktop.png)

Excerpt from the [live dashboard](https://yashasp19.github.io/workers-coldstart-observatory/).

Status: early release, not yet user-tested. Measured from one laptop, in one location, on one day, on our own test apps.

## What we have found

| Finding | Evidence |
|---|---|
| Slimming one import and building schemas lazily cut our test app's reported startup time from 44 to 25 ms (p50) | 20 uploads each; 95% interval of the change −25 to −12 ms. The app uses only 1 of its 200 schemas, the best case for building them lazily |
| Moving Rust (WebAssembly) setup to the first request cut reported startup from 8 ms to under 1 ms | 100 uploads each. The work moves to the request; it does not disappear |
| Brand-new version URLs answered far more slowly (about 705 ms) than rested deployed Workers that also started fresh (126 ms), so we do not treat the former as a cold start wait | 300 and 21 samples from separate runs, wait for first byte only; cause unknown |

On deployed Workers, a new isolate answered in 134 ms (p50, n=45) against 120 ms when warm (n=240), waiting time only. This pools six small apps, and the warm request also reused the connection.

Details: [WRITEUP.md](WRITEUP.md).

## Do visitors notice?

We ran a visitor experiment on the slim import plus lazy schemas app only: 315 cold first visits per version. Lazy minus before
was −8 ms in median first-visit time, 95% range −19 to +9 ms, so **no clear difference was established**. Any gain is likely
under about 20 ms.

Measured with 30 identically built copies of each version over 12 rounds, each copy left alone for at least 120 s, from one
laptop in one location on one day. Checks: two halves of the unchanged app differed by −9 ms (range −34 to +9), which passes
the plan's rule; an app with heavy extra startup work came out 193 ms slower (range 171 to 217), as expected; 87% of visits
were cold, with no errors. [Plan](workers/pilot/PLAN.md) · [Result](workers/pilot/RESULT.md) · [Raw data](workers/pilot/data).
To recompute it (no account needed):

    ./workers/pilot/pilot.py analyse workers/pilot/data/main-20270101T144914Z.json

## Install

Needs Python 3.9+, Node.js 22.19+, `curl`, and a free [Cloudflare account](https://dash.cloudflare.com/sign-up).
Docker is needed only to build the two Rust test Workers. Tested on macOS (Apple silicon).

    cd workers
    ./build.sh
    npx wrangler login

## Use

    ./observe.py deploy               # creates public test Workers on your workers.dev subdomain
    ./observe.py startup -n 20        # platform-reported startup time
    ./observe.py visit --rounds 10    # first and second visits; rests 4 minutes per round, over 40 minutes in all
    ./report.py                       # terminal report
    ./report.py --site                # also rebuilds the dashboard data in docs/
    ./observe.py destroy              # removes the test Workers, asking before each one
    ./why.py app-before               # what fills the bundle (no account needed)

A visitor verdict needs 10 cold first visits per variant. Not every rested visit is cold, so 10 rounds may not be enough.

The repository includes our results in `workers/results`. Reports use the newest run that has enough samples, otherwise the
newest run, and name the file behind each number. Without Docker, the two Rust Workers are skipped.

Open `docs/index.html` in a browser to see the dashboard.

### Your own Worker

This has not yet been tried on anyone else's Worker. Add `--project path/to/worker` to `deploy`, `startup` and `visit`. **Use a test copy:** `deploy` replaces
the deployed Worker of that name. With `--project` it names the Worker and asks you to type `yes` first, and it refuses to run
without an interactive terminal. To tell cold from warm, your Worker must return JSON with `cold: true`
only on an isolate's first request (see [js-baseline](workers/js-baseline/index.js)). For comparisons on
the dashboard, add the pair to [comparisons.json](workers/comparisons.json).

## Tests

    python3 -m unittest discover -s workers/tests -v

## More

[How it works](ARCHITECTURE.md) · [Contributing](CONTRIBUTING.md) · [Write-up](WRITEUP.md) ·
[Earlier AWS Lambda prototype](lambda/README.md) · [MIT license](LICENSE)

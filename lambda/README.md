# AWS Lambda prototype (earlier work)

Kept for reference and separate from the [Cloudflare Workers tool](../README.md). Measured only in the local
Lambda emulator; never run on AWS.

Run the commands below from this `lambda/` folder.

## Build

    ./build.sh    # writes dist/blood/bootstrap (arm64, provided.al2023)

    ./build-rust.sh   # writes dist/rust-jitter-{on,off}/ and dist/rust-blood-awslc/

## Measure on AWS (not yet tried against a real account)

Needs the AWS CLI with credentials that can manage Lambda, IAM roles and log groups.

    ./observatory.py --region REGION deploy
    ./observatory.py --region REGION run -n 100   # saves results/*.json and prints percentiles
    ./observatory.py report results/FILE.json
    ./observatory.py --region REGION destroy      # deletes the functions, their logs and the role

## What the function reports

| Field | Meaning |
|---|---|
| `cold` | first invocation of this process |
| `first_awslc_ns` | first `RAND_bytes` call, which seeds AWS-LC |
| `second_awslc_ns` | the same call again |
| `app_init_ns` | start of `main` to the first request for an event |

## Findings (Blood 0.0.28)

- Blood's prebuilt AWS-LC 5.19.0 archives for Linux x86_64 and arm64 contain no CPU jitter entropy code
  (no `jent_*` or `tree_jitter*` symbols; the opt-out path is present). AWS-LC only omits that code
  when built with `DISABLE_CPU_JITTER_ENTROPY`.
- So a Rust build compared with Blood must also disable jitter (`AWS_LC_SYS_NO_JITTER_ENTROPY=1`).
  A jitter-on Blood build needs a separately built AWS-LC.
- Blood has no Lambda runtime package here; `main.blood` calls the Runtime API with `http.ClientFetch`.

Blood is early pre-alpha, and its cryptography and TLS wrappers are unaudited. Do not use this in production.

## Local results (100 fresh containers per build, emulator, not AWS)

    ./observatory.py local -n 100
    ./observatory.py report results/FILE.json --html results/report.html

| Build (milliseconds) | first AWS-LC call p50 / p99 | app init p50 / p99 |
|---|---|---|
| Blood, jitter off | 0.02 / 0.04 | 0.12 / 0.15 |
| Rust, Blood's AWS-LC 5.19.0, jitter off | 0.02 / 0.02 | 0.07 / 0.09 |
| Rust, `aws-lc-sys` 5.16.0, jitter off | 0.02 / 0.03 | 0.07 / 0.09 |
| Rust, `aws-lc-sys` 5.16.0, jitter on | 22.78 / 23.25 | 22.79 / 23.26 |

Rows 2 against 1 compare Rust and Blood on the same AWS-LC; their HTTP clients and startup code still differ.
Rows 4 against 3 show the cost of jitter entropy. These are not Lambda's cold start times.
Raw data is in `results/`; the second command above rebuilds the chart page.

## Clean up

    ../clean.sh   # removes this project's Docker images and returns the space to macOS

It keeps your source and `dist/`. The next `./build.sh` downloads the tools again.


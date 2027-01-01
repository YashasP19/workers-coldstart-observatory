#!/usr/bin/env python3
"""Deploy the builds to Lambda, force cold starts, and report percentiles.

    ./observatory.py --region REGION deploy
    ./observatory.py --region REGION run [-n 100]
    ./observatory.py local [-n 100]           # local emulator, no AWS account
    ./observatory.py report results/FILE.json [--html PAGE.html]
    ./observatory.py --region REGION destroy
"""
import argparse, base64, datetime, html, json, math, pathlib, re, subprocess, sys, tempfile, time
import urllib.request, zipfile

ROOT = pathlib.Path(__file__).resolve().parent
VARIANTS = ["blood", "rust-blood-awslc", "rust-jitter-off", "rust-jitter-on"]
EMULATOR = "public.ecr.aws/lambda/provided:al2023"
PREFIX = "coldstart-observatory-"
ROLE = PREFIX + "role"
POLICY = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
METRICS = ["init_ms", "duration_ms", "app_init_ms", "first_awslc_ms"]
REGION = None


class AwsError(Exception):
    pass


def aws(*args):
    p = subprocess.run(["aws", *args, "--region", REGION, "--output", "json"],
                       capture_output=True, text=True)
    if p.returncode:
        raise AwsError(p.stderr.strip())
    return json.loads(p.stdout) if p.stdout.strip() else {}


def missing(error):
    return "ResourceNotFoundException" in str(error) or "NoSuchEntity" in str(error)


def exists(*args):
    try:
        return aws(*args)
    except AwsError as e:
        if missing(e):
            return None
        raise


def wait(name):
    aws("lambda", "wait", "function-updated-v2", "--function-name", name)


def deploy(args):
    absent = [v for v in VARIANTS if not (ROOT / "dist" / v / "bootstrap").is_file()]
    if absent:
        sys.exit(f"Not built: {', '.join(absent)}. Run ./build.sh and ./build-rust.sh first.")
    role = exists("iam", "get-role", "--role-name", ROLE)
    if not role:
        trust = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow",
                 "Principal": {"Service": "lambda.amazonaws.com"}, "Action": "sts:AssumeRole"}]}
        role = aws("iam", "create-role", "--role-name", ROLE,
                   "--assume-role-policy-document", json.dumps(trust))
    aws("iam", "attach-role-policy", "--role-name", ROLE, "--policy-arn", POLICY)
    with tempfile.TemporaryDirectory() as tmp:
        for v in VARIANTS:
            name, package = PREFIX + v, pathlib.Path(tmp) / f"{v}.zip"
            with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as z:
                info = zipfile.ZipInfo("bootstrap")
                info.external_attr = 0o100755 << 16
                z.writestr(info, (ROOT / "dist" / v / "bootstrap").read_bytes(), zipfile.ZIP_DEFLATED)
            code = f"fileb://{package}"
            if exists("lambda", "get-function", "--function-name", name):
                aws("lambda", "update-function-code", "--function-name", name, "--zip-file", code)
                wait(name)
                aws("lambda", "update-function-configuration", "--function-name", name,
                    "--memory-size", str(args.memory))
            else:
                for attempt in range(10):
                    try:
                        aws("lambda", "create-function", "--function-name", name,
                            "--runtime", "provided.al2023", "--architectures", "arm64",
                            "--handler", "bootstrap", "--role", role["Role"]["Arn"],
                            "--memory-size", str(args.memory), "--timeout", "10",
                            "--zip-file", code)
                        break
                    except AwsError as e:
                        # A new role takes a few seconds to become usable.
                        if "cannot be assumed" not in str(e) or attempt == 9:
                            raise
                        time.sleep(3)
                aws("lambda", "wait", "function-active-v2", "--function-name", name)
            wait(name)
            print("deployed", name)


def invoke(name):
    with tempfile.NamedTemporaryFile() as out:
        meta = aws("lambda", "invoke", "--function-name", name, "--log-type", "Tail", out.name)
        body = pathlib.Path(out.name).read_text()
    if "FunctionError" in meta:
        raise AwsError(f"{name} failed: {body}")
    log = base64.b64decode(meta["LogResult"]).decode(errors="replace")
    report = json.loads(body)
    init = re.search(r"Init Duration: ([\d.]+) ms", log)
    duration = re.search(r"\bDuration: ([\d.]+) ms", log)
    if not (report["cold"] and init and duration):
        return None
    return {"init_ms": float(init[1]), "duration_ms": float(duration[1]),
            "app_init_ms": report["app_init_ns"] / 1e6,
            "first_awslc_ms": report["first_awslc_ns"] / 1e6}


def run(args):
    (ROOT / "results").mkdir(exist_ok=True)
    now = datetime.datetime.now(datetime.timezone.utc)
    path = ROOT / "results" / f"{now:%Y%m%dT%H%M%SZ}.json"
    memory = {v: aws("lambda", "get-function-configuration",
                     "--function-name", PREFIX + v)["MemorySize"] for v in VARIANTS}
    data = {"region": REGION, "memory_mb": memory, "samples": {v: [] for v in VARIANTS}, "skipped": 0}
    for i in range(args.n):
        # Interleave the variants so that drift over time affects all of them.
        for v in VARIANTS:
            name = PREFIX + v
            # Changing the environment makes Lambda start a new instance.
            aws("lambda", "update-function-configuration", "--function-name", name,
                "--environment", f"Variables={{COLDSTART_NONCE={time.time_ns()}}}")
            wait(name)
            sample = invoke(name)
            if sample:
                data["samples"][v].append(sample)
            else:
                data["skipped"] += 1
        path.write_text(json.dumps(data, indent=1))
        print(f"round {i + 1}/{args.n}", flush=True)
    print(f"saved {path}")
    show(data)


def docker(*args):
    p = subprocess.run(["docker", *args], capture_output=True, text=True)
    if p.returncode:
        sys.exit(p.stderr.strip())
    return p.stdout.strip()


def local_invoke(variant):
    """One fresh container is one cold start."""
    binary = ROOT / "dist" / variant / "bootstrap"
    box = docker("run", "-d", "-p", "127.0.0.1::8080", "-v",
                 f"{binary}:/var/runtime/bootstrap:ro", EMULATOR, "handler")
    try:
        port = docker("port", box, "8080").splitlines()[0].rsplit(":", 1)[1]
        url = f"http://127.0.0.1:{port}/2015-03-31/functions/function/invocations"
        for attempt in range(50):
            try:
                with urllib.request.urlopen(url, data=b"{}", timeout=20) as response:
                    report = json.load(response)
                break
            except OSError:
                if attempt == 49:
                    raise
                time.sleep(0.1)
    finally:
        docker("rm", "-f", box)
    if not report["cold"]:
        return None
    return {"app_init_ms": report["app_init_ns"] / 1e6,
            "first_awslc_ms": report["first_awslc_ns"] / 1e6}


def local(args):
    absent = [v for v in VARIANTS if not (ROOT / "dist" / v / "bootstrap").is_file()]
    if absent:
        sys.exit(f"Not built: {', '.join(absent)}. Run ./build.sh and ./build-rust.sh first.")
    (ROOT / "results").mkdir(exist_ok=True)
    now = datetime.datetime.now(datetime.timezone.utc)
    path = ROOT / "results" / f"local-{now:%Y%m%dT%H%M%SZ}.json"
    data = {"region": "local emulator", "memory_mb": "not limited",
            "samples": {v: [] for v in VARIANTS}, "skipped": 0}
    for i in range(args.n):
        for v in VARIANTS:
            sample = local_invoke(v)
            if sample:
                data["samples"][v].append(sample)
            else:
                data["skipped"] += 1
        path.write_text(json.dumps(data, indent=1))
        if (i + 1) % 10 == 0 or i + 1 == args.n:
            print(f"round {i + 1}/{args.n}", flush=True)
    print(f"saved {path}")
    show(data)


def write_html(data, out):
    """One bar chart per metric: p50 as the bar, p95 as text."""
    parts = ["<!doctype html><meta charset=utf-8><title>ColdStart Observatory</title>",
             "<style>body{font:15px system-ui;max-width:760px;margin:2em auto;padding:0 1em}"
             "div.row{display:flex;gap:8px;margin:4px 0}span.name{width:150px}"
             "span.track{flex:1}span.bar{display:block;height:1.1em;background:#3b6fb6}"
             "span.value{width:220px}</style>",
             f"<h1>ColdStart Observatory</h1><p>Source: {html.escape(data['region'])}. "
             "Bars show p50; each chart has its own scale.</p>"]
    for m in METRICS:
        rows = [(v, [s[m] for s in samples]) for v, samples in data["samples"].items()
                if samples and m in samples[0]]
        if not rows:
            continue
        top = max(percentile(values, 50) for _, values in rows) or 1
        parts.append(f"<h2>{m}</h2>")
        for v, values in rows:
            mid, high = percentile(values, 50), percentile(values, 95)
            parts.append(f"<div class=row><span class=name>{html.escape(v)}</span>"
                         f"<span class=track><span class=bar style='width:{100 * mid / top:.2f}%'></span></span>"
                         f"<span class=value>p50 {mid:.3f}, p95 {high:.3f}, n={len(values)}</span></div>")
    pathlib.Path(out).write_text("\n".join(parts))
    print("wrote", out)


def percentile(values, p):
    """Nearest-rank percentile."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p / 100 * len(ordered)) - 1)]


def show(data):
    print(f"region {data['region']}, memory MB {data['memory_mb']}, skipped {data['skipped']}")
    print(f"{'variant':<18}{'metric':<16}{'n':>5}{'p50':>10}{'p95':>10}{'p99':>10}")
    p50 = {}
    for v, samples in data["samples"].items():
        for m in METRICS:
            if not samples or m not in samples[0]:
                continue
            values = [s[m] for s in samples]
            p50[v, m] = percentile(values, 50)
            cells = "".join(f"{percentile(values, p):>10.2f}" for p in (50, 95, 99))
            print(f"{v:<18}{m:<16}{len(values):>5}{cells}")
    metric = "init_ms" if ("rust-jitter-on", "init_ms") in p50 else "app_init_ms"
    on, off = ("rust-jitter-on", metric), ("rust-jitter-off", metric)
    if on in p50 and off in p50:
        print(f"\nDiagnosis: with jitter on, Rust's p50 {metric} differs by {p50[on] - p50[off]:+.2f} ms "
              "from jitter off. Turning jitter off removes an entropy source, so it is a security tradeoff.")
    if any(len(s) < 100 for s in data["samples"].values()):
        print("Warning: fewer than 100 samples for a variant, so p99 is only its slowest run or near it.")


def destroy(args):
    for v in VARIANTS:
        name = PREFIX + v
        for call in (("lambda", "delete-function", "--function-name", name),
                     ("logs", "delete-log-group", "--log-group-name", f"/aws/lambda/{name}")):
            if exists(*call) is not None:
                print("deleted", call[-1])
    for call in (("iam", "detach-role-policy", "--role-name", ROLE, "--policy-arn", POLICY),
                 ("iam", "delete-role", "--role-name", ROLE)):
        exists(*call)
    print("removed role", ROLE)


def main():
    global REGION
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--region")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("deploy").add_argument("--memory", type=int, default=512)
    sub.add_parser("run").add_argument("-n", type=int, default=100)
    sub.add_parser("local").add_argument("-n", type=int, default=100)
    report = sub.add_parser("report")
    report.add_argument("file")
    report.add_argument("--html")
    sub.add_parser("destroy")
    args = parser.parse_args()
    if args.command == "report":
        data = json.loads(pathlib.Path(args.file).read_text())
        show(data)
        if args.html:
            write_html(data, args.html)
        return
    if args.command == "local":
        return local(args)
    if not args.region:
        parser.error("--region is required")
    REGION = args.region
    try:
        {"deploy": deploy, "run": run, "destroy": destroy}[args.command](args)
    except AwsError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()

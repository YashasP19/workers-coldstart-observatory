#!/usr/bin/env python3
"""Measure Cloudflare Worker startup time and first-visit latency, variant by variant.

    ./observe.py deploy                        # once; remembers each Worker's address
    ./observe.py startup [-n 20]               # platform-reported startup time (uploads, sends no requests)
    ./observe.py visit [--rounds 10] [--idle 240]
                                               # first and second visit to deployed, rested Workers
    ./observe.py destroy

Add --project DIR (repeatable) to measure your own Worker. Without it, the built-in variants are used.
For a Worker deployed elsewhere, pass --url DIRNAME=https://... to `visit`.
Report on saved results with ./report.py.
"""
import argparse, datetime, json, os, pathlib, re, shlex, subprocess, sys, time

ROOT = pathlib.Path(__file__).resolve().parent
URLS = ROOT / ".urls.json"
DEFAULTS = ["js-baseline", "rust-eager", "rust-lazy", "app-before", "app-slim-import", "app-lazy"]


class MeasureError(Exception):
    pass


def built(project):
    """False if the Worker imports setup.wasm and build.sh has not produced it."""
    entry = pathlib.Path(project, "index.js")
    return not (entry.is_file() and "./setup.wasm" in entry.read_text() and not entry.with_name("setup.wasm").is_file())


def wrangler(project, *args, show=False):
    """Run Wrangler in a project. show=True leaves the terminal attached so that it can ask questions."""
    if args[:1] != ("delete",) and not built(project):  # deleting needs no build
        raise MeasureError(f"{pathlib.Path(project).name} is not built: start Docker and run ./build.sh")
    command = shlex.split(os.environ.get("WRANGLER", "npx --no-install wrangler"))
    try:
        p = subprocess.run([*command, *args], cwd=project, text=True, capture_output=not show,
                           stdin=None if show else subprocess.DEVNULL,
                           env={**os.environ, "WRANGLER_SEND_METRICS": "false"})
    except FileNotFoundError:
        raise MeasureError(f"{command[0]} not found. Install Node.js, then run ./build.sh")
    if p.returncode:
        raise MeasureError(f"wrangler {' '.join(args)} failed in {project}:\n{p.stderr or p.stdout or ''}")
    return "" if show else p.stdout + p.stderr


def parse_upload(output):
    """Startup time and version URL from `wrangler versions upload`; either may be None."""
    startup = re.search(r"(?:startup_time_ms|Worker Startup Time)\D{0,5}(\d+(?:\.\d+)?)", output)
    url = re.search(r"Version Preview URL:\s*(\S+)", output)
    return (float(startup[1]) if startup else None), (url[1] if url else None)


def parse_deploy_url(output):
    match = re.search(r"https://[\w.-]+\.workers\.dev", output)
    return match[0] if match else None


def parse_timing(timing):
    """curl's cumulative seconds -> phase durations in ms.

    visit_ms runs from the end of the DNS lookup to the first response byte, so it includes TCP,
    TLS and the wait. DNS is left out because it depends on the local resolver and its cache.
    """
    dns, tcp, tls, first = (float(x) * 1000 for x in timing[:4])
    ready = tls or tcp  # plain HTTP has no TLS step
    return {"dns_ms": dns, "tcp_ms": tcp - dns, "tls_ms": tls - tcp if tls else 0.0,
            "wait_ms": first - ready, "visit_ms": first - dns}


def call(url, tries=1):
    """One request on a new connection. Returns (timings, JSON body or {})."""
    marker = "\n@@"
    form = marker + "%{time_namelookup} %{time_connect} %{time_appconnect} %{time_starttransfer} %{http_code}"
    problem = ""
    for attempt in range(tries):
        p = subprocess.run(["curl", "-sS", "-m", "20", "-w", form, url], capture_output=True, text=True)
        body, _, tail = p.stdout.rpartition(marker)
        timing = tail.split()
        if p.returncode == 0 and len(timing) == 5 and timing[4].startswith("2"):
            break
        problem = p.stderr.strip() or f"HTTP {timing[-1] if timing else '?'}"
        if attempt + 1 < tries:
            time.sleep(1)
    else:
        raise MeasureError(f"{url}: {problem}")
    try:
        reply = json.loads(body)
    except ValueError:
        reply = None
    return {**parse_timing(timing), "attempts": attempt + 1}, reply if isinstance(reply, dict) else {}


def call_pair(url):
    """Two requests in one curl process, so the second reuses the first one's connection.

    Returns (first timings, first body, second timings, second body). The second has no handshake,
    so only its wait_ms (request sent to first byte) is comparable with the first's.
    """
    marker, end = "\n@@", "\n##\n"
    form = (marker + "%{time_namelookup} %{time_connect} %{time_appconnect} %{time_starttransfer} "
            "%{http_code} %{time_pretransfer} %{num_connects}" + end)
    p = subprocess.run(["curl", "-sS", "-m", "20", "-w", form, url, url], capture_output=True, text=True)
    parts = []
    for chunk in p.stdout.split(end)[:2]:
        body, _, tail = chunk.rpartition(marker)
        parts.append((body, tail.split()))
    if p.returncode or len(parts) != 2 or any(len(t) != 7 or not t[4].startswith("2") for _, t in parts):
        raise MeasureError(f"{url}: {p.stderr.strip() or 'HTTP ' + ' '.join(t[4] for _, t in parts if len(t) > 4)}")
    replies = []
    for body, _ in parts:
        try:
            reply = json.loads(body)
        except ValueError:
            reply = None
        replies.append(reply if isinstance(reply, dict) else {})
    first, second = (t for _, t in parts)
    return (parse_timing(first), replies[0],
            {"wait_ms": (float(second[3]) - float(second[5])) * 1000, "reused": second[6] == "0"}, replies[1])


def visit_sample(url):
    """A first and a second visit. Each counts only if the Worker confirms its state."""
    first, first_reply, second, second_reply = call_pair(url)  # no retry: that would not be a first visit
    return {
        # True: new isolate. False: already running. None: the Worker does not say.
        "first_cold": first_reply.get("cold"),
        "second_cold": second_reply.get("cold"),
        "first": {k: round(v, 2) for k, v in first.items()},
        "second": {"wait_ms": round(second["wait_ms"], 2), "reused": second["reused"]},
    }


def startup_sample(project):
    startup, _ = parse_upload(wrangler(project, "versions", "upload"))
    if startup is None:
        raise MeasureError("Wrangler did not print a startup time; check its version")
    return {"startup_ms": startup}


def new_run(kind, names, **extra):
    now = datetime.datetime.now(datetime.timezone.utc)
    (ROOT / "results").mkdir(exist_ok=True)
    path = ROOT / "results" / f"{kind}-{now:%Y%m%dT%H%M%SZ}.json"
    return path, {"schema": 2, "kind": kind, "started": now.isoformat(timespec="seconds"), **extra,
                  "samples": {n: [] for n in names}, "errors": []}


def collect(path, data, targets, rounds, take, pause=0):
    """Measure every target once per round, rotating the order so no variant always goes first."""
    names = list(targets)
    for i in range(rounds):
        time.sleep(pause)
        shift = i % len(names)
        for name in names[shift:] + names[:shift]:
            try:
                data["samples"][name].append(take(targets[name]))
            except MeasureError as error:
                data["errors"].append({"round": i + 1, "variant": name, "error": str(error)[:500]})
                print(f"  {name}: {error}", file=sys.stderr)
        path.write_text(json.dumps(data, indent=1))
        print(f"round {i + 1}/{rounds}", flush=True)
        if i == 0 and not any(data["samples"].values()):
            raise MeasureError("every measurement in the first round failed; stopping")
    print(f"saved {path} ({len(data['errors'])} errors)")


def saved_urls():
    return json.loads(URLS.read_text()) if URLS.is_file() else {}


def worker_name(project):
    """The top-level name in the config file Wrangler would read, not that of a binding or environment."""
    for file in ("wrangler.json", "wrangler.jsonc", "wrangler.toml"):  # Wrangler's order of preference
        path = pathlib.Path(project, file)
        if not path.is_file():
            continue
        text = path.read_text()
        if file.endswith(".toml"):
            top = re.split(r"^\s*\[", text, maxsplit=1, flags=re.M)[0]
            match = re.search(r"""^\s*name\s*=\s*["']([^"']+)["']""", top, re.M)
            name = match and match[1]
        else:  # JSON that may hold comments and trailing commas
            string = r'("(?:\\.|[^"\\])*")'
            text = re.sub(string + r"|//[^\n]*|/\*.*?\*/", lambda m: m[1] or "", text, flags=re.S)
            text = re.sub(string + r"|,(?=\s*[}\]])", lambda m: m[1] or "", text)
            try:
                name = json.loads(text).get("name")
            except (ValueError, AttributeError):
                name = None
        if name:
            return name
        break
    raise MeasureError(f"no Worker name found in {project}")


def confirmed(question):
    return input(f"{question} Type yes: ").strip() == "yes"


def interactive():
    return sys.stdin.isatty() and sys.stdout.isatty()


def destroy(by_name):
    """Delete deployed Workers, one confirmation each.

    Wrangler answers its own question with "yes" when it has no terminal, so ask here first.
    """
    if not interactive():
        raise MeasureError("destroy asks before each deletion; run it yourself in an interactive terminal")
    urls, failed = saved_urls(), []
    for name, project in by_name.items():
        worker = worker_name(project)
        if not confirmed(f"Delete the Worker {worker} from your Cloudflare account?"):
            print("kept", worker)
            continue
        try:
            wrangler(project, "delete", show=True)
        except MeasureError as error:  # one that was never deployed must not block the rest
            print(error, file=sys.stderr)
            failed.append(worker)
            continue
        urls.pop(name, None)
        URLS.write_text(json.dumps(urls, indent=1))
    if failed:
        raise MeasureError(f"could not delete: {', '.join(failed)}")


def run(args):
    projects = [pathlib.Path(p).resolve() for p in args.project or [ROOT / d for d in DEFAULTS]]
    missing = [str(p) for p in projects if not p.is_dir()]
    if missing:
        raise MeasureError(f"no such project folder: {', '.join(missing)}")
    by_name = {p.name: p for p in projects}
    if len(by_name) != len(projects):
        raise MeasureError("project folder names must be different")
    if not args.project and args.command in ("deploy", "startup"):
        # The built-in Rust variants need Docker; the others must work without it.
        for name in [n for n, p in by_name.items() if not built(p)]:
            print(f"skipping {name}: not built (start Docker and run ./build.sh)", file=sys.stderr)
            del by_name[name]
    if args.command == "deploy":
        # Your own projects may already be live, so each needs a yes. The built-in test Workers do not.
        if args.project and not interactive():
            raise MeasureError("deploy --project asks before replacing a Worker; run it yourself in an interactive terminal")
        workers = {name: worker_name(project) for name, project in by_name.items()} if args.project else {}
        urls = saved_urls()
        for name, project in by_name.items():
            worker = workers.get(name)
            if worker and not confirmed(f"Deploy the Worker {worker} to your Cloudflare account? "
                                        "An existing Worker with that name will be replaced."):
                print("not deployed", worker)
                continue
            # --name makes Wrangler deploy exactly the Worker that was confirmed.
            url = parse_deploy_url(wrangler(project, "deploy", *(["--name", worker] if worker else [])))
            if url:
                urls[name] = url
                URLS.write_text(json.dumps(urls, indent=1))  # kept even if a later deploy fails
            print("deployed", name, url or "(no workers.dev address found)")
    elif args.command == "destroy":
        destroy(by_name)
    elif args.command == "startup":
        path, data = new_run("startup", by_name)
        collect(path, data, by_name, args.n, startup_sample)
    else:
        if any("=" not in u for u in args.url or []):
            raise MeasureError("--url takes NAME=URL")
        urls = {**saved_urls(), **dict(u.split("=", 1) for u in args.url or [])}
        names = list(by_name) if args.project or not args.url else [u.split("=", 1)[0] for u in args.url]
        if not args.project and not args.url and any(n in urls for n in names):
            for name in [n for n in names if n not in urls]:
                print(f"skipping {name}: not deployed", file=sys.stderr)
            names = [n for n in names if n in urls]
        unknown = [n for n in names if n not in urls]
        if unknown:
            raise MeasureError(f"no address for {', '.join(unknown)}. Run ./observe.py deploy, or pass --url")
        path, data = new_run("visit", names, idle_s=args.idle)
        collect(path, data, {n: urls[n] for n in names}, args.rounds, visit_sample, pause=args.idle)
        silent = [n for n, s in data["samples"].items() if s and all(x["first_cold"] is None for x in s)]
        if silent:
            print(f"note: {', '.join(silent)} never reported `cold`, so cold and warm cannot be told apart")


def positive(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def seconds(text):
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError("cannot be negative")
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["deploy", "startup", "visit", "destroy"])
    parser.add_argument("-n", type=positive, default=20, help="uploads per variant (startup)")
    parser.add_argument("--rounds", type=positive, default=10, help="visits per variant (visit)")
    parser.add_argument("--idle", type=seconds, default=240, help="seconds to rest before each round (visit)")
    parser.add_argument("--project", action="append")
    parser.add_argument("--url", action="append", metavar="NAME=URL")
    try:
        run(parser.parse_args(argv))
    except MeasureError as error:
        sys.exit(f"error: {error}")
    except KeyboardInterrupt:
        sys.exit("stopped; completed rounds are saved")


if __name__ == "__main__":
    main()

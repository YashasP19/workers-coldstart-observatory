#!/usr/bin/env python3
"""First-visit experiment with parallel copies. See PLAN.md.

    ./pilot.py deploy pilot|main     # creates Workers; refuses to touch one that already exists
    ./pilot.py measure pilot|main
    ./pilot.py check FILE            # pilot pass criteria
    ./pilot.py analyse FILE          # main-run result
    ./pilot.py delete                # only Workers this experiment created; asks first
"""
import concurrent.futures, datetime, json, pathlib, random, shutil, statistics, sys, time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import observe, stats

PREFIX = "cspilot-0101-"
ARMS = {"before": HERE.parent / "app-before", "lazy": HERE.parent / "app-lazy", "heavy": HERE / "heavy"}
COPIES = {"pilot": {"before": 5, "lazy": 5, "heavy": 5}, "main": {"before": 30, "lazy": 30, "heavy": 10}}
ROUNDS = {"pilot": 3, "main": 12}
BUILD, DATA = HERE / "build", HERE / "data"
MANIFEST = BUILD / "manifest.json"  # holds workers.dev addresses, so it is not committed
SETTLE_S, MARGIN = 600, 10
REST_S = {"pilot": 240, "main": 120}  # least time a Worker is left alone; see PLAN.md
BATCH = {"pilot": 1, "main": 15}  # visits running at once


def names(stage):
    return {f"{PREFIX}{arm}-{i}": (arm, i) for arm, n in COPIES[stage].items() for i in range(1, n + 1)}


def manifest():
    return json.loads(MANIFEST.read_text()) if MANIFEST.is_file() else {}


def project(name, arm):
    folder = BUILD / name
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ARMS[arm] / "index.js", folder / "index.js")
    (folder / "wrangler.jsonc").write_text(json.dumps(
        {"name": name, "main": "index.js", "compatibility_date": "2026-12-01", "workers_dev": True,
         "preview_urls": False, "observability": {"enabled": True}}, indent=1))
    return folder


def exists(name, folder):
    """True or False only when Cloudflare says so; any other failure stops everything."""
    try:
        observe.wrangler(folder, "deployments", "list", "--name", name)
    except observe.MeasureError as error:
        if "code: 10007" in str(error):
            return False
        raise
    return True


def save_deploy_log(entry):
    DATA.mkdir(exist_ok=True)
    with open(DATA / "deploys.jsonl", "a") as log:
        log.write(json.dumps(entry) + "\n")


def deploy(stage):
    done = manifest()
    todo = {n: v for n, v in names(stage).items() if n not in done}
    folders = {n: project(n, arm) for n, (arm, _) in todo.items()}
    taken = [n for n in todo if exists(n, folders[n])]
    if taken:
        raise observe.MeasureError(f"already on the account, not touching: {', '.join(taken)}")
    for name, (arm, _) in todo.items():
        now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
        try:
            output = observe.wrangler(folders[name], "deploy", "--name", name)
        except observe.MeasureError as error:
            save_deploy_log({"name": name, "at": now, "error": str(error)[:1000]})
            raise
        url, startup = observe.parse_deploy_url(output), observe.parse_upload(output)[0]
        done[name] = {"arm": arm, "url": url, "startup_ms": startup, "at": time.time()}
        MANIFEST.write_text(json.dumps(done, indent=1))
        save_deploy_log({"name": name, "at": now, "startup_ms": startup})
        if not url:
            raise observe.MeasureError(f"{name}: deployed, but Wrangler printed no address")
        print(f"deployed {name}  startup {startup} ms", flush=True)


def measure(stage):
    done, wanted = manifest(), names(stage)
    missing = [n for n in wanted if n not in done]
    if missing:
        raise observe.MeasureError(f"not deployed: {', '.join(missing)}")
    DATA.mkdir(exist_ok=True)
    if stage == "main" and list(DATA.glob("main-*.json")):
        raise observe.MeasureError("the one main run already has data; PLAN.md does not allow another")
    now = datetime.datetime.now(datetime.timezone.utc)
    path = DATA / f"{stage}-{now:%Y%m%dT%H%M%SZ}.json"
    rest, batch = REST_S[stage], BATCH[stage]
    data = {"kind": stage, "started": now.isoformat(timespec="seconds"), "idle_s": rest, "batch": batch,
            "settle_s": SETTLE_S, "startup_ms": {n: done[n]["startup_ms"] for n in wanted}, "samples": [], "errors": []}
    time.sleep(max(0, max(done[n]["at"] for n in wanted) + SETTLE_S - time.time()))
    last_end = {}

    def visit(job):
        round_, position, name = job
        arm, copy = wanted[name]
        where = {"round": round_, "position": position, "arm": arm, "copy": copy,
                 "rested_s": round(time.time() - last_end[name], 2) if name in last_end else None}
        try:
            return "samples", {**where, **observe.visit_sample(done[name]["url"])}
        except Exception as error:  # every failure is kept, and none may end the only run
            return "errors", {**where, "error": str(error)[:500]}
        finally:
            last_end[name] = time.time()

    with concurrent.futures.ThreadPoolExecutor(batch) as pool:
        for round_ in range(ROUNDS[stage] + 1):  # round 0 is discarded, but kept
            order = list(wanted)
            random.Random(round_).shuffle(order)
            for start in range(0, len(order), batch):
                group = order[start:start + batch]
                due = max((last_end[n] + rest for n in group if n in last_end), default=0)
                time.sleep(max(0, due - time.time()))
                for kind, record in pool.map(visit, [(round_, start + i, n) for i, n in enumerate(group)]):
                    data[kind].append(record)
                path.write_text(json.dumps(data, indent=1))
            print(f"round {round_}/{ROUNDS[stage]} done, {len(data['errors'])} errors so far", flush=True)
    print("saved", path)


def cold(data, arm=None):
    return [s for s in data["samples"] if s["round"] and s["first_cold"] is True and (arm is None or s["arm"] == arm)]


def median(values):
    return stats.percentile(values, 50)


def criteria(data, deploy_errors=0):
    """The pilot's pass criteria. Deliberately never compares `before` with `lazy`."""
    measured = [s for s in data["samples"] if s["round"]]
    failed = [e for e in data["errors"] if e["round"]]
    apps = [s for s in cold(data) if s["arm"] in ("before", "lazy")]
    centred = []
    for arm in ("before", "lazy"):
        values = [s["first"]["visit_ms"] for s in cold(data, arm)]
        centred += [v - statistics.median(values) for v in values]
    share = len(cold(data)) / (len(measured) + len(failed))
    wait = median([s["first"]["wait_ms"] for s in apps])
    spread = stats.percentile(centred, 75) - stats.percentile(centred, 25)
    heavy = statistics.median(v for n, v in data["startup_ms"].items() if "-heavy-" in n)
    errors = len(data["errors"]) + deploy_errors
    return [("1 cold share >= 80%", f"{share:.0%} ({len(cold(data))} of {len(measured) + len(failed)})", share >= .8),
            ("2 median cold wait <= 200 ms", f"{wait:.0f} ms", wait <= 200),
            ("3 no errors", str(errors), errors == 0),
            ("4 noise IQR <= 70 ms", f"{spread:.0f} ms", spread <= 70),
            ("5 heavy startup 150-500 ms", f"{heavy:.0f} ms", 150 <= heavy <= 500)]


def interval(a, b, by_round, draws=2000):
    """95% bootstrap interval of median(b) - median(a). a and b are lists of (round, value)."""
    rng = random.Random(1)
    rounds = sorted({r for r, _ in a + b})
    grouped = [{r: [v for x, v in side if x == r] for r in rounds} for side in (a, b)]
    diffs = []
    for _ in range(draws):
        if by_round:
            picked = rng.choices(rounds, k=len(rounds))
            x, y = ([v for r in picked for v in g[r]] for g in grouped)
        else:
            x, y = (rng.choices([v for _, v in side], k=len(side)) for side in (a, b))
        diffs.append(median(y) - median(x))
    return stats.percentile(diffs, 2.5), stats.percentile(diffs, 97.5)


def compare(a, b):
    low, high = min(interval(a, b, True)[0], interval(a, b, False)[0]), max(interval(a, b, True)[1], interval(a, b, False)[1])
    outcome = ("faster" if high < -MARGIN else "slower" if low > MARGIN
               else "under 10 ms" if low > -MARGIN and high < MARGIN else "inconclusive")
    return {"n": (len(a), len(b)), "delta": median([v for _, v in b]) - median([v for _, v in a]),
            "low": low, "high": high, "outcome": outcome}


def analyse(data):
    if data["kind"] != "main":
        raise observe.MeasureError("only a main run is analysed; pilot data never enters the result")

    def side(arm, parity=None):
        return [(s["round"], s["first"]["visit_ms"]) for s in cold(data, arm)
                if parity is None or s["copy"] % 2 == parity]
    result = {"main": compare(side("before"), side("lazy")), "aa": compare(side("before", 1), side("before", 0)),
              "control": compare(side("lazy"), side("heavy"))}
    result["faulty"] = result["aa"]["outcome"] in ("faster", "slower")
    return result


def delete():
    if not observe.interactive():
        raise observe.MeasureError("delete asks first; run it yourself in an interactive terminal")
    done = manifest()
    mine = [n for n in done if n.startswith(PREFIX) and n in names("main")]
    print("Workers created by this experiment:\n  " + "\n  ".join(mine))
    if not mine or not observe.confirmed(f"Delete these {len(mine)} Workers, and no others?"):
        return print("nothing deleted")
    for name in mine:
        observe.wrangler(project(name, done[name]["arm"]), "delete", "--name", name)
        del done[name]
        MANIFEST.write_text(json.dumps(done, indent=1))
        print("deleted", name)


def main(argv):
    command, arg = (argv + [None, None])[:2]
    if command in ("deploy", "measure") and arg in COPIES:
        {"deploy": deploy, "measure": measure}[command](arg)
    elif command == "check" and arg:
        log = DATA / "deploys.jsonl"
        bad = sum("error" in json.loads(line) for line in log.read_text().splitlines())
        for label, value, ok in criteria(json.loads(pathlib.Path(arg).read_text()), bad):
            print(f"{'PASS' if ok else 'FAIL'}  {label:<32}{value}")
    elif command == "analyse" and arg:
        print(json.dumps(analyse(json.loads(pathlib.Path(arg).read_text())), indent=1))
    elif command == "delete":
        delete()
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except observe.MeasureError as error:
        sys.exit(f"error: {error}")

#!/usr/bin/env python3
"""How long must a Worker rest to go cold again? Uses only the pilot's Workers. Deploys and deletes nothing.

    ./calibrate.py run          # about 12 minutes
    ./calibrate.py table FILE

Each pass: everything rests for one interval, then all 15 are visited at once, one request each on a
new connection. Passes are in random order. `before` and `lazy` are never reported separately.
"""
import concurrent.futures, datetime, json, random, sys, time
import pilot
from pilot import observe, stats

INTERVALS, PASSES, NEEDED = (15, 30, 60, 90, 120), 2, 0.85


def targets():
    done = pilot.manifest()
    wanted = pilot.names("pilot")
    missing = [n for n in wanted if n not in done]
    if missing or not all(n.startswith(pilot.PREFIX) for n in wanted):
        raise observe.MeasureError(f"pilot Workers not available: {missing}")
    return {n: (wanted[n][0], done[n]["url"]) for n in wanted}


def visit(name, arm, url, last_end):
    started = time.time()
    record = {"name": name, "arm": arm, "at": round(started, 2),
              "idle_s": round(started - last_end[name], 2) if name in last_end else None}
    try:
        timing, reply = observe.call(url)
        record.update({"cold": reply.get("cold"), **{k: round(v, 2) for k, v in timing.items()}})
    except observe.MeasureError as error:
        record["error"] = str(error)[:500]
    last_end[name] = time.time()
    return record


def run():
    workers = targets()
    order = [i for i in INTERVALS for _ in range(PASSES)]
    seed = random.SystemRandom().randrange(10**6)
    random.Random(seed).shuffle(order)
    now = datetime.datetime.now(datetime.timezone.utc)
    path = pilot.DATA / f"calibrate-{now:%Y%m%dT%H%M%SZ}.json"
    data = {"kind": "calibration", "started": now.isoformat(timespec="seconds"), "seed": seed,
            "order_s": order, "passes": []}
    last_end = {}
    with concurrent.futures.ThreadPoolExecutor(len(workers)) as pool:
        for number, rest in enumerate([None, *order]):  # the first pass is the discarded warm-up
            if rest is not None:
                time.sleep(rest)
            began = time.time()
            visits = list(pool.map(lambda n: visit(n, *workers[n], last_end), workers))
            data["passes"].append({"pass": number, "rest_s": rest, "took_s": round(time.time() - began, 2),
                                   "visits": visits})
            path.write_text(json.dumps(data, indent=1))
            print(f"pass {number}/{len(order)} rest {rest}", flush=True)
    print("saved", path)


def table(data):
    rows = []
    for rest in INTERVALS:
        visits = [v for p in data["passes"] if p["rest_s"] == rest for v in p["visits"]]
        answered = [v for v in visits if "error" not in v]
        cold = [v for v in answered if v["cold"] is True]
        row = {"rest_s": rest, "visits": len(answered), "errors": len(visits) - len(answered), "cold": len(cold),
               "idle_min_s": min((v["idle_s"] for v in visits), default=None)}
        # before and lazy pooled; the heavy control apart, since its wait is longer by construction
        for label, arms in (("light", ("before", "lazy")), ("heavy", ("heavy",))):
            group = [v for v in cold if v["arm"] in arms]
            if group:
                waits = [v["wait_ms"] for v in group]
                row[label] = {"n": len(group), "wait_p50": stats.percentile(waits, 50),
                              "wait_p25": stats.percentile(waits, 25), "wait_p75": stats.percentile(waits, 75),
                              "wait_min": min(waits), "wait_max": max(waits),
                              "tcp_p50": stats.percentile([v["tcp_ms"] for v in group], 50)}
        rows.append(row)
    return rows


def shortest(rows):
    return next((r["rest_s"] for r in rows if r["visits"] and r["cold"] / r["visits"] >= NEEDED), None)


def main(argv):
    if argv == ["run"]:
        run()
    elif len(argv) == 2 and argv[0] == "table":
        rows = table(json.loads(open(argv[1]).read()))
        for row in rows:
            print(json.dumps(row))
        print("shortest rest with at least 85% cold:", shortest(rows))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except observe.MeasureError as error:
        sys.exit(f"error: {error}")

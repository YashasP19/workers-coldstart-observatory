#!/usr/bin/env python3
"""Is the extra first-request wait about the version being new? Call one version at once, another after a pause."""
import json, pathlib, sys, time
import observe, stats

project = observe.ROOT / "js-baseline"
if len(sys.argv) != 2 or not sys.argv[1].isdigit() or int(sys.argv[1]) < 1:
    sys.exit("usage: ./delay.py ROUNDS")
rounds, pause = int(sys.argv[1]), 60
data = {"pause_s": pause, "samples": {"at-once": [], "after-pause": []}}
out = observe.ROOT / "results" / f"delay-{int(time.time())}.json"
for i in range(rounds):
    names = ["at-once", "after-pause"]
    urls = {n: observe.parse_upload(observe.wrangler(project, "versions", "upload"))[1] for n in names}
    for name in names if i % 2 == 0 else names[::-1]:
        if name == "after-pause":
            time.sleep(pause)
        first, reply = observe.call(urls[name], tries=10)
        second, _ = observe.call(urls[name])
        data["samples"][name].append({"cold": reply.get("cold"), "first_ms": first["wait_ms"],
                                      "second_ms": second["wait_ms"]})
    out.write_text(json.dumps(data, indent=1))
    print(f"round {i + 1}/{rounds}", flush=True)
for name, s in data["samples"].items():
    for key in ("first_ms", "second_ms"):
        v = [x[key] for x in s]
        print(name, key, "p50", round(stats.percentile(v, 50)), "p95", round(stats.percentile(v, 95)))
    print(name, "cold", sum(x["cold"] is True for x in s), "of", len(s))

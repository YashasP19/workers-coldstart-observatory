#!/usr/bin/env python3
"""Turn saved results into a terminal report and the website's data file.

    ./report.py                 # print every saved run and the comparisons
    ./report.py --site          # also rewrite ../docs/data.js
"""
import argparse, json, pathlib, sys
import stats

ROOT = pathlib.Path(__file__).resolve().parent
SITE_DATA = ROOT.parent / "docs" / "data.js"
STARTUP_MARGIN_MS, VISIT_MARGIN_MS = 1, 10


def normalise(raw, name):
    """Read current and older result files into one shape: {file, kind, started, samples, ...}."""
    base = {"file": name, "started": raw.get("started"), "errors": len(raw.get("errors", []))}
    if raw.get("schema") == 2:
        return {**base, "kind": raw["kind"], "idle_s": raw.get("idle_s"), "samples": raw["samples"]}
    if "pause_s" in raw:  # the upload-then-pause experiment
        return {**base, "kind": "pause", "samples": raw["samples"]}
    if isinstance(raw.get("samples"), list):  # first idle test: wait only, no connection time
        samples = {}
        for s in raw["samples"]:
            samples.setdefault(s["name"], []).append(
                {"first_cold": s["cold"], "first": {"wait_ms": s["first_ms"]}, "second": {"wait_ms": s["second_ms"]}})
        return {**base, "kind": "idle-wait", "idle_s": raw.get("idle_s"), "samples": samples}
    # first upload runs: startup time plus requests to brand-new version URLs
    return {**base, "kind": "upload", "samples": raw["samples"]}


def load(folder):
    runs = []
    for path in sorted(folder.glob("*.json")):
        try:
            runs.append(normalise(json.loads(path.read_text()), path.name))
        except (ValueError, KeyError, TypeError) as error:
            print(f"skipped {path.name}: {error!r}", file=sys.stderr)
    return runs


def startup_values(samples):
    return [s["startup_ms"] for s in samples if "startup_ms" in s]


def visits(samples, which, key="visit_ms"):
    """Cold first visits, or warm second visits. Unconfirmed samples are left out."""
    wanted = {"first": True, "second": False}[which]
    return [s[which][key] for s in samples if s.get(f"{which}_cold") is wanted and key in s[which]]


def latest(runs, kinds, names, has):
    """The newest run with enough usable samples for a verdict, else the newest with any.

    Newest rather than largest, so that your own runs replace the published ones.
    """
    usable = [r for r in runs if r["kind"] in kinds and all(has(r["samples"].get(n, [])) for n in names)]
    return max(usable, key=lambda r: (min(len(has(r["samples"][n])) for n in names) >= stats.MIN_SAMPLES,
                                      r["started"] or "", r["file"]), default=None)


def comparison(runs, pair):
    """Baseline against optimised. Both sides always come from the same run, measured interleaved."""
    names = [pair["baseline"], pair["optimised"]]
    out = {**pair, "startup": None, "visit": None}
    run = latest(runs, {"startup", "upload"}, names, startup_values)
    if run:
        a, b = (startup_values(run["samples"][n]) for n in names)
        out["startup"] = {"file": run["file"], "baseline": stats.describe(a), "optimised": stats.describe(b),
                          **stats.compare(a, b, STARTUP_MARGIN_MS)}
    run = latest(runs, {"visit"}, names, lambda s: visits(s, "first"))
    if run:
        a, b = (visits(run["samples"][n], "first") for n in names)
        out["visit"] = {"file": run["file"], "baseline": stats.describe(a), "optimised": stats.describe(b),
                        **stats.compare(a, b, VISIT_MARGIN_MS)}
    out["verdict"] = stats.verdict(out["startup"], out["visit"])
    return out


def cold_vs_warm(run):
    """Per variant: cold first visits and warm second visits of one deployed run."""
    key = "wait_ms"  # the warm request reuses the connection, so compare waits only
    rows = []
    for name, samples in run["samples"].items():
        cold, warm = visits(samples, "first", key), visits(samples, "second", key)
        if cold and warm:
            rows.append({"variant": name, "cold": [round(v, 1) for v in cold], "warm": [round(v, 1) for v in warm],
                         "cold_stats": stats.describe(cold), "warm_stats": stats.describe(warm),
                         "not_cold": len(samples) - len(cold)})
    return {"file": run["file"], "metric": key, "idle_s": run.get("idle_s"), "started": run["started"], "rows": rows}


def pitfall(runs):
    """The same wait on brand-new version URLs and on rested deployed Workers.

    A record of our own first experiments, so only the run kinds they produced are used.
    """
    upload = max((r for r in runs if r["kind"] == "upload"),
                 key=lambda r: sum(map(len, r["samples"].values())), default=None)
    rested = max((r for r in runs if r["kind"] == "idle-wait" and (r.get("idle_s") or 0) >= 240),
                 key=lambda r: sum(map(len, r["samples"].values())), default=None)
    if not (upload and rested):
        return None
    fresh = [s["cold_wait_ms"] for v in upload["samples"].values() for s in v if "cold_wait_ms" in s]
    deployed = [x for v in rested["samples"].values() for x in visits(v, "first", "wait_ms")]
    if not (fresh and deployed):
        return None
    return {"fresh": {"file": upload["file"], **stats.describe(fresh)},
            "rested": {"file": rested["file"], "idle_s": rested.get("idle_s"), **stats.describe(deployed)}}


def build(runs, pairs):
    def has_both(r):
        return any(visits(s, "first", "wait_ms") and visits(s, "second", "wait_ms") for s in r["samples"].values())
    best = max((r for r in runs if r["kind"] == "visit" and has_both(r)),
               key=lambda r: (r["started"] or "", r["file"]), default=None)
    return {"comparisons": [comparison(runs, p) for p in pairs],
            "cold_vs_warm": cold_vs_warm(best) if best else None, "pitfall": pitfall(runs),
            "runs": [{"file": r["file"], "kind": r["kind"], "errors": r["errors"],
                      "samples": sum(map(len, r["samples"].values()))} for r in runs]}


def show(data):
    print("Saved runs:")
    for r in data["runs"]:
        print(f"  {r['file']:<34}{r['kind']:<11}{r['samples']:>5} samples{r['errors']:>4} errors")
    for c in data["comparisons"]:
        print(f"\n{c['title']}: {c['baseline']} -> {c['optimised']}\n  {c['verdict']}")
        for label in ("startup", "visit"):
            m = c[label]
            if not m:
                print(f"  {label:<8} no data")
            else:
                interval = (f"change {m['delta_ms']:+.0f} ms [{m['low_ms']:+.0f}, {m['high_ms']:+.0f}]"
                            if "delta_ms" in m else f"fewer than {stats.MIN_SAMPLES} samples")
                print(f"  {label:<8} p50 {m['baseline']['p50']:.0f} -> {m['optimised']['p50']:.0f} ms, {interval}"
                      f"  (n={m['n_baseline']}/{m['n_optimised']}, {m['file']})")
    table = data["cold_vs_warm"]
    if table:
        print(f"\nCold against warm, {table['metric']} ({table['file']}):")
        for r in table["rows"]:
            print(f"  {r['variant']:<18}cold p50 {r['cold_stats']['p50']:>5.0f} (n={r['cold_stats']['n']})"
                  f"   warm p50 {r['warm_stats']['p50']:>5.0f} (n={r['warm_stats']['n']})")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--results", type=pathlib.Path, default=ROOT / "results")
    parser.add_argument("--comparisons", type=pathlib.Path, default=ROOT / "comparisons.json")
    parser.add_argument("--site", nargs="?", type=pathlib.Path, const=SITE_DATA)
    args = parser.parse_args(argv)
    runs = load(args.results)
    if not runs:
        sys.exit(f"error: no results in {args.results}")
    data = build(runs, json.loads(args.comparisons.read_text()))
    show(data)
    if args.site:
        args.site.parent.mkdir(exist_ok=True)
        args.site.write_text("// Generated by workers/report.py from workers/results. Do not edit.\n"
                             f"window.DATA = {json.dumps(data, separators=(',', ':'))};\n")
        print(f"\nwrote {args.site}")


if __name__ == "__main__":
    main()

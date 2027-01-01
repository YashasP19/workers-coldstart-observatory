#!/usr/bin/env python3
"""Show what is inside a Worker's bundle and where local startup samples land. No account needed.

    ./why.py app-before
"""
import collections, json, pathlib, sys, tempfile
import observe


def package_of(path):
    if "node_modules/" not in path:
        return "your code"
    parts = path.rsplit("node_modules/", 1)[1].split("/")
    return "/".join(parts[:2]) if parts[0].startswith("@") else parts[0]


def sizes(metafile):
    total = collections.Counter()
    for output in metafile["outputs"].values():
        for path, info in output.get("inputs", {}).items():
            total[package_of(path)] += info["bytesInOutput"]
    return total


def hot_spots(profile):
    total = collections.Counter()
    for node in profile["nodes"]:
        frame = node["callFrame"]
        if node.get("hitCount"):
            total[frame["functionName"] or "(top-level code)"] += node["hitCount"]
    return total


def main():
    if len(sys.argv) != 2 or not pathlib.Path(sys.argv[1]).is_dir():
        sys.exit("usage: ./why.py PROJECT_FOLDER")
    project = pathlib.Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as tmp:
        meta, prof = pathlib.Path(tmp, "meta.json"), pathlib.Path(tmp, "startup.cpuprofile")
        observe.wrangler(project, "deploy", "--dry-run", f"--metafile={meta}")
        observe.wrangler(project, "check", "startup", "--outfile", str(prof))
        bundle, spots = sizes(json.loads(meta.read_text())), hot_spots(json.loads(prof.read_text()))
    whole = sum(bundle.values()) or 1
    print(f"{project.name}: bundle by package (size, not time)")
    for name, size in bundle.most_common(8):
        print(f"  {name:<28}{size / 1024:>8.1f} KiB {100 * size / whole:>4.0f}%")
    samples = sum(spots.values()) or 1
    print(f"Local startup profile, {samples} samples (rough; your machine, not Cloudflare):")
    for name, hits in spots.most_common(5):
        print(f"  {name:<28}{100 * hits / samples:>4.0f}%")


if __name__ == "__main__":
    try:
        main()
    except observe.MeasureError as error:
        sys.exit(f"error: {error}")

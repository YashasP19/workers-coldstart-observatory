# Contributing

Bug reports and measurements from other locations are the most useful contributions.

- Run `python3 -m unittest discover -s workers/tests -v` before sending a change. Add a test for any
  change to timing, classification or statistics.
- The tools use the Python standard library only.
- Do not edit `docs/data.js`; regenerate it with `workers/report.py --site`.
- A claim about performance needs its result file, sample count and method in the same change.
- Result files do not record the Cloudflare data center you reached. Timings still reflect your network,
  and `errors` can contain your Workers' addresses, so read a file before sharing it.
- Never commit credentials. Wrangler keeps its login outside this folder.

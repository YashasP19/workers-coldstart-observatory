"""The rest-time calibration: which Workers it touches, and what it reports. No network."""
import json, pathlib, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "pilot"))
import calibrate, pilot


class Calibration(unittest.TestCase):
    def test_visits_only_pilot_workers_and_never_calls_wrangler(self):
        made = {n: {"url": f"https://{n}.x", "arm": a} for n, (a, _) in pilot.names("pilot").items()}
        made["someone-elses"] = {"url": "https://other", "arm": "lazy"}
        seen = []

        def call(url):
            seen.append(url)
            return {"wait_ms": 100.0, "tcp_ms": 80.0}, {"cold": True}

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(pilot, "manifest", return_value=made), \
                mock.patch.object(pilot, "DATA", pathlib.Path(tmp)), mock.patch("time.sleep"), \
                mock.patch.object(pilot.observe, "call", call), mock.patch("builtins.print"), \
                mock.patch.object(pilot.observe, "wrangler") as wrangler:
            calibrate.run()
            data = json.loads(next(pathlib.Path(tmp).glob("calibrate-*.json")).read_text())
        wrangler.assert_not_called()
        self.assertEqual(len(seen), 15 * 11)  # warm-up plus two passes for five intervals
        self.assertTrue(all("cspilot-0101-" in url for url in seen))
        self.assertEqual([r["visits"] for r in calibrate.table(data)], [30] * 5)

    def test_threshold_picks_the_shortest_interval_that_reaches_it(self):
        rows = [{"rest_s": 15, "visits": 30, "cold": 25}, {"rest_s": 30, "visits": 30, "cold": 26},
                {"rest_s": 60, "visits": 30, "cold": 30}]
        self.assertEqual(calibrate.shortest(rows), 30)
        self.assertIsNone(calibrate.shortest(rows[:1]))


if __name__ == "__main__":
    unittest.main()

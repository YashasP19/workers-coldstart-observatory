"""Safety guards and analysis rules of the first-visit experiment. No network."""
import json, pathlib, sys, tempfile, threading, time, unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "pilot"))
import pilot

real_sleep = time.sleep



def sample(round_, arm, copy, ms, cold=True):
    return {"round": round_, "arm": arm, "copy": copy, "first_cold": cold,
            "first": {"visit_ms": ms, "wait_ms": ms / 3}}


def run(before, lazy, heavy):
    return {"kind": "main", "errors": [], "samples": [
        sample(r, arm, c, ms + c % 3) for r in range(1, 13) for c in range(1, 11)
        for arm, ms in (("before", before), ("lazy", lazy), ("heavy", heavy))]}


class Guards(unittest.TestCase):
    def test_every_name_carries_the_prefix(self):
        self.assertTrue(all(n.startswith("cspilot-0101-") for n in pilot.names("main")))
        self.assertTrue(set(pilot.names("pilot")) <= set(pilot.names("main")))

    def test_an_existing_worker_stops_the_deploy(self):
        with mock.patch.object(pilot, "project"), mock.patch.object(pilot, "manifest", return_value={}), \
                mock.patch.object(pilot.observe, "wrangler", return_value="") as wrangler:
            with self.assertRaisesRegex(pilot.observe.MeasureError, "not touching"):
                pilot.deploy("pilot")
        self.assertNotIn("deploy", [c.args[1] for c in wrangler.call_args_list])

    def test_only_cloudflares_not_found_counts_as_absent(self):
        with mock.patch.object(pilot.observe, "wrangler", side_effect=pilot.observe.MeasureError("[code: 10007]")):
            self.assertFalse(pilot.exists("x", "."))
        with mock.patch.object(pilot.observe, "wrangler", side_effect=pilot.observe.MeasureError("timeout")):
            with self.assertRaises(pilot.observe.MeasureError):
                pilot.exists("x", ".")

    def test_delete_skips_anything_not_created_here(self):
        made = {"cspilot-0101-lazy-1": {"arm": "lazy"}, "someone-elses": {"arm": "lazy"}}
        with mock.patch.object(pilot, "manifest", return_value=made), mock.patch.object(pilot, "project"), \
                mock.patch.object(pilot, "MANIFEST"), mock.patch("builtins.print"), \
                mock.patch.object(pilot.observe, "interactive", return_value=True), \
                mock.patch.object(pilot.observe, "confirmed", return_value=True), \
                mock.patch.object(pilot.observe, "wrangler") as wrangler:
            pilot.delete()
        self.assertEqual([c.args[-1] for c in wrangler.call_args_list], ["cspilot-0101-lazy-1"])


class MainSchedule(unittest.TestCase):
    def run_main(self, folder):
        made = {n: {"url": n, "arm": a, "startup_ms": 1, "at": 0} for n, (a, _) in pilot.names("main").items()}
        clock, lock = [10_000.0], threading.Lock()
        visits, running, most = {}, [0], [0]

        def sleep(seconds):
            clock[0] += seconds

        def visit_sample(url):
            with lock:
                running[0] += 1
                most[0] = max(most[0], running[0])
                visits.setdefault(url, []).append(clock[0])
            real_sleep(0.001)
            with lock:
                running[0] -= 1
            return {"first_cold": True}

        with mock.patch.object(pilot, "manifest", return_value=made), mock.patch.object(pilot, "DATA", folder), \
                mock.patch.object(pilot.time, "sleep", sleep), mock.patch.object(pilot.time, "time", lambda: clock[0]), \
                mock.patch.object(pilot.observe, "visit_sample", visit_sample), mock.patch("builtins.print"):
            pilot.measure("main")
        return visits, most[0]

    def test_rests_120s_in_batches_of_15_for_12_rounds_and_only_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            visits, most = self.run_main(pathlib.Path(tmp))
            data = json.loads(next(pathlib.Path(tmp).glob("main-*.json")).read_text())
            with self.assertRaisesRegex(pilot.observe.MeasureError, "does not allow another"):
                self.run_main(pathlib.Path(tmp))
        self.assertEqual((len(visits), {len(v) for v in visits.values()}), (70, {13}))
        self.assertGreaterEqual(min(b - a for v in visits.values() for a, b in zip(v, v[1:])), 120)
        self.assertLessEqual(most, 15)
        self.assertEqual((len(data["samples"]), data["idle_s"]), (70 * 13, 120))


class Analysis(unittest.TestCase):
    def test_outcomes(self):
        self.assertEqual(pilot.analyse(run(300, 300, 500))["main"]["outcome"], "under 10 ms")
        self.assertEqual(pilot.analyse(run(330, 300, 500))["main"]["outcome"], "faster")
        self.assertEqual(pilot.analyse(run(300, 300, 500))["control"]["outcome"], "slower")

    def test_pilot_data_is_never_analysed(self):
        with self.assertRaises(pilot.observe.MeasureError):
            pilot.analyse({"kind": "pilot"})


if __name__ == "__main__":
    unittest.main()

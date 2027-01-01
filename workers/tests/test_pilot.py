"""Safety guards and analysis rules of the first-visit experiment. No network."""
import pathlib, sys, unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "pilot"))
import pilot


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

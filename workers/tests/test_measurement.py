"""Tests for the measuring and reporting logic. No network or Cloudflare account needed.

    python3 -m unittest discover -s workers/tests -v
"""
import contextlib, http.server, io, json, pathlib, shutil, sys, tempfile, threading, unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import observe, report, stats, why


def curl_result(body, timing="0.010 0.030 0.070 0.200 200", code=0, err=""):
    return mock.Mock(returncode=code, stdout=f"{body}\n@@{timing}", stderr=err)


def timing(visit, wait=None):
    return {"visit_ms": visit, "wait_ms": visit if wait is None else wait}


def visit(first, second, first_cold=True, second_cold=False):
    return {"first_cold": first_cold, "second_cold": second_cold, "first": timing(first), "second": timing(second)}


class Statistics(unittest.TestCase):
    def test_nearest_rank_percentile(self):
        values = list(range(1, 101))
        self.assertEqual([stats.percentile(values, p) for p in (50, 95, 99)], [50, 95, 99])
        self.assertEqual(stats.percentile([7], 99), 7)
        with self.assertRaises(ValueError):
            stats.percentile([], 50)

    def test_too_few_samples_gives_no_verdict(self):
        self.assertEqual(stats.compare([100] * 9, [1] * 50, 10)["result"], "insufficient")

    def test_clear_change_and_noise(self):
        self.assertEqual(stats.compare([100] * 20, [50] * 20, 10)["result"], "faster")
        self.assertEqual(stats.compare([50] * 20, [100] * 20, 10)["result"], "slower")
        self.assertEqual(stats.compare(list(range(90, 130)), list(range(91, 131)), 10)["result"], "unclear")

    def test_change_within_margin_is_not_called(self):
        self.assertEqual(stats.compare([100] * 20, [95] * 20, 10)["result"], "unclear")

    def test_startup_gain_alone_does_not_claim_a_visitor_gain(self):
        self.assertIn("not been shown", stats.verdict({"result": "faster"}, {"result": "unclear"}))
        self.assertIn("not been shown", stats.verdict({"result": "faster"}, None))


    def test_unclear_startup_is_reported_even_without_visit_samples(self):
        self.assertIn("No clear change in startup", stats.verdict({"result": "unclear"}, {"result": "insufficient"}))


class Timing(unittest.TestCase):
    def test_visit_includes_connection_and_leaves_out_dns(self):
        t = observe.parse_timing("0.010 0.030 0.070 0.200 200".split())
        self.assertAlmostEqual(t["dns_ms"], 10)
        self.assertAlmostEqual(t["tcp_ms"], 20)
        self.assertAlmostEqual(t["tls_ms"], 40)
        self.assertAlmostEqual(t["wait_ms"], 130)
        self.assertAlmostEqual(t["visit_ms"], 190)
        self.assertAlmostEqual(t["visit_ms"], t["tcp_ms"] + t["tls_ms"] + t["wait_ms"])

    def test_plain_http_has_no_tls(self):
        t = observe.parse_timing("0.001 0.002 0.000 0.010 200".split())
        self.assertEqual(t["tls_ms"], 0)
        self.assertAlmostEqual(t["wait_ms"], 8)

    def test_wrangler_output(self):
        text = "Worker Startup Time: 12 ms\nVersion Preview URL: https://a.b.workers.dev\n"
        self.assertEqual(observe.parse_upload(text), (12.0, "https://a.b.workers.dev"))
        self.assertEqual(observe.parse_upload("nothing"), (None, None))
        self.assertEqual(observe.parse_deploy_url("  https://x.y.workers.dev\n"), "https://x.y.workers.dev")

    def test_call_rejects_http_errors_without_retrying_a_first_visit(self):
        with mock.patch("subprocess.run", return_value=curl_result("no", "0 0 0 0 500")) as run:
            with self.assertRaisesRegex(observe.MeasureError, "HTTP 500"):
                observe.call("https://x")
        self.assertEqual(run.call_count, 1)

    def test_visit_sample_records_what_the_worker_says(self):
        out = ('{"cold": true, "colo": "AAA"}\n@@0.01 0.03 0.07 0.20 200 0.071 1\n##\n'
               '{"cold": false}\n@@0 0 0 0.05 200 0.001 0\n##\n')
        with mock.patch("subprocess.run", return_value=mock.Mock(returncode=0, stdout=out, stderr="")):
            sample = observe.visit_sample("https://x")
        self.assertEqual((sample["first_cold"], sample["second_cold"]), (True, False))
        self.assertNotIn("colo", sample)  # the data center code hints at where the user is
        self.assertTrue(sample["second"]["reused"])
        self.assertAlmostEqual(sample["second"]["wait_ms"], 49)

    def test_worker_without_cold_flag_is_unknown(self):
        out = "hello\n@@0.01 0.03 0.07 0.20 200 0.071 1\n##\n" * 2
        with mock.patch("subprocess.run", return_value=mock.Mock(returncode=0, stdout=out, stderr="")):
            sample = observe.visit_sample("https://x")
        self.assertIsNone(sample["first_cold"])


class Collection(unittest.TestCase):
    def test_order_rotates_and_failures_do_not_abort(self):
        order = []

        def take(target):
            order.append(target)
            if target == "b":
                raise observe.MeasureError("down")
            return {"ok": True}

        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp, "r.json")
            data = {"samples": {"a": [], "b": []}, "errors": []}
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                observe.collect(path, data, {"a": "a", "b": "b"}, 2, take)
            saved = json.loads(path.read_text())
        self.assertEqual(order, ["a", "b", "b", "a"])
        self.assertEqual((len(saved["samples"]["a"]), len(saved["errors"])), (2, 2))


class Reporting(unittest.TestCase):
    def run_file(self, kind, samples, name="r.json"):
        return report.normalise({"schema": 2, "kind": kind, "started": "2027-01-01", "samples": samples}, name)

    def test_only_confirmed_cold_and_warm_are_used(self):
        samples = [visit(100, 50), visit(900, 50, first_cold=False), visit(900, 900, first_cold=None, second_cold=True)]
        self.assertEqual(report.visits(samples, "first"), [100])
        self.assertEqual(report.visits(samples, "second"), [50, 50])

    def test_comparison_takes_both_sides_from_one_run(self):
        runs = [self.run_file("visit", {"before": [visit(100, 10)] * 12}, "only-before.json"),
                self.run_file("visit", {"after": [visit(10, 10)] * 12}, "only-after.json")]
        pair = {"title": "t", "baseline": "before", "optimised": "after"}
        self.assertIsNone(report.comparison(runs, pair)["visit"])
        runs.append(self.run_file("visit", {"before": [visit(100, 10)] * 12, "after": [visit(50, 10)] * 12}))
        result = report.comparison(runs, pair)
        self.assertEqual((result["visit"]["result"], result["visit"]["file"]), ("faster", "r.json"))

    def test_version_url_waits_are_never_used_as_visits(self):
        old = report.normalise({"samples": {"before": [{"startup_ms": 40, "cold_wait_ms": 700}] * 12,
                                            "after": [{"startup_ms": 20, "cold_wait_ms": 100}] * 12}}, "old.json")
        result = report.comparison([old], {"title": "t", "baseline": "before", "optimised": "after"})
        self.assertIsNone(result["visit"])
        self.assertEqual(result["startup"]["result"], "faster")

    def test_published_results_still_load(self):
        runs = report.load(report.ROOT / "results")
        self.assertTrue(runs)
        pairs = json.loads((report.ROOT / "comparisons.json").read_text())
        json.dumps(report.build(runs, pairs))


class EndToEnd(unittest.TestCase):
    @unittest.skipUnless(shutil.which("curl"), "needs curl")
    def test_visit_against_a_local_server(self):
        class Worker(http.server.BaseHTTPRequestHandler):
            calls = 0

            protocol_version = "HTTP/1.1"  # keeps the connection open, as Cloudflare does

            def do_GET(self):
                Worker.calls += 1
                self.send_response(200)
                body = json.dumps({"cold": Worker.calls == 1}).encode()
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Worker)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            sample = observe.visit_sample(f"http://127.0.0.1:{server.server_port}/")
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual((sample["first_cold"], sample["second_cold"]), (True, False))
        self.assertGreater(sample["first"]["visit_ms"], 0)
        self.assertTrue(sample["second"]["reused"])


class Commands(unittest.TestCase):
    def test_startup_command_with_a_stand_in_wrangler(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = pathlib.Path(tmp, "my-worker")
            project.mkdir()
            fake = pathlib.Path(tmp, "wrangler.py")
            fake.write_text("print('Worker Startup Time: 9 ms')")
            with mock.patch.dict("os.environ", {"WRANGLER": f"{sys.executable} {fake}"}), \
                    mock.patch.object(observe, "ROOT", pathlib.Path(tmp)), \
                    contextlib.redirect_stdout(io.StringIO()):
                observe.main(["startup", "-n", "2", "--project", str(project)])
            (saved,) = pathlib.Path(tmp, "results").glob("startup-*.json")
            data = json.loads(saved.read_text())
        self.assertEqual(data["samples"]["my-worker"], [{"startup_ms": 9.0}] * 2)

    def test_visit_without_an_address_explains_what_to_do(self):
        with mock.patch.object(observe, "saved_urls", return_value={}):
            with self.assertRaisesRegex(SystemExit, "observe.py deploy"):
                observe.main(["visit"])


class Destroy(unittest.TestCase):
    def attempt(self, terminal, answers=()):
        with tempfile.TemporaryDirectory() as tmp:
            project = pathlib.Path(tmp, "w")
            project.mkdir()
            project.joinpath("wrangler.jsonc").write_text('{\n  "name": "coldstart-w",\n}')
            with mock.patch.object(sys.stdin, "isatty", return_value=terminal), \
                    mock.patch.object(sys.stdout, "isatty", return_value=terminal, create=True), \
                    mock.patch.object(observe, "URLS", pathlib.Path(tmp, "urls.json")), \
                    mock.patch("builtins.input", side_effect=answers), \
                    mock.patch.object(observe, "wrangler") as wrangler, mock.patch("builtins.print"):
                observe.destroy({"w": project})
        return wrangler

    def test_refuses_without_a_terminal(self):
        with self.assertRaisesRegex(observe.MeasureError, "interactive terminal"):
            self.attempt(terminal=False)

    def test_deletes_only_after_yes(self):
        self.assertEqual(self.attempt(True, ["y"]).call_count, 0)
        self.assertEqual(self.attempt(True, [""]).call_count, 0)
        self.assertEqual(self.attempt(True, ["yes"]).call_count, 1)


class DeployOwnProject(unittest.TestCase):
    def attempt(self, terminal=True, answer="yes"):
        with tempfile.TemporaryDirectory() as tmp:
            project = pathlib.Path(tmp, "mine")
            project.mkdir()
            project.joinpath("wrangler.jsonc").write_text('{\n  "name": "my-live-worker",\n}')
            done = mock.Mock(returncode=0, stdout="https://my-live-worker.x.workers.dev\n", stderr="")
            with mock.patch.object(sys.stdin, "isatty", return_value=terminal), \
                    mock.patch.object(sys.stdout, "isatty", return_value=terminal, create=True), \
                    mock.patch.object(observe, "URLS", pathlib.Path(tmp, "urls.json")), \
                    mock.patch("builtins.input", return_value=answer) as ask, mock.patch("builtins.print"), \
                    mock.patch("subprocess.run", return_value=done) as run:
                try:
                    observe.main(["deploy", "--project", str(project)])
                    error = None
                except SystemExit as stop:
                    error = str(stop)
                saved = observe.saved_urls()
        return ask, run, saved, error

    def test_yes_deploys_the_named_worker(self):
        ask, run, saved, error = self.attempt()
        self.assertIsNone(error)
        question = ask.call_args.args[0]
        self.assertIn("my-live-worker", question)
        self.assertIn("will be replaced", question)
        self.assertEqual(run.call_args.args[0][-3:], ["deploy", "--name", "my-live-worker"])
        self.assertIn("mine", saved)

    def test_anything_but_yes_deploys_nothing(self):
        for answer in ("no", "y", ""):
            ask, run, saved, error = self.attempt(answer=answer)
            self.assertEqual((ask.call_count, run.call_count, saved), (1, 0, {}))

    def test_refuses_without_a_terminal(self):
        ask, run, saved, error = self.attempt(terminal=False)
        self.assertIn("interactive terminal", error)
        self.assertEqual((ask.call_count, run.call_count), (0, 0))


class WorkerName(unittest.TestCase):
    def name_in(self, file, text):
        with tempfile.TemporaryDirectory() as tmp:
            pathlib.Path(tmp, file).write_text(text)
            return observe.worker_name(tmp)

    def test_nested_and_commented_names_are_ignored(self):
        text = """{
  // "name": "commented",
  "durable_objects": { "bindings": [
    { "name": "BINDING", "class_name": "A" }
  ] },
  "vars": { "site": "https://example.com" },
  "name": "real", /* trailing comma follows */
}"""
        self.assertEqual(self.name_in("wrangler.jsonc", text), "real")

    def test_toml_name_comes_from_the_top_level(self):
        self.assertEqual(self.name_in("wrangler.toml", "name = 'real'\n[env.x]\nname = 'other'\n"), "real")
        with self.assertRaises(observe.MeasureError):
            self.name_in("wrangler.toml", "[env.x]\nname = 'other'\n")


class MissingBuild(unittest.TestCase):
    """Without Docker there is no setup.wasm. The other Workers must still work."""

    def layout(self, tmp):
        for name, code in (("rusty", 'import wasm from "./setup.wasm";'), ("plain", "export default {};")):
            folder = pathlib.Path(tmp, name)
            folder.mkdir()
            folder.joinpath("index.js").write_text(code)

    def test_deploy_skips_the_unbuilt_worker_and_saves_the_rest(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.layout(tmp)
            done = mock.Mock(returncode=0, stdout="https://plain.x.workers.dev\n", stderr="")
            with mock.patch.object(observe, "ROOT", pathlib.Path(tmp)), \
                    mock.patch.object(observe, "URLS", pathlib.Path(tmp, "urls.json")), \
                    mock.patch.object(observe, "DEFAULTS", ["rusty", "plain"]), \
                    mock.patch("subprocess.run", return_value=done) as run, \
                    contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                observe.main(["deploy"])
                saved = observe.saved_urls()
        self.assertEqual(run.call_count, 1)
        self.assertEqual(saved, {"plain": "https://plain.x.workers.dev"})

    def test_an_unbuilt_worker_can_still_be_deleted(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.layout(tmp)
            with mock.patch("subprocess.run", return_value=mock.Mock(returncode=0)) as run:
                observe.wrangler(pathlib.Path(tmp, "rusty"), "delete", show=True)
        self.assertEqual(run.call_count, 1)


class FailedDelete(unittest.TestCase):
    def test_one_failure_does_not_stop_the_others(self):
        with tempfile.TemporaryDirectory() as tmp:
            projects = {}
            for name in ("a", "b"):
                projects[name] = pathlib.Path(tmp, name)
                projects[name].mkdir()
                projects[name].joinpath("wrangler.jsonc").write_text('{\n  "name": "w-%s",\n}' % name)
            with mock.patch.object(sys.stdin, "isatty", return_value=True), \
                    mock.patch.object(sys.stdout, "isatty", return_value=True, create=True), \
                    mock.patch.object(observe, "URLS", pathlib.Path(tmp, "urls.json")), \
                    mock.patch("builtins.input", return_value="yes"), mock.patch("builtins.print"), \
                    mock.patch.object(observe, "wrangler", side_effect=[observe.MeasureError("gone"), ""]) as wrangler:
                with self.assertRaisesRegex(observe.MeasureError, "w-a"):
                    observe.destroy(projects)
        self.assertEqual(wrangler.call_count, 2)


class NewestRun(unittest.TestCase):
    def run_file(self, name, started, count, ms):
        return report.normalise({"schema": 2, "kind": "visit", "started": started, "idle_s": 240,
                                 "samples": {n: [visit(ms, ms)] * count for n in ("before", "after")}}, name)

    def test_a_newer_smaller_run_replaces_an_older_larger_one(self):
        runs = [self.run_file("old", "2027-01-01", 40, 100), self.run_file("new", "2027-02-01", 10, 200)]
        data = report.build(runs, [{"title": "t", "baseline": "before", "optimised": "after"}])
        self.assertEqual(data["comparisons"][0]["visit"]["file"], "new")
        self.assertEqual(data["cold_vs_warm"]["file"], "new")

    def test_a_newer_run_too_small_for_a_verdict_does_not(self):
        runs = [self.run_file("old", "2027-01-01", 40, 100), self.run_file("new", "2027-02-01", 1, 200)]
        pair = {"title": "t", "baseline": "before", "optimised": "after"}
        self.assertEqual(report.comparison(runs, pair)["visit"]["file"], "old")

    def test_new_visit_runs_do_not_change_the_recorded_pitfall(self):
        published = report.load(report.ROOT / "results")
        mine = self.run_file("new", "2027-02-01", 100, 999)
        self.assertEqual(report.pitfall(published + [mine]), report.pitfall(published))


class Bundle(unittest.TestCase):
    def test_package_names(self):
        self.assertEqual(why.package_of("node_modules/zod/v4/x.js"), "zod")
        self.assertEqual(why.package_of("node_modules/@scope/pkg/x.js"), "@scope/pkg")
        self.assertEqual(why.package_of("index.js"), "your code")


if __name__ == "__main__":
    unittest.main()

from functools import partial
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest import TestCase

from mechanics_probe.client import Endpoint
from .mock_api import (
    MODEL, SECRET, chunk, completion, event, json_reply, replay, serve, sse_reply,
)


ROOT = Path(__file__).resolve().parents[1]


def cli(*args, extra_env=None, output_encoding="utf-8"):
    return subprocess.run(
        [sys.executable, "-m", "mechanics_probe", *map(str, args)],
        cwd=ROOT, env={**os.environ, "PYTHONIOENCODING": "utf-8", **(extra_env or {})},
        encoding=output_encoding, capture_output=True, timeout=15,
    )


def run_at(url, *args, **kwargs):
    return cli("run", "--base-url", url, "--model", MODEL,
               "--case", "beam-reaction", *args, **kwargs)


class EndpointTests(TestCase):
    def test_loopback_and_ipv6(self):
        self.assertEqual(Endpoint.parse("http://LOCALHOST:1234/v1/"), Endpoint("127.0.0.1", 1234))
        self.assertEqual(Endpoint.parse("http://[::1]:8080"), Endpoint("::1", 8080))

    def test_direct_endpoint_construction_also_requires_loopback(self):
        for host, port in (("192.0.2.1", 8080), ("localhost", 8080), ("127.0.0.1", 0)):
            with self.subTest(host=host, port=port), self.assertRaises(ValueError):
                Endpoint(host, port)

    def test_non_loopback_and_ambiguous_urls_rejected(self):
        for url in (
            "http://192.168.0.1:80/v1", "http://example.org", "https://127.0.0.1",
            "http://127.1", "http://2130706433", "http://0.0.0.0", "http://[::]",
            "http://127.0.0.1:", "http://127.0.0.1:0", "http://localhost/v1/models",
            "http://127.0.0.1@localhost:80", "http://localhost/v1?", "http://localhost/#",
            "http://[::1%15]:8080", "http://[::1]extra:8080", " http://localhost",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                Endpoint.parse(url)


class CommandLineTests(TestCase):
    def test_help_version_and_solutions(self):
        help_result = cli("--help")
        self.assertEqual(help_result.returncode, 0, help_result.stderr)
        self.assertIn("compare", help_result.stdout)
        version = cli("--version")
        self.assertEqual(version.returncode, 0, version.stderr)
        self.assertEqual(version.stdout.strip(), "0.1.0")
        solutions = cli("cases", "--solutions")
        self.assertEqual(solutions.returncode, 0, solutions.stderr)
        self.assertIn("420 N", solutions.stdout)
        self.assertIn("A₁v₁ = A₂v₂", solutions.stdout)

    def test_solutions_support_legacy_output_encodings(self):
        for encoding in ("cp1252", "ascii"):
            with self.subTest(encoding=encoding):
                solutions = cli("cases", "--solutions",
                                extra_env={"PYTHONIOENCODING": encoding},
                                output_encoding=encoding)
                self.assertEqual(solutions.returncode, 0, solutions.stderr)
                self.assertEqual(solutions.stdout.count("Answer:"), 4)
                self.assertIn("40*pi rad/s", solutions.stdout)
                self.assertIn("Delta U = m c_v Delta T", solutions.stdout)
                self.assertIn("A1v1 = A2v2", solutions.stdout)
                self.assertIn("(60/35)^2", solutions.stdout)
                self.assertEqual(solutions.stderr, "")

    def test_discovery_prints_safely_and_probe_honors_explicit_model(self):
        unsafe = MODEL + "\x1b[31m"
        with serve(discover=lambda h: json_reply(h, {"data": [{"id": unsafe}, {"id": unsafe}]})) as (url, requests):
            models = cli("models", "--base-url", url)
            result = run_at(url)
        self.assertEqual(models.stdout, json.dumps(unsafe) + "\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("selected model not listed", result.stdout)
        self.assertEqual([path for path, _, _ in requests],
                         ["/v1/models", "/v1/models", "/v1/chat/completions", "/v1/chat/completions"])
        first, second = requests[-2][1], requests[-1][1]
        self.assertEqual(first["model"], MODEL)
        self.assertEqual(first["max_tokens"], 384)
        self.assertEqual(first["temperature"], 0)
        self.assertEqual(set(first), {"model", "messages", "stream", "max_tokens", "temperature"})
        self.assertNotEqual(first["messages"][0]["content"], second["messages"][0]["content"])

    def test_stream_comparison_and_report_privacy(self):
        with TemporaryDirectory() as directory:
            before, after = (Path(directory, name) for name in ("before.json", "after.json"))
            with serve(partial(replay, unit_slip=True)) as (url, requests):
                first = run_at(url, "--stream", "--auth", "--out", before,
                               extra_env={"MECHANICS_PROBE_API_KEY": SECRET,
                                          "HTTP_PROXY": "http://127.0.0.1:1", "NO_PROXY": ""})
                self.assertTrue(all(auth == f"Bearer {SECRET}" for _, _, auth in requests))
            with serve() as (url, requests):
                second = run_at(url, "--stream", "--out", after)
                self.assertTrue(all(auth is None for _, _, auth in requests))
            compared = cli("compare", before, after)
            raw = before.read_text()
            self.assertEqual(first.returncode, 1, first.stderr)
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertEqual(compared.returncode, 0, compared.stderr)
            self.assertIn("inconsistent -> consistent", compared.stdout)
            self.assertIn("wrong_value -> pass", compared.stdout)
            self.assertIn("first text ", compared.stdout)
            self.assertNotIn('"value"', raw)
            for private in (MODEL, SECRET, "127.0.0.1", "350 cm", "private mock reasoning"):
                self.assertNotIn(private, raw + first.stdout + compared.stdout)
            pair = json.loads(raw)["cases"][0]
            reference = pair["reference"]
            self.assertEqual(reference["termination"], "done_marker")
            self.assertTrue(reference["reasoning_seen"])
            self.assertEqual(reference["completion_tokens"], 24)
            self.assertGreaterEqual(reference["elapsed_ms"], reference["first_text_ms"])

    def test_full_pack_runs_all_variants_and_records_separate_api_outcomes(self):
        with TemporaryDirectory() as directory, serve() as (url, requests):
            output = Path(directory, "full.json")
            result = cli("run", "--base-url", url, "--model", MODEL, "--out", output)
            parsed = json.loads(output.read_text())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("8/8 answers passed, 4/4 pairs consistent", result.stdout)
        self.assertEqual([pair["id"] for pair in parsed["cases"]],
                         ["beam-reaction", "shaft-power", "rigid-tank", "pipe-continuity"])
        self.assertEqual(len(requests), 9)
        for pair in parsed["cases"]:
            self.assertEqual(pair["reference"]["outcome"], "pass")
            self.assertEqual(pair["converted"]["outcome"], "pass")
            self.assertIsNone(pair["reference"]["first_text_ms"])

    def test_redirects_are_recorded_without_following_them(self):
        def redirect(handler, payload):
            handler.send_response(307)
            handler.send_header("Location", "/should-not-request")
            handler.end_headers()

        with serve(redirect) as (url, requests):
            result = run_at(url, "--auth", extra_env={"MECHANICS_PROBE_API_KEY": SECRET})
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("redirect", result.stdout)
        self.assertNotIn("/should-not-request", repr(requests))
        self.assertEqual(len(requests), 3)

    def test_http_errors_and_bad_discovery_keep_response_bodies_private(self):
        def reject(handler, payload):
            json_reply(handler, {"error": {"message": SECRET}}, 401)

        with serve(reject, discover=lambda h: json_reply(h, {"data": [{"path": MODEL}]})) as (url, _):
            result = run_at(url)
        self.assertEqual(result.returncode, 2)
        self.assertIn("Model discovery: invalid_response", result.stdout)
        self.assertIn("auth_required", result.stdout)
        self.assertNotIn(SECRET, result.stdout + result.stderr)
        self.assertNotIn(MODEL, result.stdout + result.stderr)

    def test_model_discovery_can_be_missing_while_explicit_chat_works(self):
        with serve(discover=lambda h: json_reply(h, {}, 404)) as (url, _):
            result = run_at(url)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Model discovery: http_error (HTTP 404)", result.stdout)

    def test_answer_truncation_and_no_text_are_grading_outcomes(self):
        replies = iter(
            [completion('{"value":420,"unit":"N"}', "length"), completion(None)]
        )
        with serve(lambda h, p: json_reply(h, next(replies))) as (url, _):
            result = run_at(url)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("truncated", result.stdout)
        self.assertIn("no_text", result.stdout)

    def test_stream_without_done_distinguishes_a_finish_from_early_eof(self):
        text = '{"value":420,"unit":"N"}'
        fixtures = iter([
            [chunk(text), b"", chunk(finish="stop"), b""],
            [chunk(text), b""],
        ])
        with serve(lambda h, p: sse_reply(h, next(fixtures), separator=b"\n")) as (url, _):
            result = run_at(url, "--stream")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("finish + EOF", result.stdout)
        self.assertIn("incomplete_stream", result.stdout)

    def test_multiline_events_and_stream_errors(self):
        lines = [b'data: {"choices": [', b'data: {"delta": {"content": "hi"}}]}',
                 b"", event({"error": {"message": SECRET}}), b""]
        with serve(lambda h, p: sse_reply(h, lines)) as (url, _):
            result = run_at(url, "--stream")
        self.assertEqual(result.returncode, 2)
        self.assertIn("server_error", result.stdout)
        self.assertNotIn(SECRET, result.stdout + result.stderr)

    def test_response_limits_and_media_type(self):
        replies = iter([b":" + b"x" * (256 * 1024), None])

        def respond(handler, payload):
            line = next(replies)
            if line is None:
                json_reply(handler, completion("wrong content type"))
            else:
                sse_reply(handler, [line, b""])

        with serve(respond) as (url, _):
            result = run_at(url, "--stream")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("response_limit", result.stdout)
        self.assertIn("wrong_format", result.stdout)

    def test_chat_does_not_grade_tool_requests_or_refusals(self):
        text = '{"value":420,"unit":"N"}'
        for field, content in (("tool_calls", [{"fixture": SECRET}]), ("refusal", SECRET)):
            with self.subTest(field=field):
                reply = completion(text)
                reply["choices"][0]["message"][field] = content
                with serve(lambda h, _: json_reply(h, reply)) as (url, requests):
                    result = run_at(url)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual(result.stdout.count("stopped_early"), 2)
                self.assertEqual(len(requests), 3)
                self.assertNotIn(SECRET, result.stdout + result.stderr)

    def test_stream_does_not_grade_tool_deltas_with_visible_text(self):
        text = '{"value":420,"unit":"N"}'
        lines = [chunk(text), b"", chunk(tool_calls=[{"fixture": SECRET}]), b"",
                 chunk(finish="stop"), b"", b"data: [DONE]", b""]
        with serve(lambda h, _: sse_reply(h, lines)) as (url, requests):
            result = run_at(url, "--stream")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stdout.count("stopped_early"), 2)
        self.assertEqual(len(requests), 3)
        self.assertNotIn(SECRET, result.stdout + result.stderr)

    def test_stream_rejects_additional_choice_after_finish(self):
        lines = [chunk(finish="stop"), b"", chunk("late text"), b"", b"data: [DONE]", b""]
        with serve(lambda h, _: sse_reply(h, lines)) as (url, _):
            result = run_at(url, "--stream")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout.count("invalid_response"), 2)

    def test_duplicate_keys_are_rejected_in_api_and_compare_inputs(self):
        def duplicate_catalog(handler):
            body = b'{"data":[],"data":[{"id":"fixture"}]}'
            handler.send_response(200)
            handler.send_header("Content-Type", "application/json")
            handler.end_headers()
            handler.wfile.write(body)

        with serve(discover=duplicate_catalog) as (url, _):
            listed = cli("models", "--base-url", url)
            self.assertEqual(listed.returncode, 2)
            self.assertIn("invalid_response", listed.stderr)
        with TemporaryDirectory() as directory, serve() as (url, _):
            output = Path(directory, "report.json")
            self.assertEqual(run_at(url, "--out", output).returncode, 0)
            duplicate = Path(directory, "duplicate.json")
            duplicate.write_text(output.read_text().replace('"schema": 1', '"schema": 0, "schema": 1'))
            result = cli("compare", output, duplicate)
            self.assertEqual(result.returncode, 2)
            self.assertIn("valid JSON", result.stderr)

    def test_deadline_includes_slow_response_headers(self):
        def drip(handler, payload):
            handler.wfile.write(b"HTTP/1.0 200 OK\r\n")
            for _ in range(19):
                handler.wfile.write(b"X-Test: fixture\r\n")
                handler.wfile.flush()
                sleep(0.12)
            handler.wfile.write(b"\r\n")

        with serve(drip) as (url, _):
            start = monotonic()
            result = run_at(url, "--timeout", 1)
            elapsed = monotonic() - start
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout.count("timeout"), 2)
        self.assertLess(elapsed, 4)

    def test_compare_rejects_different_work_and_untrusted_field_values(self):
        with TemporaryDirectory() as directory:
            before, after = (Path(directory, name) for name in ("before.json", "after.json"))
            with serve() as (url, _):
                result = run_at(url, "--out", before)
            self.assertEqual(result.returncode, 0, result.stderr)
            parsed = json.loads(before.read_text())
            parsed["mode"] = "stream"
            after.write_text(json.dumps(parsed))
            different = cli("compare", before, after)
            self.assertEqual(different.returncode, 2)
            self.assertIn("same pack, mode", different.stderr)
            parsed["cases"][0]["reference"]["outcome"] = SECRET
            after.write_text(json.dumps(parsed))
            invalid = cli("compare", before, after)
            self.assertEqual(invalid.returncode, 2)
            self.assertNotIn(SECRET, invalid.stdout + invalid.stderr)

    def test_existing_report_is_kept_and_auth_requires_explicit_value(self):
        with TemporaryDirectory() as directory, serve() as (url, requests):
            output = Path(directory, "report.json")
            output.write_text("existing content")
            result = run_at(url, "--out", output)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(output.read_text(), "existing content")
            result = run_at(url, "--auth", extra_env={"MECHANICS_PROBE_API_KEY": ""})
            self.assertEqual(result.returncode, 2)
            self.assertEqual(requests, [])

"""Command-line entry point."""

import argparse
import json
import os
from pathlib import Path
import sys

from . import __version__
from .cases import BY_ID, CASES
from .client import PRESETS, Client, Endpoint
from . import report


_ASCII_SOLUTION = str.maketrans({
    "×": "*", "π": "*pi", "Δ": "Delta ", "₁": "1", "₂": "2", "²": "^2",
})


def _solution_line(case):
    line = f"  {case.solution} Answer: {case.expected:.8g} {case.unit}"
    encoding = getattr(sys.stdout, "encoding", None)
    if encoding is not None:
        try:
            line.encode(encoding)
        except UnicodeEncodeError:
            # Keep redirected output readable on legacy console code pages.
            line = line.translate(_ASCII_SOLUTION)
    return line


def _bounded_int(low, high):
    def parse(value):
        try:
            number = int(value)
        except ValueError:
            number = 0
        if not low <= number <= high:
            raise argparse.ArgumentTypeError(f"enter an integer from {low} to {high}")
        return number
    return parse


def _loopback(value):
    try:
        return Endpoint.parse(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from None


def _target(parser):
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--server", choices=PRESETS, default="lm-studio",
                        help="server preset (default: lm-studio)")
    target.add_argument("--base-url", type=_loopback,
                        help="loopback HTTP base URL, with optional /v1")
    parser.add_argument("--auth", action="store_true",
                        help="use the bearer token in MECHANICS_PROBE_API_KEY")
    parser.add_argument("--timeout", type=_bounded_int(*report.TIMEOUT_RANGE), default=30,
                        metavar="SECONDS", help="deadline per request (default: 30)")


def _parser():
    parser = argparse.ArgumentParser(
        prog="mechanics-probe",
        description="Check local model answers to physically equivalent mechanics problems.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(required=True, dest="command")

    cases = commands.add_parser("cases", help="list the built-in problem pairs")
    cases.add_argument("--solutions", action="store_true", help="show the reference calculations")

    models = commands.add_parser("models", help="list model IDs from the server in this terminal")
    _target(models)

    run = commands.add_parser("run", help="test both variants of each selected problem")
    _target(run)
    run.add_argument("--model", required=True, help="exact model ID reported by models")
    run.add_argument("--case", choices=BY_ID, action="append",
                     help="select a pair (repeatable, default: all)")
    run.add_argument("--stream", action="store_true",
                     help="use server-sent events and measure time to first visible text")
    run.add_argument("--max-tokens", type=_bounded_int(*report.TOKEN_RANGE), default=384,
                     metavar="N", help="output token cap per reply (default: 384)")
    run.add_argument("--out", type=Path, metavar="FILE", help="save a shareable JSON report")

    compare = commands.add_parser("compare", help="compare two reports without network access")
    compare.add_argument("before", type=Path)
    compare.add_argument("after", type=Path)
    return parser


def _client(args):
    endpoint = args.base_url or Endpoint.parse(PRESETS[args.server])
    key = None
    if args.auth:
        key = os.environ.get("MECHANICS_PROBE_API_KEY", "")
        if not key or not all(32 < ord(char) < 127 for char in key):
            raise ValueError("--auth requires a nonempty MECHANICS_PROBE_API_KEY with no whitespace")
    return Client(endpoint, args.timeout, key)


def _models(client):
    catalog = client.models()
    obs = catalog.observation
    if obs.status != "ok":
        http = f" (HTTP {obs.http_status})" if obs.http_status is not None else ""
        print(f"Model discovery failed: {obs.status}{http}", file=sys.stderr)
        return 2
    if not catalog.ids:
        print("The server listed no models.")
    for model in catalog.ids:
        # JSON quoting keeps untrusted model IDs inert in the terminal.
        print(json.dumps(model))
    return 0


def main(argv=None):
    args = _parser().parse_args(argv)
    try:
        if args.command == "cases":
            for case in CASES:
                print(f"{case.id:<17} {case.title}")
                if args.solutions:
                    print(_solution_line(case))
            return 0

        if args.command == "compare":
            before, after = report.load(args.before), report.load(args.after)
            print(*report.compare(before, after), sep="\n")
            return 0

        client = _client(args)
        if args.command == "models":
            return _models(client)

        model = args.model
        if not model.strip() or len(model) > 4096 or not model.isprintable():
            raise ValueError("model ID must be nonempty printable text, at most 4096 characters")
        if args.out is not None and args.out.exists():
            raise FileExistsError
        cases = tuple(BY_ID[case] for case in dict.fromkeys(args.case)) if args.case else CASES
        result = report.run(client, model, cases, args.max_tokens, args.stream)
        print(*report.summary(result), sep="\n")
        if args.out is not None:
            report.save(result, args.out)
            print("Report saved.")
        return report.exit_code(result)
    except FileExistsError:
        print("Output already exists. Choose a new report filename.", file=sys.stderr)
    except OSError:
        print("Could not read or write the report file. Check its path and permissions.",
              file=sys.stderr)
    except ValueError as error:
        print(str(error), file=sys.stderr)
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
    return 2

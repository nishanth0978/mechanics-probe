"""Demonstrate a reproducible unit-conversion failure without a model."""

from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory

from mechanics_probe.cli import main as cli
from .mock_api import MODEL, replay, serve


def main():
    print("Synthetic demo. Answers and timing come from a scripted loopback server.")
    with TemporaryDirectory() as folder:
        before, after = Path(folder, "before.json"), Path(folder, "after.json")
        for label, path, unit_slip, expected in (
            ("Before", before, True, 1), ("After", after, False, 0),
        ):
            print(f"\n{label}")
            with serve(partial(replay, unit_slip=unit_slip)) as (url, _):
                result = cli([
                    "run", "--base-url", url, "--model", MODEL, "--case", "beam-reaction",
                    "--stream", "--out", str(path),
                ])
            if result != expected:
                raise SystemExit(f"Unexpected demo exit code {result}")
        print("\nComparison")
        return cli(["compare", str(before), str(after)])


if __name__ == "__main__":
    raise SystemExit(main())

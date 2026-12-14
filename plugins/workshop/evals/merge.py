"""Joins the runner's results for one case each into the one result score.py reads, and prints what they cost.
run.sh runs the runner once a case, so it can stop between cases on a limit or the cost cap.
Usage: merge.py [--partial] <out aggregate-result.json> <case aggregate-result.json>...

A file that's missing is a case that never ran, and is left out. With none, it writes nothing, so score.py says so.
--partial marks the result as cut short, for the cases run.sh skipped."""

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def merge(results: list[dict[str, Any]], partial: bool = False) -> dict[str, Any]:
    """The first result that ran, with every result's cases and cost, and partial if any was. A reused result's
    folder and date are an earlier run's, and score.py finds each case that ran under this folder."""
    top = next((r for r in results if not any("reused" in case for case in r["cases"])), results[0])
    return {
        **top,
        "costUsd": sum(r.get("costUsd") or 0 for r in results),
        "partial": partial or any(r.get("partial") for r in results),
        "cases": [case for r in results for case in r["cases"]],
    }


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Join per-case eval results into one.")
    parser.add_argument("out", type=Path)
    parser.add_argument("--partial", action="store_true")
    parser.add_argument("results", type=Path, nargs="*")
    args = parser.parse_args(argv)
    results = [json.loads(path.read_text(encoding="utf-8")) for path in args.results if path.is_file()]
    if not results:
        print(0)
        return 0
    merged = merge(results, args.partial)
    args.out.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
    print(merged["costUsd"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

"""Validate historical environments without invoking an LLM."""

import argparse
import csv
from tools.csv_utils import dict_reader
import json
import shutil
import time
import traceback

from pathlib import Path
from tempfile import TemporaryDirectory

from environment import prepare_environment, run_build
from tools.json_utils import write_json


ROOT = Path(__file__).resolve().parent

DEFAULT_BENCHMARK = Path(
    "/data/henrique/historical-java-repro/benchmark"
)


def load_candidates(benchmark_root):

    evidence = (
        benchmark_root
        / "validation-evidence/reproduction_results.csv"
    )

    candidates = {}

    with evidence.open() as file:

        for row in dict_reader(file):

            if row["Status"].strip().upper() != "PASS":
                continue

            project = row["Repository"]
            commit = row["Commit"]

            script = (
                benchmark_root / "repositories"
                / project / "commits"
                / commit[:12] / "reproduce.sh"
            )

            if script.is_file():
                candidates[(project, commit[:12])] = {
                    "project": project,
                    "commit": commit,
                    "historical_duration": float(
                        row["DurationSeconds"]
                    ),
                }

    return sorted(
        candidates.values(),
        key=lambda item: item["historical_duration"],
    )


def validate(candidate, benchmark_root, output_root):

    project = candidate["project"]
    commit = candidate["commit"]

    destination = (
        output_root / project / commit[:12]
    )

    destination.mkdir(parents=True, exist_ok=True)

    started = time.monotonic()

    result = {
        **candidate,
        "status": "FAIL",
    }

    result_file = destination / "result.json"

    write_json(
        result_file,
        {**result, "status": "RUNNING"},
    )

    with TemporaryDirectory(
        prefix="environment-validation-",
        dir=output_root,
    ) as temp:

        metadata = None

        try:

            metadata = prepare_environment(
                benchmark_root=benchmark_root,
                project=project,
                commit=commit,
                output_root=Path(temp),
            )

            build = run_build(metadata)

            result.update({
                "status": (
                    "PASS" if build["ok"] else "FAIL"
                ),
                "build_seconds": build["elapsed_seconds"],
                "return_code": build["return_code"],
                "offline": build["offline"],
                "head_before": build["head_before"],
                "head_after": build["head_after"],
            })

            log = Path(build["log_path"])

            shutil.copy2(
                log,
                destination / "build.log",
            )

        except Exception as exc:

            result["status"] = "ERROR"

            result["reason"] = (
                f"{type(exc).__name__}: {exc}"
            )

            (destination / "error.log").write_text(
                traceback.format_exc()
            )

            if metadata is not None:

                log = (
                    Path(metadata["run_dir"])
                    / "build.log"
                )

                if log.is_file():
                    shutil.copy2(
                        log,
                        destination / "build.log",
                    )

    result["total_seconds"] = round(
        time.monotonic() - started, 2
    )

    write_json(result_file, result)

    return result


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--benchmark-root",
        type=Path,
        default=DEFAULT_BENCHMARK,
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "validation",
    )

    parser.add_argument(
        "--limit",
        type=int,
        default=None,
    )

    args = parser.parse_args()

    if args.limit is not None and args.limit <= 0:
        parser.error("--limit must be positive.")

    benchmark = args.benchmark_root.resolve()
    output = args.output.resolve()

    output.mkdir(parents=True, exist_ok=True)

    candidates = load_candidates(benchmark)

    if args.limit is not None:
        candidates = candidates[:args.limit]

    results = []

    for index, candidate in enumerate(candidates, 1):

        project = candidate["project"]
        commit = candidate["commit"]

        print(
            f"\n[{index}/{len(candidates)}] "
            f"{project} / {commit[:12]}",
            flush=True,
        )

        previous = (
            output / project / commit[:12]
            / "result.json"
        )

        if previous.is_file():

            saved = json.loads(previous.read_text())

            if (
                saved["status"] == "PASS"
                and saved["commit"] == commit
            ):
                print("Already validated: SKIP")
                results.append(saved)
                continue

        result = validate(
            candidate,
            benchmark,
            output,
        )

        results.append(result)

        print(
            f"RESULT: {result['status']}",
            flush=True,
        )

        write_json(
            output / "results.json",
            results,
        )

    write_json(output / "results.json", results)

    summary = {
        "total": len(results),
        "passed": sum(
            r["status"] == "PASS" for r in results
        ),
        "failed": sum(
            r["status"] == "FAIL" for r in results
        ),
        "errors": sum(
            r["status"] == "ERROR" for r in results
        ),
    }

    write_json(output / "summary.json", summary)

    print("\n========== VALIDATION SUMMARY ==========")
    print(json.dumps(summary, indent=2))

    return 0 if summary["passed"] == summary["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

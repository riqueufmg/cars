from __future__ import annotations

import argparse
import json
import time
import traceback

from pathlib import Path

from environment import prepare_environment
from agents import run_codex, SMELLS
from evaluation import run_evaluation
from tools.json_utils import write_json
from tools.retention import cleanup_snapshots


ROOT = Path(__file__).resolve().parent

DEFAULT_BENCHMARK_ROOT = Path(
    "/data/henrique/historical-java-repro/benchmark"
)

AGENTS = {
    "codex": run_codex,
}


def run_experiment(
    benchmark_root: Path,
    project: str,
    commit: str,
    smell: str,
    target_name: str,
    agent: str = "codex",
    output_root: Path = ROOT / "experiments",
    model: str | None = None,
    timeout: int | None = None,
    retention: str = "artifacts",
) -> dict:

    smell = smell.strip().upper()
    target_name = target_name.strip()

    if smell not in SMELLS:
        raise ValueError(f"Unsupported smell: {smell}")

    if agent not in AGENTS:
        raise ValueError(f"Unsupported agent: {agent}")

    if not target_name:
        raise ValueError("Target name cannot be empty.")

    if timeout is not None and timeout <= 0:
        raise ValueError("Timeout must be positive.")

    if retention not in {"artifacts", "full"}:
        raise ValueError(
            f"Unsupported retention policy: {retention}"
        )

    started = time.monotonic()

    metadata = None
    current_step = "environment"

    try:

        current_step = "toolchain_validation"

        from tools.toolchains import get_analysis_java

        analysis_java = get_analysis_java()

        print(
            f"Analysis Java: {analysis_java}",
            flush=True,
        )

        current_step = "environment"

        print(
            "\n========== ENVIRONMENT SETUP ==========",
            flush=True,
        )

        metadata = prepare_environment(
            benchmark_root=benchmark_root.resolve(),
            project=project,
            commit=commit,
            output_root=output_root.resolve(),
        )

        run_dir = Path(metadata["run_dir"]).resolve()

        configuration = {
            "project": project,
            "requested_commit": commit,
            "historical_commit": metadata["historical_commit"],
            "smell": smell,
            "target_name": target_name,
            "agent": agent,
            "model": model,
            "timeout_seconds": timeout,
            "retention": retention,
            "analysis_java": str(analysis_java),
            "benchmark_root": str(benchmark_root.resolve()),
            "output_root": str(output_root.resolve()),
        }

        write_json(
            run_dir / "experiment.json",
            configuration,
        )

        current_step = "agent"

        print(
            "\n========== CODING AGENT ==========",
            flush=True,
        )

        agent_result = AGENTS[agent](
            metadata,
            smell,
            target_name,
            model=model,
            timeout=timeout,
        )

        if agent_result["status"] != "completed":

            result = {
                "status": (
                    "agent_timeout"
                    if agent_result.get("timed_out")
                    else "agent_failed"
                ),
                "evaluation_valid": False,
                "refactoring_success": False,
                "agent_execution": agent_result,
                "failed_step": "agent",
            }

        else:

            current_step = "evaluation"

            print(
                "\n========== INDEPENDENT EVALUATION ==========",
                flush=True,
            )

            result = run_evaluation(
                metadata,
                smell,
                target_name,
            )

    except Exception as exc:

        result = {
            "status": "execution_failed",
            "evaluation_valid": False,
            "refactoring_success": False,
            "failed_step": current_step,
            "reason": f"{type(exc).__name__}: {exc}",
        }

        if metadata is not None:

            run_dir = Path(metadata["run_dir"]).resolve()

            (run_dir / "error.log").write_text(
                traceback.format_exc()
            )

        else:
            traceback.print_exc()

    result.update({
        "project": project,
        "smell": smell,
        "target_name": target_name,
        "agent": agent,
        "model": model,
        "timeout_seconds": timeout,
        "total_elapsed_seconds": round(
            time.monotonic() - started,
            2,
        ),
    })

    if metadata is not None:

        result["historical_commit"] = (
            metadata["historical_commit"]
        )

        result["run_dir"] = str(run_dir)

        result["summary_path"] = str(
            run_dir / "summary.json"
        )

        write_json(
            run_dir / "summary.json",
            result,
        )

        retention_started = time.monotonic()

        retention_result = {
            "policy": retention,
            "status": "preserved",
            "removed": [],
        }

        eligible_statuses = {
            "success",
            "target_smell_persisted",
            "refactoring_failed",
        }

        if retention == "full":

            retention_result["reason"] = "Full retention requested."

        elif result["status"] not in eligible_statuses:

            retention_result["reason"] = (
                "Snapshots preserved for failure investigation."
            )

        else:

            try:

                setup = json.loads(
                    (run_dir / "evaluation/setup.json")
                    .read_text()
                )

                cleanup = cleanup_snapshots(
                    metadata,
                    setup,
                    dry_run=False,
                )

                retention_result.update(cleanup)

                retention_result["status"] = (
                    "cleaned"
                )

            except Exception as exc:

                retention_result["status"] = "cleanup_failed"

                retention_result["reason"] = (
                    f"{type(exc).__name__}: {exc}"
                )

                (run_dir / "retention_error.log").write_text(
                    traceback.format_exc()
                )

        retention_result["elapsed_seconds"] = round(
            time.monotonic() - retention_started,
            2,
        )

        result["retention"] = retention_result

        write_json(
            run_dir / "summary.json",
            result,
        )

    else:

        from datetime import datetime, timezone
        from uuid import uuid4

        failure_id = (
            datetime.now(timezone.utc)
            .strftime("%Y%m%d_%H%M%S_%f")
            + "_" + uuid4().hex[:8]
        )

        failure_dir = (
            output_root.resolve()
            / "_failures"
            / failure_id
        )

        failure_dir.mkdir(
            parents=True,
            exist_ok=False,
        )

        result["requested_commit"] = commit
        result["run_dir"] = str(failure_dir)
        result["summary_path"] = str(
            failure_dir / "summary.json"
        )

        write_json(
            failure_dir / "summary.json",
            result,
        )

    return result


def main() -> int:

    parser = argparse.ArgumentParser(
        description="Coding Agent Refactoring (CAR)"
    )

    parser.add_argument(
        "--benchmark-root",
        type=Path,
        default=DEFAULT_BENCHMARK_ROOT,
    )

    parser.add_argument(
        "--project",
        "--repo",
        dest="project",
        required=True,
    )

    parser.add_argument("--commit", required=True)

    parser.add_argument(
        "--smell",
        required=True,
        type=str.upper,
        choices=sorted(SMELLS),
    )

    parser.add_argument("--target", required=True)

    parser.add_argument(
        "--agent",
        default="codex",
        choices=sorted(AGENTS),
    )

    parser.add_argument("--model", default=None)

    parser.add_argument(
        "--timeout",
        type=int,
        default=None,
        help="Agent timeout in seconds.",
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "experiments",
    )

    parser.add_argument(
        "--retention",
        choices=["artifacts", "full"],
        default="artifacts",
        help="Snapshot retention policy.",
    )

    args = parser.parse_args()

    if args.timeout is not None and args.timeout <= 0:
        parser.error("--timeout must be positive.")

    if not args.target.strip():
        parser.error("--target cannot be empty.")

    result = run_experiment(
        benchmark_root=args.benchmark_root,
        project=args.project,
        commit=args.commit,
        smell=args.smell,
        target_name=args.target,
        agent=args.agent,
        output_root=args.output,
        model=args.model,
        timeout=args.timeout,
        retention=args.retention,
    )

    print("\n========== CAR RESULT ==========")

    print(json.dumps(result, indent=2))

    if result["status"] == "success":
        return 0

    if result["status"] in {
        "refactoring_failed",
        "target_smell_persisted",
        "agent_timeout",
    }:
        return 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())

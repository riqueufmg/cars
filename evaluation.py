from __future__ import annotations

import json
import shutil

from tools.runtime_environment import copy_runtime_environment
import subprocess

from pathlib import Path

from environment import git, export_repository
from tools.json_utils import write_json


def prepare_evaluation(metadata: dict) -> dict:

    run_dir = Path(metadata["run_dir"]).resolve()
    workspace = Path(metadata["workspace"]).resolve()

    source_repository = Path(
        metadata["source_repository"]
    ).resolve()

    historical_commit = metadata["historical_commit"]

    evaluation_dir = run_dir / "evaluation"

    before_repo = evaluation_dir / "before/repository"
    after_repo = evaluation_dir / "after/repository"

    # Validate the agent output.

    head = git(workspace, "rev-parse", "HEAD")

    if head != historical_commit:
        raise RuntimeError(
            "Agent changed the historical HEAD."
        )

    if evaluation_dir.exists():
        raise RuntimeError(
            "Evaluation directory already exists."
        )

    evaluation_dir.mkdir()

    # Create independent historical snapshots.

    print("Preparing baseline snapshot...")

    export_repository(
        source_repository,
        historical_commit,
        before_repo,
    )

    print("Preparing refactored snapshot...")

    export_repository(
        source_repository,
        historical_commit,
        after_repo,
    )

    # Export tracked modifications.

    patch = subprocess.run(
        [
            "git", "-C", str(workspace),
            "diff",
            "--binary",
            "--full-index",
            "--no-ext-diff",
            "--no-textconv",
            "HEAD",
            "--",
        ],
        check=True,
        capture_output=True,
    ).stdout

    patch_path = evaluation_dir / "tracked_changes.patch"
    patch_path.write_bytes(patch)

    if patch:

        print("Applying tracked modifications...")

        subprocess.run(
            [
                "git", "-C", str(after_repo),
                "apply", "--binary",
                str(patch_path),
            ],
            check=True,
        )

    # Include new, non-ignored files.

    raw_paths = subprocess.run(
        [
            "git", "-C", str(workspace),
            "ls-files",
            "--others",
            "--exclude-standard",
            "-z",
        ],
        check=True,
        capture_output=True,
    ).stdout

    new_files = []

    for raw_path in raw_paths.split(b"\0"):

        if not raw_path:
            continue

        relative = Path(raw_path.decode("utf-8"))

        if (
            relative.is_absolute()
            or ".." in relative.parts
            or ".git" in relative.parts
        ):
            raise RuntimeError(
                f"Invalid new file path: {relative}"
            )

        source = workspace / relative
        destination = after_repo / relative

        if source.is_symlink() or not source.is_file():
            raise RuntimeError(
                f"Unsupported new file: {relative}"
            )

        if not source.resolve().is_relative_to(workspace):
            raise RuntimeError(
                f"File outside workspace: {relative}"
            )

        if not destination.resolve().is_relative_to(after_repo):
            raise RuntimeError(
                f"Destination outside snapshot: {relative}"
            )

        if destination.exists() or destination.is_symlink():
            raise RuntimeError(
                f"Destination already exists: {relative}"
            )

        destination.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        shutil.copy2(source, destination)

        new_files.append(str(relative))

    # Stage modifications only in the evaluation copy.
    # This includes newly created files in the complete diff.

    git(after_repo, "add", "-A")

    diff_path = evaluation_dir / "changes.diff"

    complete_diff = subprocess.run(
        [
            "git", "-C", str(after_repo),
            "diff", "--cached",
            "--binary",
            "--full-index",
            "--no-ext-diff",
            "--no-textconv",
            "HEAD",
        ],
        check=True,
        capture_output=True,
    ).stdout

    diff_path.write_bytes(complete_diff)

    before_tree = git(before_repo, "rev-parse", "HEAD^{tree}")
    after_tree = git(after_repo, "write-tree")

    if before_tree != metadata["source_tree"]:
        raise RuntimeError(
            "Baseline tree mismatch."
        )

    setup = {
        "project": metadata["project"],
        "historical_commit": historical_commit,
        "evaluation_dir": str(evaluation_dir),
        "before_repository": str(before_repo),
        "after_repository": str(after_repo),
        "agent_workspace": str(workspace),
        "before_tree": before_tree,
        "after_tree": after_tree,
        "has_changes": before_tree != after_tree,
        "new_files": sorted(new_files),
        "new_files_count": len(new_files),
        "diff_path": str(diff_path),
        "diff_stat": git(
            after_repo,
            "diff", "--cached", "--stat", "HEAD",
        ),
        "changed_files": git(
            after_repo,
            "diff", "--cached", "--name-status", "HEAD",
        ),
        "before_clean": not bool(
            git(before_repo, "status", "--porcelain")
        ),
        "head_after": git(
            after_repo, "rev-parse", "HEAD"
        ),
    }

    write_json(
        evaluation_dir / "setup.json",
        setup,
    )

    print(json.dumps(setup, indent=2))

    return setup


def evaluate_build(
    metadata: dict,
    setup: dict,
    label: str = "after",
) -> dict:

    from environment import run_build
    from tools.test_reports import export_test_reports

    if label not in {"before", "after"}:
        raise ValueError(f"Invalid build label: {label}")

    if label == "before":

        evaluation_root = Path(
            setup["evaluation_dir"]
        ).resolve()

        setup = {
            **setup,
            "evaluation_dir": str(
                evaluation_root / "before"
            ),
            "after_repository": setup["before_repository"],
            "after_tree": setup["before_tree"],
        }

    evaluation_dir = Path(
        setup["evaluation_dir"]
    ).resolve()

    after_repo = Path(
        setup["after_repository"]
    ).resolve()

    source_environment = Path(
        metadata["source_environment"]
    ).resolve()

    build_dir = evaluation_dir / "build"
    build_dir.mkdir(exist_ok=False)

    fresh_environment = build_dir / "environment"

    # Verify the candidate snapshot.

    if git(after_repo, "write-tree") != setup["after_tree"]:
        raise RuntimeError(
            "Unexpected candidate index changes."
        )

    if git(after_repo, "diff", "--name-only"):
        raise RuntimeError(
            "Unexpected unstaged changes."
        )

    if git(
        after_repo,
        "ls-files", "--others", "--exclude-standard"
    ):
        raise RuntimeError(
            "Unexpected untracked files."
        )

    if (
        git(after_repo, "rev-parse", "HEAD")
        != metadata["historical_commit"]
    ):
        raise RuntimeError(
            "Historical HEAD mismatch."
        )

    # Recreate the environment from trusted artifacts.

    print("Preparing independent Maven environment...")

    copy_runtime_environment(
        source_environment,
        fresh_environment,
    )

    # Reuse the original offline build implementation.

    build_metadata = {
        **metadata,
        "workspace": str(after_repo),
        "environment": str(fresh_environment),
        "run_dir": str(build_dir),
    }

    result = run_build(
        metadata=build_metadata,
        log_name="build.log",
    )

    # Preserve test reports before snapshot cleanup.

    reports_dir = build_dir / "test-reports"

    reports = export_test_reports(
        after_repo,
        reports_dir,
    )

    result["test_reports"] = {
        **reports,
        "directory": str(reports_dir),
        "exported": True,
    }

    print(
        f"Test reports preserved: "
        f"{reports['report_count']}"
    )

    # Verify that the build did not change source files.

    result["staged_tree_preserved"] = (
        git(after_repo, "write-tree")
        == setup["after_tree"]
    )

    result["unstaged_changes"] = git(
        after_repo,
        "diff", "--name-only",
    )

    result["untracked_files"] = git(
        after_repo,
        "ls-files", "--others", "--exclude-standard",
    )

    result["source_preserved"] = (
        result["staged_tree_preserved"]
        and not result["unstaged_changes"]
        and not result["untracked_files"]
    )

    result["ok"] = (
        result["ok"]
        and result["source_preserved"]
    )

    result["independent"] = True
    result["fresh_maven_environment"] = True

    write_json(
        build_dir / "build_result.json",
        result,
    )

    print(json.dumps(result, indent=2))

    return result


def evaluate_designite(
    setup: dict,
    timeout: int = 900,
) -> dict:

    import csv
    from tools.csv_utils import dict_reader
    import time

    from tools.subprocess_utils import run_command

    root = Path(__file__).resolve().parent

    evaluation_dir = Path(
        setup["evaluation_dir"]
    ).resolve()

    analysis_root = evaluation_dir / "designite"
    analysis_root.mkdir(exist_ok=False)

    designite_dir = root / "tools/bin/designite"

    from tools.toolchains import get_analysis_java

    analysis_java = get_analysis_java()

    dns_file = Path("/etc/resolv.conf").resolve(
        strict=True
    )

    results = {}

    for label in ["before", "after"]:

        repository = Path(
            setup[f"{label}_repository"]
        ).resolve()

        # Verify snapshot integrity.

        expected_tree = setup[f"{label}_tree"]

        if git(repository, "write-tree") != expected_tree:
            raise RuntimeError(
                f"Unexpected tree changes: {label}"
            )

        if git(repository, "diff", "--name-only"):
            raise RuntimeError(
                f"Unexpected unstaged changes: {label}"
            )

        if git(
            repository,
            "ls-files",
            "--others",
            "--exclude-standard",
        ):
            raise RuntimeError(
                f"Unexpected untracked files: {label}"
            )

        output_dir = analysis_root / label
        output_dir.mkdir()

        log_path = analysis_root / f"{label}.log"

        command = [
            "bwrap",
            "--unshare-user",
            "--unshare-pid",
            "--unshare-ipc",
            "--die-with-parent",
            "--new-session",

            "--ro-bind", "/usr", "/usr",
            "--ro-bind", "/bin", "/bin",
            "--ro-bind", "/lib", "/lib",
            "--ro-bind-try", "/lib64", "/lib64",
            "--ro-bind", "/etc", "/etc",

            "--proc", "/proc",
            "--dev", "/dev",

            "--tmpfs", "/tmp",
            "--tmpfs", "/run",

            "--ro-bind",
            str(dns_file),
            str(dns_file),

            "--dir", "/home/car",
            "--clearenv",
            "--setenv", "HOME", "/home/car",
            "--setenv", "PATH", "/usr/bin:/bin",
            "--setenv", "LC_ALL", "C.UTF-8",

            "--ro-bind",
            str(analysis_java),
            "/opt/java",

            "--ro-bind",
            str(designite_dir),
            "/opt/designite",

            "--ro-bind",
            str(repository),
            "/workspace",

            "--bind",
            str(output_dir),
            "/output",

            "--chdir", "/opt/designite",

            "/opt/java/bin/java",
            "-jar", "DesigniteJava.jar",
            "-i", "/workspace",
            "-o", "/output",
        ]

        print(f"Executing DesigniteJava: {label}")

        start = time.monotonic()

        return_code, output = run_command(
            command=command,
            cwd=evaluation_dir,
            timeout=timeout,
        )

        elapsed = round(
            time.monotonic() - start, 2
        )

        log_path.write_text(
            output,
            encoding="utf-8",
            errors="replace",
        )

        required_files = [
            "ArchitectureSmells.csv",
            "DesignSmells.csv",
            "TypeMetrics.csv",
            "MethodMetrics.csv",
        ]

        csv_counts = {}
        missing_files = []
        invalid_files = []

        for filename in required_files:

            path = output_dir / filename

            if not path.is_file():
                missing_files.append(filename)
                continue

            try:
                with path.open(
                    encoding="utf-8-sig",
                    newline="",
                ) as f:

                    reader = dict_reader(f)

                    if not reader.fieldnames:
                        invalid_files.append(filename)
                        continue

                    csv_counts[filename] = sum(
                        1 for _ in reader
                    )

            except (OSError, UnicodeError, csv.Error) as exc:
                print(
                    f"Invalid CSV {path}: "
                    f"{type(exc).__name__}: {exc}",
                    flush=True,
                )
                invalid_files.append(filename)

        license_failed = any(
            message in output.lower()
            for message in [
                "ioexception while validating license",
                "detailed results are disabled",
            ]
        )

        metrics_available = (
            csv_counts.get("TypeMetrics.csv", 0) > 0
            and
            csv_counts.get("MethodMetrics.csv", 0) > 0
        )

        analysis_completed = (
            "Done." in output
        )

        result = {
            "ok": (
                return_code == 0
                and not license_failed
                and not missing_files
                and not invalid_files
                and metrics_available
                and analysis_completed
            ),
            "label": label,
            "return_code": return_code,
            "elapsed_seconds": elapsed,
            "timeout_seconds": timeout,
            "license_failed": license_failed,
            "analysis_completed": analysis_completed,
            "missing_files": missing_files,
            "invalid_files": invalid_files,
            "csv_counts": csv_counts,
            "inheritance_warnings": output.count(
                "Inheritance depth analysis step skipped"
            ),
            "repository": str(repository),
            "output_dir": str(output_dir),
            "log_path": str(log_path),
            "command": command,
        }

        results[label] = result

        write_json(
            analysis_root / f"{label}.json",
            result,
        )

        print(json.dumps(result, indent=2))

    summary = {
        "ok": (
            results["before"]["ok"]
            and results["after"]["ok"]
        ),
        "independent": True,
        "before": results["before"],
        "after": results["after"],
    }

    write_json(
        analysis_root / "summary.json",
        summary,
    )

    return summary


def evaluate_smells(
    setup: dict,
    smell: str,
    target_name: str,
) -> dict:

    from collections import Counter

    from agents import SMELLS

    from tools.analysis_utils import (
        load_designite_smells,
        compare_smells,
    )

    smell = smell.strip().upper()
    target_name = target_name.strip()

    if smell not in SMELLS:
        raise ValueError(f"Unsupported smell: {smell}")

    smell_name, target_type = SMELLS[smell]

    target_level = (
        "design"
        if target_type == "class"
        else "architecture"
    )

    evaluation_dir = Path(
        setup["evaluation_dir"]
    ).resolve()

    designite_root = evaluation_dir / "designite"

    analysis_summary = json.loads(
        (designite_root / "summary.json").read_text()
    )

    if not analysis_summary["ok"]:
        raise RuntimeError(
            "Independent Designite analysis failed."
        )

    output_dir = evaluation_dir / "smells"
    output_dir.mkdir(exist_ok=False)

    # Reuse the MaRS smell comparison methodology.

    before = load_designite_smells(
        designite_root / "before"
    )

    after = load_designite_smells(
        designite_root / "after"
    )

    # Validate the imported CSV records.

    for label, records in [
        ("before", before),
        ("after", after),
    ]:

        counts = analysis_summary[label]["csv_counts"]

        expected = (
            counts["ArchitectureSmells.csv"]
            + counts["DesignSmells.csv"]
        )

        if len(records) != expected:
            raise RuntimeError(
                f"Unexpected smell record count: {label}. "
                f"Expected={expected}, loaded={len(records)}"
            )

        for item in records:
            if not item["entity"] or not item["smell"]:
                raise RuntimeError(
                    f"Invalid smell record: {label}"
                )

    diff = compare_smells(before, after)

    removed = diff["removed"]
    added = diff["added"]
    persisted = diff["persisted"]

    # Identify the exact target smell.

    def is_target(item):

        return (
            item["level"] == target_level
            and item["smell"].casefold()
                == smell_name.casefold()
            and item["entity"] == target_name
        )

    target_before = any(
        is_target(item) for item in before
    )

    target_after = any(
        is_target(item) for item in after
    )

    target_removed = (
        target_before and not target_after
    )

    # Record possible duplicate smell identities.

    before_keys = Counter(
        item["key"] for item in before
    )

    after_keys = Counter(
        item["key"] for item in after
    )

    duplicates_before = {
        key: count
        for key, count in before_keys.items()
        if count > 1
    }

    duplicates_after = {
        key: count
        for key, count in after_keys.items()
        if count > 1
    }

    def distribution(items):

        return dict(sorted(Counter(
            item["smell"] for item in items
        ).items()))

    # Export artifacts.

    write_json(
        output_dir / "smells.before.json",
        before,
    )

    write_json(
        output_dir / "smells.after.json",
        after,
    )

    write_json(
        output_dir / "smells.diff.json",
        diff,
    )

    write_json(
        output_dir / "smells.removed.json",
        removed,
    )

    write_json(
        output_dir / "smells.added.json",
        added,
    )

    write_json(
        output_dir / "smells.duplicates.json",
        {
            "before": duplicates_before,
            "after": duplicates_after,
        },
    )

    result = {
        "ok": target_before,
        "independent": True,
        "target": {
            "smell": smell,
            "smell_name": smell_name,
            "entity": target_name,
            "level": target_level,
            "present_before": target_before,
            "present_after": target_after,
            "removed": target_removed,
        },
        "raw_counts": {
            "before": len(before),
            "after": len(after),
            "delta": len(after) - len(before),
        },
        "unique_counts": {
            "before": len(before_keys),
            "after": len(after_keys),
            "delta": len(after_keys) - len(before_keys),
        },
        "duplicates": {
            "before": len(before) - len(before_keys),
            "after": len(after) - len(after_keys),
        },
        "removed_count": len(removed),
        "added_count": len(added),
        "persisted_count": len(persisted),
        "net_delta": len(added) - len(removed),
        "removed_by_type": distribution(removed),
        "added_by_type": distribution(added),
        "output_dir": str(output_dir),
    }

    # Verify the consistency of the unique-key comparison.

    if (
        result["unique_counts"]["delta"]
        != result["net_delta"]
    ):
        raise RuntimeError(
            "Inconsistent smell comparison."
        )

    write_json(
        output_dir / "summary.json",
        result,
    )

    return result


def evaluate_metrics(
    setup: dict,
    smell: str,
    target_name: str,
) -> dict:

    import csv
    from tools.csv_utils import dict_reader
    import math

    from agents import SMELLS
    from tools.analysis_utils import compare_target_metrics

    smell = smell.strip().upper()
    target_name = target_name.strip()

    if smell not in SMELLS:
        raise ValueError(f"Unsupported smell: {smell}")

    _, target_type = SMELLS[smell]

    evaluation_dir = Path(
        setup["evaluation_dir"]
    ).resolve()

    designite_root = evaluation_dir / "designite"

    analysis_summary = json.loads(
        (designite_root / "summary.json").read_text()
    )

    if not analysis_summary["ok"]:
        raise RuntimeError(
            "Independent Designite analysis failed."
        )

    output_dir = evaluation_dir / "metrics"
    output_dir.mkdir(exist_ok=False)

    def load_metrics(label):

        directory = designite_root / label

        if target_type == "package":

            from tools.package_metrics import load_package_metrics

            return load_package_metrics(
                directory,
                target_name,
            )

        filename = (
            "TypeMetrics.csv"
            if target_type == "class"
            else "PackageMetrics.csv"
        )

        path = directory / filename

        if not path.is_file():
            return {
                "found": False,
                "source": filename,
                "reason": "metrics_file_unavailable",
                "row": {},
                "numeric": {},
            }

        with path.open(
            encoding="utf-8-sig",
            newline="",
        ) as f:

            rows = list(dict_reader(f))

        matches = []

        for row in rows:

            package = (
                row.get("Package") or ""
            ).strip()

            if target_type == "class":

                class_name = (
                    row.get("Class") or ""
                ).strip()

                if not class_name:
                    continue

                if (
                    package
                    and package != "(default package)"
                    and not class_name.startswith(package + ".")
                ):
                    entity = f"{package}.{class_name}"
                else:
                    entity = class_name

            else:
                entity = package

            if entity == target_name:
                matches.append(row)

        if len(matches) != 1:

            return {
                "found": False,
                "source": filename,
                "reason": (
                    "target_not_found"
                    if not matches
                    else "ambiguous_target"
                ),
                "matches": len(matches),
                "row": {},
                "numeric": {},
            }

        row = matches[0]
        numeric = {}

        excluded = {
            "Project",
            "Package",
            "Class",
            "File",
            "Line no",
        }

        for key, value in row.items():

            if key in excluded or value is None:
                continue

            try:
                number = float(
                    value.strip().replace(",", ".")
                )
            except (ValueError, AttributeError):
                continue

            if not math.isfinite(number):
                continue

            numeric[key] = (
                int(number)
                if number.is_integer()
                else number
            )

        return {
            "found": True,
            "source": filename,
            "matches": 1,
            "row": row,
            "numeric": numeric,
        }

    before = load_metrics("before")
    after = load_metrics("after")

    comparable = (
        before["found"] and after["found"]
    )

    comparison = (
        compare_target_metrics(before, after)
        if comparable
        else {}
    )

    delta = {}

    for metric, values in comparison.items():

        old, new = values

        delta[metric] = {
            "before": old,
            "after": new,
            "absolute_delta": (
                new - old
                if old is not None and new is not None
                else None
            ),
            "relative_delta_percent": (
                round((new - old) / old * 100, 4)
                if old is not None
                and new is not None
                and old != 0
                else None
            ),
        }

    write_json(
        output_dir / "metrics.before.json",
        before,
    )

    write_json(
        output_dir / "metrics.after.json",
        after,
    )

    write_json(
        output_dir / "metrics.diff.json",
        comparison,
    )

    write_json(
        output_dir / "metrics.delta.json",
        delta,
    )

    result = {
        "ok": comparable,
        "independent": True,
        "target_name": target_name,
        "target_type": target_type,
        "found_before": before["found"],
        "found_after": after["found"],
        "metrics_comparable": comparable,
        "metrics_count": len(delta),
        "before_reason": before.get("reason"),
        "after_reason": after.get("reason"),
        "output_dir": str(output_dir),
    }

    write_json(
        output_dir / "summary.json",
        result,
    )

    return result


def evaluate_refactorings(
    setup: dict,
    timeout: int = 900,
) -> dict:

    from tools.refactoringminer_utils import (
        run_refactoringminer,
    )

    root = Path(__file__).resolve().parent

    evaluation_dir = Path(
        setup["evaluation_dir"]
    ).resolve()

    repository = Path(
        setup["after_repository"]
    ).resolve()

    historical_commit = setup["historical_commit"]

    output_dir = evaluation_dir / "refactorings"

    if output_dir.exists():
        raise RuntimeError(
            "Refactoring evaluation already exists."
        )

    build_result = json.loads(
        (
            evaluation_dir
            / "build/build_result.json"
        ).read_text()
    )

    if not build_result["ok"]:
        raise RuntimeError(
            "Independent build validation failed."
        )

    # Validate the final candidate tree.

    if git(repository, "write-tree") != setup["after_tree"]:
        raise RuntimeError(
            "Unexpected candidate tree."
        )

    if git(repository, "diff", "--name-only"):
        raise RuntimeError(
            "Unexpected unstaged changes."
        )

    if git(
        repository,
        "ls-files",
        "--others",
        "--exclude-standard",
    ):
        raise RuntimeError(
            "Unexpected untracked files."
        )

    if git(repository, "rev-parse", "HEAD") != historical_commit:
        raise RuntimeError(
            "Historical HEAD mismatch."
        )

    # Locate RefactoringMiner and Java.

    binary = (
        root
        / "tools/bin/RefactoringMiner-3.0.7"
        / "bin/RefactoringMiner"
    )

    if not binary.is_file():
        raise RuntimeError(
            f"RefactoringMiner not found: {binary}"
        )

    from tools.toolchains import get_analysis_java

    java_home = get_analysis_java()

    output_dir.mkdir()

    # Create the synthetic commit only in the
    # independent evaluation repository.

    if setup["has_changes"]:

        print("Creating synthetic refactoring commit...")

        git(
            repository,
            "commit",
            "-m",
            "CAR automated refactoring",
        )

    after_commit = git(
        repository,
        "rev-parse",
        "HEAD",
    )

    final_tree = git(
        repository,
        "rev-parse",
        "HEAD^{tree}",
    )

    if final_tree != setup["after_tree"]:
        raise RuntimeError(
            "Synthetic commit tree mismatch."
        )

    if setup["has_changes"]:

        parent = git(
            repository,
            "rev-parse",
            "HEAD^",
        )

        if parent != historical_commit:
            raise RuntimeError(
                "Unexpected synthetic commit parent."
            )

    commits = {
        "before_commit": historical_commit,
        "after_commit": after_commit,
        "before_tree": setup["before_tree"],
        "after_tree": final_tree,
        "synthetic_commit": setup["has_changes"],
        "repository": str(repository),
    }

    write_json(
        output_dir / "commits.json",
        commits,
    )

    print(json.dumps(commits, indent=2))

    # RefactoringMiner requires a clone URL when
    # generating commit metadata.
    # Use a synthetic remote exclusively in the
    # independent evaluation repository.

    if "origin" not in git(repository, "remote").splitlines():
        git(
            repository,
            "remote",
            "add",
            "origin",
            "https://example.invalid/car/repository.git",
        )

    print("Executing RefactoringMiner...")

    result = run_refactoringminer(
        refactoringminer_bin=binary,
        repo_path=repository,
        before_commit=historical_commit,
        after_commit=after_commit,
        output_dir=output_dir,
        timeout=timeout,
        java_home=java_home,
    )

    # A successful return code alone is insufficient.

    if setup["has_changes"]:

        json_path = output_dir / "refactorings.json"

        if not json_path.is_file():

            result["ok"] = False
            result["error"] = (
                "Missing RefactoringMiner JSON."
            )

        else:

            try:

                data = json.loads(
                    json_path.read_text(
                        encoding="utf-8"
                    )
                )

                entries = data.get("commits")

                if not isinstance(entries, list) or not entries:
                    raise ValueError(
                        "No analyzed commits in JSON."
                    )

                if any(
                    not isinstance(entry, dict)
                    or not isinstance(
                        entry.get("refactorings"), list
                    )
                    for entry in entries
                ):
                    raise ValueError(
                        "Invalid refactorings structure."
                    )

            except (ValueError, AttributeError) as exc:

                result["ok"] = False
                result["error"] = str(exc)

    result["independent"] = True
    result["before_commit"] = historical_commit
    result["after_commit"] = after_commit
    result["final_tree_preserved"] = (
        git(repository, "rev-parse", "HEAD^{tree}")
        == setup["after_tree"]
    )

    result["ok"] = (
        result["ok"]
        and result["final_tree_preserved"]
    )

    write_json(
        output_dir / "summary.json",
        result,
    )

    return result


def summarize_evaluation(
    metadata: dict,
    setup: dict,
) -> dict:

    from tools.json_utils import read_json

    run_dir = Path(metadata["run_dir"]).resolve()

    evaluation_dir = Path(
        setup["evaluation_dir"]
    ).resolve()

    agent = read_json(
        run_dir / "agent/result.json"
    )

    baseline_build = read_json(
        evaluation_dir / "before/build/build_result.json"
    )

    build = read_json(
        evaluation_dir / "build/build_result.json"
    )

    designite = read_json(
        evaluation_dir / "designite/summary.json"
    )

    smells = read_json(
        evaluation_dir / "smells/summary.json"
    )

    metrics = read_json(
        evaluation_dir / "metrics/summary.json"
    )

    metrics_delta = read_json(
        evaluation_dir / "metrics/metrics.delta.json"
    )

    refactorings = read_json(
        evaluation_dir / "refactorings/summary.json"
    )

    # Separate operational success from
    # refactoring effectiveness.

    checks = {
        "agent_completed": agent["status"] == "completed",
        "baseline_build_passed": baseline_build["ok"],
        "build_passed": build["ok"],
        "source_preserved": build["source_preserved"],
        "designite_before_passed": designite["before"]["ok"],
        "designite_after_passed": designite["after"]["ok"],
        "target_smell_present_before": (
            smells["target"]["present_before"]
        ),
        "metrics_comparable": metrics["metrics_comparable"],
        "target_preserved": (
            metrics["found_before"]
            and metrics["found_after"]
        ),
        "refactoringminer_passed": refactorings["ok"],
        "final_tree_preserved": (
            refactorings["final_tree_preserved"]
        ),
        "diff_available": Path(
            setup["diff_path"]
        ).is_file(),
    }

    optional_checks = {
        "metrics_comparable",
    }

    evaluation_valid = all(
        passed
        for name, passed in checks.items()
        if name not in optional_checks
    )

    target_removed = (
        smells["target"]["removed"]
        and checks["target_preserved"]
    )

    refactoring_success = (
        evaluation_valid
        and target_removed
        and setup["has_changes"]
    )

    if not evaluation_valid:
        status = "evaluation_failed"
    elif refactoring_success:
        status = "success"
    else:
        status = "target_smell_persisted"

    result = {
        "project": metadata["project"],
        "historical_commit": metadata["historical_commit"],
        "refactored_commit": refactorings["after_commit"],
        "agent": agent["agent"],
        "model": agent["model"],
        "smell": smells["target"]["smell"],
        "smell_name": smells["target"]["smell_name"],
        "target_name": smells["target"]["entity"],
        "status": status,
        "evaluation_valid": evaluation_valid,
        "refactoring_success": refactoring_success,

        "checks": checks,

        "agent_execution": {
            "status": agent["status"],
            "elapsed_seconds": agent["elapsed_seconds"],
            "timeout_seconds": agent["timeout_seconds"],
            "timed_out": agent["timed_out"],
            "network_access": agent["network_access"],
            "usage": agent["usage"],
        },

        "build": {
            "baseline_passed": baseline_build["ok"],
            "baseline_elapsed_seconds": (
                baseline_build["elapsed_seconds"]
            ),
            "passed": build["ok"],
            "elapsed_seconds": build["elapsed_seconds"],
            "offline": build["offline"],
            "source_preserved": build["source_preserved"],
            "fresh_maven_environment": (
                build["fresh_maven_environment"]
            ),
        },

        "smells": {
            "target_present_before": (
                smells["target"]["present_before"]
            ),
            "target_present_after": (
                smells["target"]["present_after"]
            ),
            "target_removed": target_removed,
            "removed_count": smells["removed_count"],
            "added_count": smells["added_count"],
            "persisted_count": smells["persisted_count"],
            "net_delta": smells["net_delta"],
            "raw_counts": smells["raw_counts"],
            "unique_counts": smells["unique_counts"],
            "duplicates": smells["duplicates"],
            "removed_by_type": smells["removed_by_type"],
            "added_by_type": smells["added_by_type"],
        },

        "metrics": metrics_delta,

        "refactorings": {
            "count": refactorings["refactorings_count"],
            "types": refactorings["types"],
        },

        "changes": {
            "has_changes": setup["has_changes"],
            "new_files_count": setup["new_files_count"],
            "new_files": setup["new_files"],
            "changed_files": setup["changed_files"],
            "diff_stat": setup["diff_stat"],
            "before_tree": setup["before_tree"],
            "after_tree": setup["after_tree"],
        },

        "analysis_warnings": {
            "inheritance_before": (
                designite["before"]["inheritance_warnings"]
            ),
            "inheritance_after": (
                designite["after"]["inheritance_warnings"]
            ),
        },

        "artifacts": {
            "agent_prompt": agent["prompt_path"],
            "agent_trace": agent["trace_path"],
            "agent_result": str(
                run_dir / "agent/result.json"
            ),
            "build_log": build["log_path"],
            "baseline_build_log": (
                baseline_build["log_path"]
            ),
            "designite_before": (
                designite["before"]["output_dir"]
            ),
            "designite_after": (
                designite["after"]["output_dir"]
            ),
            "smells_removed": str(
                evaluation_dir / "smells/smells.removed.json"
            ),
            "smells_added": str(
                evaluation_dir / "smells/smells.added.json"
            ),
            "smells_diff": str(
                evaluation_dir / "smells/smells.diff.json"
            ),
            "metrics_delta": str(
                evaluation_dir / "metrics/metrics.delta.json"
            ),
            "refactorings": refactorings["json_path"],
            "git_diff": setup["diff_path"],
        },
    }

    write_json(
        evaluation_dir / "summary.json",
        result,
    )

    return result


def run_evaluation(
    metadata: dict,
    smell: str,
    target_name: str,
) -> dict:

    run_dir = Path(metadata["run_dir"]).resolve()
    evaluation_dir = run_dir / "evaluation"

    completed_steps = []
    current_step = "prepare_evaluation"

    def execute_step(name, function, *args, **kwargs):

        nonlocal current_step

        current_step = name

        print(f"\n========== {name.upper()} ==========",
              flush=True)

        result = function(*args, **kwargs)

        completed_steps.append(name)

        return result

    def finish_early(status, reason, evaluation_valid=False):

        evaluation_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

        result = {
            "project": metadata["project"],
            "historical_commit": metadata["historical_commit"],
            "smell": smell,
            "target_name": target_name,
            "status": status,
            "evaluation_valid": evaluation_valid,
            "refactoring_success": False,
            "failed_step": current_step,
            "reason": reason,
            "completed_steps": completed_steps,
        }

        write_json(
            evaluation_dir / "summary.json",
            result,
        )

        return result

    # Do not overwrite an existing evaluation.

    if evaluation_dir.exists():
        raise RuntimeError(
            f"Evaluation already exists: {evaluation_dir}"
        )

    try:

        setup = execute_step(
            "prepare_evaluation",
            prepare_evaluation,
            metadata,
        )

        baseline = execute_step(
            "baseline_build",
            evaluate_build,
            metadata,
            setup,
            label="before",
        )

        if not baseline.get("source_preserved"):
            return finish_early(
                "evaluation_failed",
                "Baseline source integrity failure.",
            )

        if not baseline["ok"]:
            return finish_early(
                "evaluation_failed",
                "Baseline build or tests failed.",
            )

        build = execute_step(
            "refactored_build",
            evaluate_build,
            metadata,
            setup,
            label="after",
        )

        if not build.get("source_preserved"):
            return finish_early(
                "evaluation_failed",
                "Candidate source integrity failure.",
            )

        if not build["ok"]:
            return finish_early(
                "refactoring_failed",
                "Candidate build or tests failed.",
            )

        designite = execute_step(
            "designite",
            evaluate_designite,
            setup,
        )

        if not designite["ok"]:
            return finish_early(
                "evaluation_failed",
                "Independent Designite analysis failed.",
            )

        smells = execute_step(
            "smells",
            evaluate_smells,
            setup,
            smell,
            target_name,
        )

        if not smells["ok"]:
            return finish_early(
                "evaluation_failed",
                "Target smell missing from baseline.",
            )

        metrics = execute_step(
            "metrics",
            evaluate_metrics,
            setup,
            smell,
            target_name,
        )

        refactorings = execute_step(
            "refactoringminer",
            evaluate_refactorings,
            setup,
        )

        if not refactorings["ok"]:
            return finish_early(
                "evaluation_failed",
                "RefactoringMiner analysis failed.",
            )

        result = execute_step(
            "summarize_evaluation",
            summarize_evaluation,
            metadata,
            setup,
        )

        result["completed_steps"] = completed_steps

        write_json(
            evaluation_dir / "summary.json",
            result,
        )

        return result

    except Exception as exc:

        import traceback

        evaluation_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

        (evaluation_dir / "error.log").write_text(
            traceback.format_exc()
        )

        return finish_early(
            "evaluation_failed",
            f"{type(exc).__name__}: {exc}",
        )

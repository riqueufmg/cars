"""Verification and retention of experimental artifacts."""

import hashlib
import json
import subprocess

from pathlib import Path
from tempfile import TemporaryDirectory

from environment import export_repository, git


def verify_reconstruction(
    metadata: dict,
    setup: dict,
) -> dict:
    """Verify that the saved diff reconstructs the evaluated tree."""

    run_dir = Path(metadata["run_dir"]).resolve(strict=True)

    output = run_dir / "reconstruction.json"

    # Invalidate previous verification results before checking again.
    output.write_text(
        json.dumps({
            "ok": False,
            "reconstruction_verified": False,
            "status": "verification_pending_or_failed",
        }, indent=2) + "\n",
        encoding="utf-8",
    )

    source = Path(
        metadata["source_repository"]
    ).resolve(strict=True)

    diff = Path(
        setup["diff_path"]
    ).resolve(strict=True)

    commit = metadata["historical_commit"]

    if not diff.is_relative_to(run_dir):
        raise RuntimeError(
            "Diff is outside the experiment directory."
        )

    if setup["historical_commit"] != commit:
        raise RuntimeError(
            "Historical commit mismatch."
        )

    diff_hash = hashlib.sha256(
        diff.read_bytes()
    ).hexdigest()

    with TemporaryDirectory(
        prefix="reconstruction-",
        dir=run_dir,
    ) as temp:

        workspace = Path(temp) / "repository"

        export_repository(
            source,
            commit,
            workspace,
        )

        before_tree = git(
            workspace, "write-tree"
        )

        if before_tree != setup["before_tree"]:
            raise RuntimeError(
                "Baseline tree mismatch."
            )

        if diff.stat().st_size:

            for options in [
                ["--check", "--index"],
                ["--index"],
            ]:

                subprocess.run(
                    [
                        "git",
                        "-C", str(workspace),
                        "apply",
                        *options,
                        str(diff),
                    ],
                    check=True,
                )

        after_tree = git(
            workspace, "write-tree"
        )

        if after_tree != setup["after_tree"]:
            raise RuntimeError(
                "Refactored tree mismatch."
            )

        if git(workspace, "diff", "--name-only"):
            raise RuntimeError(
                "Unexpected unstaged changes."
            )

        if git(
            workspace,
            "ls-files",
            "--others",
            "--exclude-standard",
        ):
            raise RuntimeError(
                "Unexpected untracked files."
            )

        if git(
            workspace, "rev-parse", "HEAD"
        ) != commit:
            raise RuntimeError(
                "Unexpected HEAD change."
            )

    result = {
        "ok": True,
        "historical_commit": commit,
        "before_tree": before_tree,
        "after_tree": after_tree,
        "diff_sha256": diff_hash,
        "diff_bytes": diff.stat().st_size,
        "reconstruction_verified": True,
    }

    output = run_dir / "reconstruction.json"

    output.write_text(
        json.dumps(result, indent=2) + "\n",
        encoding="utf-8",
    )

    return result


SNAPSHOT_PATHS = (
    "workspace",
    "workspace_shallow",
    "environment",
    "evaluation/before/repository",
    "evaluation/before/build/environment",
    "evaluation/after/repository",
    "evaluation/build/environment",
)


def cleanup_snapshots(
    metadata: dict,
    setup: dict,
    *,
    dry_run: bool = True,
) -> dict:
    """Remove verified disposable snapshots, preserving artifacts."""

    import shutil

    run_dir = Path(
        metadata["run_dir"]
    ).resolve(strict=True)

    # Only operate on recognizable CAR experiment directories.

    environment_file = run_dir / "environment.json"
    setup_file = run_dir / "evaluation/setup.json"

    if not environment_file.is_file():
        raise RuntimeError("Missing environment.json.")

    if not setup_file.is_file():
        raise RuntimeError("Missing evaluation/setup.json.")

    saved_metadata = json.loads(
        environment_file.read_text()
    )

    saved_setup = json.loads(
        setup_file.read_text()
    )

    for key in (
        "historical_commit",
        "source_repository",
        "source_environment",
        "run_dir",
    ):
        if saved_metadata[key] != metadata[key]:
            raise RuntimeError(
                f"Environment metadata mismatch: {key}"
            )

    for key in (
        "historical_commit",
        "before_tree",
        "after_tree",
        "diff_path",
    ):
        if saved_setup[key] != setup[key]:
            raise RuntimeError(
                f"Evaluation metadata mismatch: {key}"
            )

    # Require a fresh reconstruction verification.

    verification = verify_reconstruction(
        metadata,
        setup,
    )

    if not verification["ok"]:
        raise RuntimeError(
            "Reconstruction verification failed."
        )

    source_paths = [
        Path(metadata[key]).resolve(strict=True)
        for key in (
            "source_repository",
            "source_environment",
        )
    ]

    # Require successful independent baseline validation.

    before_build = run_dir / (
        "evaluation/before/build/build_result.json"
    )

    after_build = run_dir / (
        "evaluation/build/build_result.json"
    )

    for label, build_file in (
        ("before", before_build),
        ("after", after_build),
    ):

        build = json.loads(build_file.read_text())

        if label == "before" and not build["ok"]:
            raise RuntimeError("Baseline build failed.")

        if not build.get("source_preserved"):
            raise RuntimeError(
                f"Source integrity not verified: {label}"
            )

        reports = build.get("test_reports", {})

        if not reports.get("exported"):
            raise RuntimeError(
                f"Test reports not exported: {label}"
            )

        reports_dir = build_file.parent / "test-reports"

        if reports_dir.is_symlink():
            raise RuntimeError("Invalid report directory.")

        manifest = json.loads(
            (reports_dir / "manifest.json").read_text()
        )

        if manifest["files"] != reports["files"]:
            raise RuntimeError(
                f"Report manifest mismatch: {label}"
            )

        if len(manifest["files"]) != reports["report_count"]:
            raise RuntimeError(
                f"Report count mismatch: {label}"
            )

        for relative in manifest["files"]:

            report = reports_dir / relative

            if (
                not report.is_file()
                or report.is_symlink()
                or not report.resolve().is_relative_to(
                    reports_dir.resolve()
                )
            ):
                raise RuntimeError(
                    f"Missing or invalid report: {report}"
                )

    # Verify the content of exported test reports against
    # the original reports before deleting snapshots.

    report_sources = {
        "before": (
            "evaluation/before/repository",
            "evaluation/before/build/test-reports",
        ),
        "after": (
            "evaluation/after/repository",
            "evaluation/build/test-reports",
        ),
    }

    for label, (repository_path, reports_path) in (
        report_sources.items()
    ):

        repository = run_dir / repository_path
        reports_dir = run_dir / reports_path

        manifest = json.loads(
            (reports_dir / "manifest.json").read_text()
        )

        for relative in manifest["files"]:

            original = repository / relative
            exported = reports_dir / relative

            if (
                not original.is_file()
                or original.is_symlink()
                or not original.resolve().is_relative_to(
                    repository.resolve()
                )
            ):
                raise RuntimeError(
                    f"Invalid original report: {original}"
                )

            original_hash = hashlib.sha256(
                original.read_bytes()
            ).hexdigest()

            exported_hash = hashlib.sha256(
                exported.read_bytes()
            ).hexdigest()

            if original_hash != exported_hash:
                raise RuntimeError(
                    f"Report content mismatch: {label}/{relative}"
                )

    # Validate all deletion targets before removing anything.

    targets = []

    for relative in SNAPSHOT_PATHS:

        target = run_dir / relative

        if target.is_symlink():
            raise RuntimeError(
                f"Snapshot is a symbolic link: {target}"
            )

        if not target.exists():
            continue

        resolved = target.resolve(strict=True)

        if resolved != target:
            raise RuntimeError(
                f"Unexpected snapshot resolution: {target}"
            )

        if not resolved.is_relative_to(run_dir):
            raise RuntimeError(
                f"Snapshot outside run directory: {target}"
            )

        if not resolved.is_dir():
            raise RuntimeError(
                f"Invalid snapshot directory: {target}"
            )

        for source in source_paths:

            if (
                resolved == source
                or resolved.is_relative_to(source)
                or source.is_relative_to(resolved)
            ):
                raise RuntimeError(
                    f"Snapshot overlaps RAVen: {target}"
                )

        targets.append(target)

    result = {
        "ok": False,
        "dry_run": dry_run,
        "reconstruction_verified": True,
        "planned_removals": [
            str(p.relative_to(run_dir))
            for p in targets
        ],
        "removed": [],
    }

    output = run_dir / "retention.json"

    def persist():
        output.write_text(
            json.dumps(result, indent=2) + "\n",
            encoding="utf-8",
        )

    persist()

    if not dry_run:

        for target in targets:

            shutil.rmtree(target)

            result["removed"].append(
                str(target.relative_to(run_dir))
            )

            persist()

    result["ok"] = True
    persist()

    return result

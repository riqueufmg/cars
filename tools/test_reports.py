"""Preserve Maven test reports outside disposable snapshots."""

import json
import shutil
from pathlib import Path


REPORT_DIRECTORIES = frozenset({
    "surefire-reports",
    "failsafe-reports",
})


def export_test_reports(
    workspace: Path,
    destination: Path,
) -> dict:

    workspace = workspace.resolve(strict=True)
    destination = destination.resolve()

    if (
        destination == workspace
        or destination.is_relative_to(workspace)
        or workspace.is_relative_to(destination)
    ):
        raise RuntimeError(
            "Test report destination overlaps the workspace."
        )

    destination.mkdir(parents=True, exist_ok=False)

    reports = []
    total_bytes = 0

    for directory in sorted(workspace.rglob("*")):

        if directory.name not in REPORT_DIRECTORIES:
            continue

        if directory.is_symlink():
            continue

        if not directory.is_dir():
            continue

        if not directory.resolve().is_relative_to(workspace):
            raise RuntimeError(
                f"External report directory: {directory}"
            )

        for source in sorted(directory.rglob("*")):

            if source.is_symlink():
                continue

            if not source.is_file():
                continue

            if not source.resolve().is_relative_to(workspace):
                raise RuntimeError(
                    f"External test report: {source}"
                )

            relative = source.relative_to(workspace)
            target = destination / relative

            target.parent.mkdir(
                parents=True,
                exist_ok=True,
            )

            shutil.copy2(source, target)

            reports.append(str(relative))
            total_bytes += target.stat().st_size

    result = {
        "report_count": len(reports),
        "total_bytes": total_bytes,
        "files": reports,
    }

    (destination / "manifest.json").write_text(
        json.dumps(result, indent=2) + "\n",
        encoding="utf-8",
    )

    return result

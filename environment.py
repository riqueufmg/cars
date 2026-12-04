from __future__ import annotations

import argparse
import json
import shutil

from tools.runtime_environment import (
    copy_runtime_environment,
    get_environment_mounts,
    validate_environment_symlinks,
)
import subprocess

from datetime import datetime
from pathlib import Path

from tools.sandbox_environment import get_sandbox_environment


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def find_commit_environment(
    repository_dir: Path,
    commit: str,
) -> Path:

    commits_dir = repository_dir / "commits"

    candidates = [
        path
        for path in commits_dir.iterdir()
        if path.is_dir()
        and commit.startswith(path.name)
        and (path / "reproduce.sh").is_file()
    ]

    if len(candidates) != 1:
        raise RuntimeError(
            f"Expected one environment for {commit}, "
            f"found {len(candidates)}."
        )

    return candidates[0].resolve()



def export_repository(
    source: Path,
    commit: str,
    workspace: Path,
) -> str:

    workspace.mkdir(parents=True, exist_ok=False)

    git(workspace, "init", "--template=")
    git(workspace, "config", "core.hooksPath", "/dev/null")
    git(workspace, "config", "core.autocrlf", "false")
    git(workspace, "config", "user.name", "CAR Benchmark")
    git(workspace, "config", "user.email", "benchmark@local")
    git(workspace, "config", "commit.gpgsign", "false")

    git(
        workspace,
        "fetch",
        "--no-tags",
        "--depth=1",
        source.resolve().as_uri(),
        commit,
    )

    git(workspace, "checkout", "--detach", "FETCH_HEAD")

    (workspace / ".git" / "FETCH_HEAD").unlink(
        missing_ok=True
    )

    head = git(workspace, "rev-parse", "HEAD")

    if head != commit:
        raise RuntimeError("Historical commit mismatch.")

    original_tree = git(
        source, "rev-parse", f"{commit}^{{tree}}"
    )

    workspace_tree = git(
        workspace, "rev-parse", "HEAD^{tree}"
    )

    if original_tree != workspace_tree:
        raise RuntimeError("Workspace tree mismatch.")

    if git(workspace, "rev-list", "--all", "--count") != "1":
        raise RuntimeError("Unexpected Git history.")

    if git(workspace, "remote"):
        raise RuntimeError("Unexpected Git remote.")

    if git(workspace, "status", "--porcelain"):
        raise RuntimeError("Workspace is not clean.")

    return head


def prepare_environment(
    benchmark_root: Path,
    project: str,
    commit: str,
    output_root: Path,
) -> dict:

    repository_dir = (
        benchmark_root / "repositories" / project
    ).resolve()

    source_repository = repository_dir / "repository"

    commit = git(
        source_repository,
        "rev-parse",
        "--verify",
        f"{commit}^{{commit}}",
    )

    source_environment = find_commit_environment(
        repository_dir,
        commit,
    )

    timestamp = datetime.now().strftime(
        "%Y%m%d_%H%M%S_%f"
    )

    run_dir = (
        output_root
        / project
        / commit[:12]
        / timestamp
    ).resolve()

    run_dir.mkdir(parents=True, exist_ok=False)

    workspace = run_dir / "workspace"
    environment = run_dir / "environment"

    print(f"Historical commit: {commit}")
    print(f"Run directory: {run_dir}")

    print("Exporting repository...")

    baseline_commit = export_repository(
        source_repository,
        commit,
        workspace,
    )

    print("Copying historical reproduction environment...")

    copy_runtime_environment(
        source_environment,
        environment,
    )

    metadata = {
        "project": project,
        "historical_commit": commit,
        "baseline_commit": baseline_commit,
        "source_tree": git(
            source_repository,
            "rev-parse",
            f"{commit}^{{tree}}",
        ),
        "workspace_tree": git(
            workspace,
            "rev-parse",
            "HEAD^{tree}",
        ),
        "workspace": str(workspace),
        "environment": str(environment),
        "run_dir": str(run_dir),
        "source_repository": str(source_repository),
        "source_environment": str(source_environment),
    }

    metadata_path = run_dir / "environment.json"

    metadata_path.write_text(
        json.dumps(metadata, indent=2) + "\n",
        encoding="utf-8",
    )

    print(json.dumps(metadata, indent=2))
    print("Environment prepared successfully.")

    return metadata



def run_build(
    metadata: dict,
    log_name: str = "build.log",
) -> dict:

    import time

    workspace = Path(metadata["workspace"]).resolve()
    environment = Path(metadata["environment"]).resolve()
    run_dir = Path(metadata["run_dir"]).resolve()

    source_environment = Path(
        metadata["source_environment"]
    ).resolve()

    benchmark_root = source_environment.parents[3]

    project = metadata["project"]
    commit_dir = source_environment.name

    virtual_root = "/benchmark"

    virtual_repo = (
        f"{virtual_root}/repositories/{project}/repository"
    )

    virtual_env = (
        f"{virtual_root}/repositories/{project}"
        f"/commits/{commit_dir}"
    )

    # The original script may checkout another commit.
    # Refuse to execute unless HEAD remains at historical C.
    head = git(workspace, "rev-parse", "HEAD")

    if head != metadata["historical_commit"]:
        raise RuntimeError(
            "HEAD changed. Refusing to execute reproduce.sh."
        )

    validate_environment_symlinks(environment)

    # Preserve DNS resolution when sharing the host network.

    resolv_conf = Path("/etc/resolv.conf").resolve(strict=True)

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
        str(resolv_conf),
        str(resolv_conf),
        "--clearenv",
        *get_sandbox_environment(),
        "--setenv", "PATH", "/usr/bin:/bin",
        "--setenv", "HOME", f"{virtual_env}/home",

        "--ro-bind",
        str(benchmark_root / "toolchains"),
        f"{virtual_root}/toolchains",

        "--bind",
        str(workspace),
        virtual_repo,

        *get_environment_mounts(
            environment,
            virtual_env,
        ),

        "--symlink",
        "/benchmark",
        str(benchmark_root),

        "--chdir",
        virtual_env,

        f"{virtual_env}/reproduce.sh",
    ]

    log_path = run_dir / log_name

    print(f"Executing historical build: {project}")
    print(f"Build log: {log_path}")

    start = time.monotonic()

    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.run(
            command,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=False,
        )

    elapsed = round(time.monotonic() - start, 2)

    result = {
        "ok": process.returncode == 0,
        "return_code": process.returncode,
        "elapsed_seconds": elapsed,
        "offline": True,
        "network_access": True,
        "network_mode": "shared",
        "sandbox": "bubblewrap",
        "log_path": str(log_path),
        "head_before": head,
        "head_after": git(
            workspace, "rev-parse", "HEAD"
        ),
    }

    if result["head_after"] != head:
        result["ok"] = False
        result["error"] = "Unexpected HEAD change."

    result_path = log_path.with_suffix(".json")

    result_path.write_text(
        json.dumps(result, indent=2) + "\\n",
        encoding="utf-8",
    )

    print(json.dumps(result, indent=2))

    return result


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--benchmark-root",
        type=Path,
        required=True,
    )

    parser.add_argument("--repo", required=True)
    parser.add_argument("--commit", required=True)

    parser.add_argument(
        "--output",
        type=Path,
        default=Path("experiments"),
    )

    args = parser.parse_args()

    prepare_environment(
        benchmark_root=args.benchmark_root,
        project=args.repo,
        commit=args.commit,
        output_root=args.output,
    )


if __name__ == "__main__":
    main()

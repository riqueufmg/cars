from __future__ import annotations

from pathlib import Path

from tools.sandbox_environment import get_sandbox_environment
from string import Template

from tools.runtime_environment import (
    get_environment_mounts,
    validate_environment_symlinks,
)


PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"

SMELLS = {
    "IM": ("Insufficient Modularization", "class"),
    "HM": ("Hub-like Modularization", "class"),
    "GC": ("God Component", "package"),
    "UD": ("Unstable Dependency", "package"),
}


def generate_prompt(
    smell: str,
    target_name: str,
) -> str:

    smell = smell.strip().upper()
    target_name = target_name.strip()

    if smell not in SMELLS:
        raise ValueError(f"Unsupported smell: {smell}")

    if not target_name:
        raise ValueError("Target name cannot be empty.")

    smell_name, target_type = SMELLS[smell]

    base_prompt = (
        PROMPTS_DIR / "base.md"
    ).read_text(encoding="utf-8")

    smell_context = (
        PROMPTS_DIR / f"{smell}.md"
    ).read_text(encoding="utf-8")

    return Template(base_prompt).substitute(
        smell=smell,
        smell_name=smell_name,
        target_type=target_type,
        target_name=target_name,
        smell_context=smell_context.strip(),
    )


def run_codex(
    metadata: dict,
    smell: str,
    target_name: str,
    *,
    model: str | None = None,
    timeout: int | None = None,
) -> dict:

    import fcntl
    import json
    import shutil
    import subprocess
    import time

    from environment import git

    root = Path(__file__).resolve().parent

    workspace = Path(metadata["workspace"]).resolve()
    environment = Path(metadata["environment"]).resolve()
    run_dir = Path(metadata["run_dir"]).resolve()

    source_environment = Path(
        metadata["source_environment"]
    ).resolve()

    benchmark_root = source_environment.parents[3]

    project = metadata["project"]
    historical_commit = metadata["historical_commit"]

    virtual_repo = (
        f"/benchmark/repositories/{project}/repository"
    )

    virtual_env = (
        f"/benchmark/repositories/{project}"
        f"/commits/{source_environment.name}"
    )

    # Validate historical baseline.

    head_before = git(workspace, "rev-parse", "HEAD")

    if head_before != historical_commit:
        raise RuntimeError("Historical HEAD mismatch.")

    if git(workspace, "status", "--porcelain"):
        raise RuntimeError("Workspace is not clean.")

    validate_environment_symlinks(environment)

    # Locate installed tools.

    codex_bin = shutil.which("codex")

    if not codex_bin:
        raise RuntimeError("Codex CLI not found.")


    codex_release = (
        Path(codex_bin).resolve().parents[1]
    )

    from tools.toolchains import get_analysis_java

    analysis_java = get_analysis_java()

    designite_dir = root / "tools/bin/designite"
    scripts_dir = root / "tools/scripts"

    auth_home = Path.home() / ".car-codex"

    if not (auth_home / "auth.json").is_file():
        raise RuntimeError(
            "Independent Codex authentication not found."
        )

    dns_file = Path("/etc/resolv.conf").resolve(
        strict=True
    )

    # Preserve artifacts outside the agent workspace.

    agent_dir = run_dir / "agent"
    agent_dir.mkdir(exist_ok=False)

    analysis_dir = run_dir / "agent_analysis"
    analysis_dir.mkdir(exist_ok=True)

    prompt_path = agent_dir / "prompt.md"
    trace_path = agent_dir / "trace.jsonl"
    stderr_path = agent_dir / "stderr.log"

    prompt = generate_prompt(smell, target_name)

    prompt += """

## TOOL COMMANDS

The source repository is available at /workspace.

Run the following command to compile and test the
project using its preserved offline environment:

    car-build

Run the following command to analyze the source code:

    car-designite

Each DesigniteJava execution creates a separate output
directory under /analysis.

Inspect the generated CSV files to evaluate smells
and metrics before and after your changes.

Do not search for, retrieve, or reuse historical
refactoring solutions, subsequent commits, or patches
related to the target smell.
"""

    prompt_path.write_text(
        prompt, encoding="utf-8"
    )

    # Configure the outer Bubblewrap sandbox.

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
        "--setenv", "CODEX_HOME", "/home/car/.codex",

        "--setenv", "PATH",
        "/opt/car/bin:/opt/codex/bin:/opt/java/bin:"
        "/usr/bin:/bin",

        *get_sandbox_environment(),

        "--setenv",
        "CAR_HISTORICAL_COMMIT",
        historical_commit,

        "--setenv",
        "CAR_REPRODUCE_SCRIPT",
        f"{virtual_env}/reproduce.sh",

        # Coding agent and analysis tools.

        "--ro-bind",
        str(codex_release),
        "/opt/codex",

        "--ro-bind",
        str(analysis_java),
        "/opt/java",

        "--ro-bind",
        str(designite_dir),
        "/opt/designite",

        "--ro-bind",
        str(scripts_dir),
        "/opt/car/bin",

        # Independent authentication.

        "--bind",
        str(auth_home),
        "/home/car/.codex",

        # Historical environment.

        "--ro-bind",
        str(benchmark_root / "toolchains"),
        "/benchmark/toolchains",

        "--bind",
        str(workspace),
        virtual_repo,

        "--symlink",
        virtual_repo,
        "/workspace",

        *get_environment_mounts(
            environment,
            virtual_env,
        ),

        "--bind",
        str(analysis_dir),
        "/analysis",

        "--symlink",
        "/benchmark",
        str(benchmark_root),

        "--chdir", "/workspace",

        # Single autonomous Codex execution.

        "/opt/codex/bin/codex",
        "-a", "never",
        "exec",
        "--ignore-rules",
        "--ephemeral",
        "--json",
    ]

    if model:
        command.extend(["--model", model])

    command.append(prompt)

    # Prevent simultaneous use of the independent
    # authentication directory by CAR executions.

    lock_path = auth_home / ".car.lock"

    return_code = None
    timed_out = False

    with lock_path.open("a") as lock:

        fcntl.flock(lock, fcntl.LOCK_EX)

        config_path = auth_home / "config.toml"

        shutil.copyfile(
            root / "configs/codex.toml",
            config_path,
        )

        config_path.chmod(0o600)

        start = time.monotonic()

        print(f"Executing Codex for {smell}: {target_name}")
        print(f"Trace: {trace_path}")

        with (
            trace_path.open("w", encoding="utf-8") as trace,
            stderr_path.open("w", encoding="utf-8") as stderr,
        ):
            import os
            import signal

            process = subprocess.Popen(
                command,
                stdout=trace,
                stderr=stderr,
                start_new_session=True,
            )

            try:
                return_code = process.wait(
                    timeout=timeout
                )

            except subprocess.TimeoutExpired:

                timed_out = True

                try:
                    os.killpg(
                        process.pid,
                        signal.SIGKILL,
                    )
                except ProcessLookupError:
                    pass

                return_code = process.wait()

            except BaseException:

                try:
                    os.killpg(
                        process.pid,
                        signal.SIGKILL,
                    )
                except ProcessLookupError:
                    pass

                process.wait()
                raise

        elapsed = round(time.monotonic() - start, 2)

    # Extract observable events from the native trace.

    thread_id = None
    usage = {}
    final_message = None
    turn_completed = False
    invalid_json_lines = 0

    with trace_path.open(encoding="utf-8") as trace:

        for line in trace:

            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                invalid_json_lines += 1
                continue

            event_type = event.get("type")

            if event_type == "thread.started":
                thread_id = event.get("thread_id")

            elif event_type == "turn.completed":
                turn_completed = True
                usage = event.get("usage", {})

            elif event_type == "item.completed":
                item = event.get("item", {})

                if item.get("type") == "agent_message":
                    final_message = item.get("text")

    if final_message:
        (agent_dir / "final_response.md").write_text(
            final_message + "\n",
            encoding="utf-8",
        )

    try:
        head_after = git(workspace, "rev-parse", "HEAD")
    except subprocess.CalledProcessError:
        head_after = None

    if timed_out:
        status = "timeout"
    elif head_after != head_before:
        status = "unexpected_head_change"
    elif return_code != 0:
        status = "agent_failed"
    elif not turn_completed:
        status = "incomplete_trace"
    else:
        status = "completed"

    result = {
        "agent": "codex",
        "model": model,
        "project": project,
        "smell": smell.strip().upper(),
        "target_name": target_name,
        "historical_commit": historical_commit,
        "head_before": head_before,
        "head_after": head_after,
        "status": status,
        "ok": status == "completed",
        "return_code": return_code,
        "timed_out": timed_out,
        "timeout_seconds": timeout,
        "elapsed_seconds": elapsed,
        "thread_id": thread_id,
        "usage": usage,
        "turn_completed": turn_completed,
        "invalid_json_lines": invalid_json_lines,
        "network_access": True,
        "prompt_path": str(prompt_path),
        "trace_path": str(trace_path),
        "stderr_path": str(stderr_path),
        "analysis_dir": str(analysis_dir),
        "workspace": str(workspace),
    }

    (agent_dir / "result.json").write_text(
        json.dumps(result, indent=2) + "\n",
        encoding="utf-8",
    )

    print(json.dumps(result, indent=2))

    return result

"""Generic preparation of historical reproduction environments."""

import shutil
from pathlib import Path


EXCLUDED_ENTRIES = frozenset({
    "AGENTS.md",
    "manifest.txt",
    "logs",
    "runtime-logs",
})


def should_exclude(name: str) -> bool:
    """Identify top-level metadata and experimental artifacts."""

    normalized = name.lower()

    return (
        name in EXCLUDED_ENTRIES
        or normalized.endswith(".log")
        or normalized == "mars-home"
        or normalized.startswith((
            "mars_",
            "build_mars",
            "planner_mars",
            "orchestrator_",
            "openrewrite_",
            "reproduce_mars",
            "designite_gc_check",
            "build_after_openrewrite",
        ))
    )


def validate_environment_symlinks(environment: Path) -> None:
    """Allow only relative symlinks resolving inside the environment."""

    root = environment.resolve(strict=True)

    for path in root.rglob("*"):

        if not path.is_symlink():
            continue

        target = path.readlink()

        if target.is_absolute():
            raise RuntimeError(
                f"Absolute symbolic link: {path} -> {target}"
            )

        resolved = path.resolve(strict=True)

        if not resolved.is_relative_to(root):
            raise RuntimeError(
                f"External symbolic link: {path} -> {target}"
            )


def copy_runtime_environment(
    source: Path,
    destination: Path,
) -> dict:
    """Copy reproduction resources without modifying the source."""

    source = source.resolve(strict=True)
    destination = destination.resolve()

    if (
        destination == source
        or destination.is_relative_to(source)
        or source.is_relative_to(destination)
    ):
        raise RuntimeError(
            "Source and destination environments overlap."
        )

    if not (source / "reproduce.sh").is_file():
        raise RuntimeError(
            f"Missing reproduce.sh: {source}"
        )

    destination.mkdir(parents=True, exist_ok=False)

    copied = []
    excluded = []

    for item in sorted(source.iterdir()):

        if should_exclude(item.name):
            excluded.append(item.name)
            continue

        target = destination / item.name

        if item.is_symlink():
            target.symlink_to(item.readlink())

        elif item.is_dir():
            shutil.copytree(
                item,
                target,
                symlinks=True,
            )

        elif item.is_file():
            shutil.copy2(item, target)

        else:
            raise RuntimeError(
                f"Unsupported environment resource: {item}"
            )

        copied.append(item.name)

    # Default HOME for the sandbox.
    (destination / "home").mkdir(exist_ok=True)

    validate_environment_symlinks(destination)

    return {
        "source": str(source),
        "destination": str(destination),
        "copied": copied,
        "excluded": excluded,
    }


def get_environment_mounts(
    environment: Path,
    virtual_env: str,
) -> list[str]:
    """Mount a complete isolated reproduction environment."""

    environment = environment.resolve(strict=True)

    validate_environment_symlinks(environment)

    for name in ("reproduce.sh", "settings.xml"):

        path = environment / name

        if not path.is_file() or path.is_symlink():
            raise RuntimeError(
                f"Invalid required resource: {path}"
            )

    return [
        "--bind",
        str(environment),
        virtual_env,

        "--ro-bind",
        str(environment / "reproduce.sh"),
        f"{virtual_env}/reproduce.sh",

        "--ro-bind",
        str(environment / "settings.xml"),
        f"{virtual_env}/settings.xml",
    ]

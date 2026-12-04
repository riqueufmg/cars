from pathlib import Path

import os
import re
import subprocess
import tomllib


ROOT = Path(__file__).resolve().parents[1]


def get_analysis_java() -> Path:

    config_path = ROOT / "configs/tools.toml"

    with config_path.open("rb") as f:
        config = tomllib.load(f)

    java_home = Path(
        config["java"]["home"]
    ).expanduser().resolve(strict=True)

    java_bin = java_home / "bin/java"

    if not java_bin.is_file():
        raise RuntimeError(
            f"Java executable not found: {java_bin}"
        )

    if not os.access(java_bin, os.X_OK):
        raise RuntimeError(
            f"Java executable is not executable: {java_bin}"
        )

    result = subprocess.run(
        [str(java_bin), "-version"],
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    )

    version = result.stdout + result.stderr

    match = re.search(
        r'version\s+"(\d+)',
        version,
    )

    if not match:
        raise RuntimeError(
            f"Unable to identify Java version: {version}"
        )

    major = int(match.group(1))

    if major < 22:
        raise RuntimeError(
            f"Analysis tools require Java 22 or newer. "
            f"Configured version: {major}"
        )

    return java_home

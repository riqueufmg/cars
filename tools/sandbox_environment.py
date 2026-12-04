"""Shared environment variables for sandboxed executions."""

import os
import pwd


def get_sandbox_environment() -> list[str]:
    """Return controlled, non-sensitive Bubblewrap environment variables."""

    username = pwd.getpwuid(os.getuid()).pw_name

    variables = {
        "USER": username,
        "LOGNAME": username,
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "SHELL": "/bin/bash",
    }

    arguments = []

    for name, value in variables.items():
        arguments.extend(["--setenv", name, value])

    return arguments

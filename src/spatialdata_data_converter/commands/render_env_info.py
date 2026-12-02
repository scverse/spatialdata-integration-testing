"""Describe the Python environment this script runs in, as JSON (used by `render-finalize`).

Runs inside the render env (not the pixi env of the pipeline), so it uses the standard library only.
Usage: python render_env_info.py <output.json>
"""

import json
import os
import platform
import shutil
import subprocess
import sys
from importlib import metadata


def _cpu() -> str:
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                if line.startswith("model name"):
                    return f"{line.split(':', 1)[1].strip()} ({os.cpu_count()} logical CPUs)"
    except OSError:
        pass
    return f"{platform.processor() or platform.machine()} ({os.cpu_count()} logical CPUs)"


def _gpu() -> str:
    if shutil.which("nvidia-smi"):
        result = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True)
        if result.returncode == 0 and result.stdout.strip():
            return "; ".join(result.stdout.strip().splitlines())
    return "none"


def _os() -> str:
    try:
        return platform.freedesktop_os_release().get("PRETTY_NAME", platform.platform())
    except OSError:
        return platform.platform()


def main(path: str) -> None:
    libc, libc_version = platform.libc_ver()
    info = {
        "python": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "prefix": sys.prefix,
        "os": _os(),
        "platform": f"{platform.system()} {platform.release()} {platform.machine()}"
        + (f", {libc} {libc_version}" if libc else ""),
        "cpu": _cpu(),
        "gpu": _gpu(),
        "distributions": [[d.metadata["Name"], d.version] for d in metadata.distributions() if d.metadata["Name"]],
    }
    with open(path, "w") as f:
        json.dump(info, f, indent=1)


if __name__ == "__main__":
    main(sys.argv[1])

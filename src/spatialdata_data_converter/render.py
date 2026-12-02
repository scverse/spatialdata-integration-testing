"""Render run: the test workflow with `render=True` keeps the executed docs notebooks, with their provenance.

A render run is a run of 0_orchestrator_test_workflow with the param `render` on. It checks out the libraries at their
latest release tags (unless the run's params say otherwise), installs ome_sdc from them as usual, skips the tests and
the zarr conversion, and runs the docs notebooks like the nightly does, except that each notebook task keeps its
executed copy in <RENDER_FOLDER>/<run>/executed/ (`run-docs-notebook --render-run <run>`). The last task,
`render-finalize`, turns those into the change to propose to the tutorials repository, laid out like that repository:

    <RENDER_FOLDER>/<run>/notebooks/examples/<notebook>.ipynb   normalized, with metadata["spatialdata_tutorials"]
    <RENDER_FOLDER>/<run>/render/environment.lock               the whole environment (Python packages)
    <RENDER_FOLDER>/<run>/summary.json                          per notebook: rendered / failed / excluded / not run

Nothing is pushed.
"""

from __future__ import annotations

import json
import re
import shlex
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import nbformat

import spatialdata_data_converter.config as sdcc
from spatialdata_data_converter import render_notebooks as rn
from spatialdata_data_converter.subprocess_runner import run_subprocess

EXAMPLES = Path("notebooks/examples")


def run_dir(render_run: str) -> Path:
    """Folder of one render run; Airflow run ids contain ':' and '+', keep the name shell- and URL-friendly."""
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", render_run).strip("_")
    if not name:
        raise ValueError(f"invalid render run id {render_run!r}")
    return Path(sdcc.Config.RENDER_FOLDER) / name


def executed_dir(render_run: str) -> Path:
    return run_dir(render_run) / "executed"


def _git(*args: str, cwd: Path | str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def finalize(render_run: str) -> None:
    rd = run_dir(render_run)
    executed = executed_dir(render_run)
    examples = Path(sdcc.Config.DOCS_NOTEBOOKS_FOLDER)
    tutorials = Path(sdcc.Config.REPOSITORIES_FOLDER) / "spatialdata-notebooks"
    commit = _git("rev-parse", "HEAD", cwd=tutorials)
    dirty = _git("status", "--porcelain", "--untracked-files=no", cwd=tutorials)
    if dirty:
        raise RuntimeError(f"the tutorials checkout {tutorials} has local changes, outputs would not match {commit}:\n{dirty}")

    env_json = rd / "environment.json"
    helper = sdcc.Config.COMMANDS_FOLDER / "render_env_info.py"
    run_subprocess(cmd=f"python {helper} {shlex.quote(str(env_json))}", env=sdcc.Config.ENV, update_repos=False)
    env = json.loads(env_json.read_text())
    versions = rn.installed_versions(env["distributions"])
    packages = rn.key_package_versions(versions, sdcc.Config.RENDER_KEY_PACKAGES)

    lock = rd / rn.LOCK_FILE
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text(
        rn.lock_file_text(
            versions,
            {
                "generated": _now(),
                "run": render_run,
                "tutorials commit": commit,
                "python": f"{env['python']} ({env['python_implementation']})",
                "os": env["os"],
                "platform": env["platform"],
                "cpu": env["cpu"],
                "gpu": env["gpu"],
            },
        )
    )

    out = rd / EXAMPLES
    out.mkdir(parents=True, exist_ok=True)
    replacements = {
        str(examples) + "/": "",
        str(examples): ".",
        str(Path(sdcc.Config.REPOSITORIES_FOLDER) / "spatialdata-sandbox"): "spatialdata-sandbox",
        str(sdcc.Config.REPOSITORIES_FOLDER): "<workspace>",
        env["prefix"]: "<env>",
    }
    rendered = sorted(executed.glob("*.ipynb")) if executed.exists() else []
    for path in rendered:
        nb = nbformat.read(path, as_version=nbformat.NO_CONVERT)
        executed_on = rn.execution_date(nb) or _now()[:10]
        rn.normalize_notebook(nb, replacements)
        rn.stamp_notebook(nb, executed=executed_on, commit=commit, run=render_run, packages=packages, python=env["python"])
        nbformat.write(nb, out / path.name)

    summary = {
        "run": render_run,
        "tutorials commit": commit,
        "finalized": _now(),
        "packages": packages,
        "python": env["python"],
        "notebooks": _notebook_states(examples, executed),
    }
    (rd / "summary.json").write_text(json.dumps(summary, indent=1) + "\n")
    print(json.dumps(summary, indent=1))
    print(f"Result: {rd}")
    if not rendered:
        raise RuntimeError("no notebook was rendered")


def _notebook_states(examples: Path, executed: Path) -> dict[str, str]:
    states = {}
    for path in sorted(examples.glob("*.ipynb")):
        if (executed / path.name).exists():
            states[path.stem] = "rendered"
        elif (executed / "partial" / path.name).exists():
            states[path.stem] = "failed"
        elif path.name in sdcc.Config.EXCLUDED_DOCS_NOTEBOOKS:
            states[path.stem] = "excluded"
        else:
            states[path.stem] = "not run"
    return states


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

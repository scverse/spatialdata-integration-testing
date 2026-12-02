import nbformat
import pytest
from nbformat.v4 import new_code_cell, new_markdown_cell, new_notebook, new_output

from spatialdata_data_converter.render_notebooks import (
    METADATA_KEY,
    execution_date,
    installed_versions,
    key_package_versions,
    lock_file_text,
    normalize_notebook,
    stamp_notebook,
)
from spatialdata_data_converter.versions import latest_release_tag

EXAMPLES = "/sit/ws/spatialdata-notebooks/notebooks/examples"


def _executed_notebook():
    cell = new_code_cell("sdata", execution_count=1)
    cell.metadata["papermill"] = {"duration": 1.2, "status": "completed"}
    cell.metadata["execution"] = {"iopub.status.busy": "2026-12-02T10:00:00Z"}
    cell.metadata["tags"] = ["hide-input"]
    cell.outputs = [
        new_output("stream", name="stdout", text=f"reading {EXAMPLES}/visium.zarr\n"),
        new_output("stream", name="stderr", text="UserWarning: /env/lib/python3.13/site-packages/x.py\n"),
        new_output(
            "execute_result",
            data={
                "text/plain": "<SpatialData object at 0x7f3c2a1b9d50>, with associated Zarr store: "
                f"{EXAMPLES}/visium.zarr",
                "image/png": "iVBORw0KGgo=",
            },
            execution_count=1,
        ),
        new_output("error", ename="E", evalue="v", traceback=[f"File {EXAMPLES}/utils.py"]),
    ]
    nb = new_notebook(cells=[new_markdown_cell("# Title"), cell])
    nb.metadata["papermill"] = {"end_time": "2026-12-02T10:05:00.1+00:00", "input_path": "x.ipynb"}
    nb.metadata["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
    return nb


def test_normalize_notebook():
    nb = _executed_notebook()
    assert execution_date(nb) == "2026-12-02"
    normalize_notebook(nb, {EXAMPLES + "/": "", EXAMPLES: "."})
    nbformat.validate(nb)

    assert "papermill" not in nb.metadata
    assert nb.metadata["kernelspec"]["name"] == "python3"
    cell = nb.cells[1]
    assert cell.metadata == {"tags": ["hide-input"]}
    assert [o.output_type for o in cell.outputs] == ["stream", "execute_result", "error"]  # stderr dropped
    assert cell.outputs[0].text == "reading visium.zarr\n"
    assert cell.outputs[1].data["text/plain"] == (
        "<SpatialData object at 0x...>, with associated Zarr store: visium.zarr"
    )
    assert cell.outputs[1].data["image/png"] == "iVBORw0KGgo="
    assert cell.outputs[2].traceback == ["File utils.py"]


def test_normalize_is_idempotent():
    nb = _executed_notebook()
    normalize_notebook(nb, {EXAMPLES + "/": ""})
    once = nbformat.writes(nb)
    normalize_notebook(nb, {EXAMPLES + "/": ""})
    assert nbformat.writes(nb) == once


def test_stamp_notebook():
    nb = _executed_notebook()
    stamp_notebook(nb, executed="2026-12-02", commit="abc", run="manual__x", packages={"spatialdata": "0.9.0"}, python="3.13.1")
    assert nb.metadata[METADATA_KEY] == {
        "executed": "2026-12-02",
        "commit": "abc",
        "run": "manual__x",
        "environment": "render/environment.lock",
        "packages": {"spatialdata": "0.9.0"},
        "python": "3.13.1",
    }


def test_key_package_versions():
    versions = installed_versions([("SpatialData", "0.9.0"), ("spatialdata_io", "0.7.2"), ("anndata", "0.12.1.post1")])
    assert versions == {"anndata": "0.12.1.post1", "spatialdata": "0.9.0", "spatialdata-io": "0.7.2"}
    assert key_package_versions(versions, ["spatialdata", "spatialdata-io", "anndata"]) == {
        "spatialdata": "0.9.0",
        "spatialdata-io": "0.7.2",
        "anndata": "0.12.1.post1",
    }


@pytest.mark.parametrize("version", ["0.9.1a1", "0.9.1.dev3", "0.9.0+g1234abc.d20261202"])
def test_key_package_versions_rejects_non_releases(version):
    with pytest.raises(ValueError, match="spatialdata"):
        key_package_versions({"spatialdata": version}, ["spatialdata"])
    with pytest.raises(ValueError, match="squidpy: not installed"):
        key_package_versions({}, ["squidpy"])


def test_lock_file_text():
    text = lock_file_text({"b": "2", "a": "1"}, {"python": "3.13.1", "gpu": "none"})
    lines = text.splitlines()
    assert "# python: 3.13.1" in lines and "# gpu: none" in lines
    assert lines[-2:] == ["a==1", "b==2"]


def test_latest_release_tag():
    # spatialdata on 2 Dec 2026: 0.9.0 tagged without 'v', a pre-release after it
    tags = ["v0.7.3a2", "v0.7.3", "v0.8.0", "0.9.0", "v0.9.1a1", "v0.9.1.dev0", "latest", "v0.7.1.post1"]
    assert latest_release_tag(tags) == "0.9.0"
    assert latest_release_tag(["v1.0.0", "v1.0.0.post1"]) == "v1.0.0.post1"
    assert latest_release_tag(["v1.0.0rc1", "nightly"]) is None

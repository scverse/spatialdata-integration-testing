# spatialdata-integration-testing

Automated pipeline for the end-to-end testing of the SpatialData framework, the conversion of sample datasets and the upload of the converted datasets to S3.

## How to use this repository

This repository contains a series of scripts that can be orchestrated with Airflow (recommended) or run manually.

**Recommended: Airflow.** 
- Remote execution. A machine connected to the internet to which the team has secure access runs Airflow 24/7 and provides a continuously up-to-date status on the health of the SpatialData framework. The Airflow pipeline is configured to use a parallel executor.
- Local execution. Easier when developing and quickly testing locally, for instance before a code release (since our remote machine is currently less powerful than a beefed up Apple Silicon MacBook Pro).

See a [quick overview video](https://www.loom.com/share/20f739416d8c47e59be99d455b232e4e) showing how to use the pipeline before a release of the SpatialData framework.

**Alternative approaches:**
- Manual execution, sequentially. Run jobs in a series of bash scripts. Simple to understand, to run, to debug.
- Manual execution, parallelized. Run jobs in parallel using a simple bash function to spin multiple processes. Simple and fast. More fragile than a sequential run.

## Motivation
- Why Airflow and not GitHub Actions? Cost, speed, configurability, debuggability. This pipeline requires no warmup (datasets are alredy downloaded and we can reuse environments if we want), we can express complex workflows, and also we can easily get more storage, CPU, memory and even GPU if needed. Finally debugging problems locally it's smoother than on GitHub Actions.
- Limitations of Airflow: GitHub Actions offer a simpler experience. So we could consider moving lightweights tasks to GitHub Actions and keep the Airflow pipeline only for heavy/complex workflows.
- Alternatives to Airflow: Flyte, Prefect, Nextflow. We chose Airflow because it's both very mature and free.

## Usage instructions (Airflow)
If you have access to remote machine, everything is already setup.

### Running the workflows

1. **First run (initial setup, already performed).**

    Run the orchestrator DAG `0_orchestrator_first_run` which automatically executes the following sequence:
    1. `config_update_repos`
    2. `config_create_symlinks`
    3. `config_install_env`
    4. `download_all`

2. **Testing workflow (before releases).**

    Run the orchestrator DAG `0_orchestrator_test_workflow` which automatically executes the following sequence:
    1. `config_update_repos` (ensure repos are up-to-date)
    2. `config_install_env` (ensure environment is current)
    3. `tests_all`
    4. `to_zarr_all`
    5. `notebook_docs_all`

    - Each stage waits for all jobs from the previous stage to complete before starting. Jobs within each stage run in parallel.
    - Running the whole test workflow takes around 20 minutes on a MacBook Pro M4 Pro

3. **Upload data (before a release).**

    After all tests pass (step 2), trigger the `upload_all` DAG. The version suffix is automatically inferred from the zarr metadata. Then proceed with the release.

    After the upload is successful, manually add the new version entry in `dependencies/spatialdata-notebooks/datasets/README.md` so that the download link appears in the docs.

    See the [Note on upload timing and version strings](#note-on-upload-timing-and-version-strings) section below for caveats.

**Notes:**
- The `update_dev_dataset` DAG will run automatically daily, so there's no need to manually trigger it (it is not triggered by the above).
- You can also run individual DAGs manually if needed (e.g., `tests_spatialdata`, `to_zarr_xenium_rep1_io`).
- If some jobs fail, you can manually retrigger the failed jobs using the Airflow UI, by pressing the "Clear" button (⟳).
- To clean up stuck jobs, stop the scheduler first, then run `pixi run clean-airflow`. This deletes all DAG runs and task instances with state `running` or `queued`.

## Installation (Airflow)

### Prerequisites
1. Clone the repository, including the submodules:
    ```bash
    git clone --recurse-submodules https://github.com/scverse/spatialdata-integration-testing.git
    ```

2. Go to the cloned directory:
    ```bash
    cd spatialdata-integration-testing
    ```

3. Install the `pixi` environment (you need to have `pixi` available in your system):
    ```bash
    pixi install
    pixi update
    ```

4. Copy `template_envvars.sh` into `envvars.sh` and update the paths as explained in the comments in that file.
    Optionally set `SDC_WORKSPACE` there to keep the tested repositories, and all data downloaded/converted inside them, outside this checkout (default: the `dependencies/` submodules). Missing repositories are cloned into it by `update-repos`. On a shared server this keeps the checkout itself read-only for whoever runs the tasks. Note that the commits the submodules are pinned to are then not used; `update-repos` checks out the branch/PR/tag configured in `Config.REPOSITORIES` anyway.
    Optionally set `SDC_PYTEST_WORKERS` to the number of pytest-xdist workers per test suite (default `auto`, one per CPU). Every worker imports the full stack, so on a many-core server `auto` multiplies memory use, especially when `tests_all` runs several suites at once.

5. Make sure a C/C++ compiler and a headless OpenGL stack are installed
   (needed by `install_env.sh` to build `mahotas`, a `squidpy` dependency,
   and to import `vispy`/`napari` during test collection). On Debian/Ubuntu:
    ```bash
    sudo apt install -y build-essential libgl1 libglx-mesa0 libegl1 libgles2 libosmesa6
    ```

### Airflow setup
1. Configure the Airflow home directory.
In your `~/.zshrc` file (or depending on your system `~/.bashrc`, `~/.bash_profile`, ...), add the following lines (remember to change the path):
```bash
export AIRFLOW_HOME=/absolute/path/to/spatialdata-integration-testing/airflow
```

2. Run Airflow
```bash
pixi run airflow standalone
```
When running the command above for the first time, it creates a configuration file in `$AIRFLOW_HOME/airflow.cfg`. After creating the configuration, the command starts the webserver and the scheduler.

Airflow tasks run their commands with `pixi run --as-is`, i.e. in the environment as it is installed, without updating or reinstalling it. After pulling a change to `pixi.lock`, run `pixi install` (or restart Airflow via `pixi run airflow ...`, which does the same) so tasks pick it up.

3. Manually change the configuration.
Set
```python
load_examples = False
page_size = 100
scheduler_heartbeat_sec = 2
scheduler_idle_sleep_time = 0.5
```
You may have to delete the database file `$AIRFLOW_HOME/airflow.db` to clean up the example DAGs if they still appear in the UI.

4. Open the dashboard.

   In your browser and go to `http://localhost:8080` to access the Airflow webserver.
   If it doesn't work, check the terminal output for the correct port.

5. Login.

    For username and password follow the instructions printed in the terminal: search for "standalone | Password for the admin user has been previously generated in" or something similar.

## Usage (Manual execution)

You may find it easier to run single jobs manually, but to run the whole workflow we recommend using Airflow.


### Prerequisites

Follow the prerequisites from the [Installation (Airflow)](#installation-airflow) section above.

### Running the workflows

1. Run `workflow_first_run.sh` with
    ```bash
    bash src/spatialdata_data_converter/workflow_first_run.sh
    ````
   This will run a small set of commands sequentially.

2. If your script fails (it should not, but there is some chance it will):
    - Comment out what worked to avoid re-running everything.
    - Fix what didn't work.
    - Run the script again from where it failed.
    - Continue like this until the script finishes successfully.
    - Please commit and push the fixes, or at minimum report them.

3. Now there is a good chance that things work, you are ready to run the real thing!
   This is the script that you should run before making a release. The jobs will be run in parallel. On a multi-core ubuntu machine the parallel version takes 15 mins, the non parallel would take (I think) more than 1 hour.
    ```bash
   bash src/spatialdata_data_converter/workflow_before_release.sh
   ```
   If it passes, you are ready to make a release! If it doesn't pass, debug things like before.
   You can either comment out lines from the script above, or if you want to run things sequentially you can
   manually comment/uncomment out lines in the script `invoke_cli.sh` (which contains all the commands, even the one you don't need) and run it with:
    ```bash
    bash src/spatialdata_data_converter/invoke_cli.sh
    ```

4. After all tests pass (step 3), upload the new datasets to S3 via `pixi run python -m spatialdata_data_converter upload --dataset <name>` for each dataset. The version suffix is automatically inferred from zarr metadata. Then proceed with the release.

    After the upload is successful, manually add the new version entry in `dependencies/spatialdata-notebooks/datasets/README.md` so that the download link appears in the docs.

    See the [Note on upload timing and version strings](#note-on-upload-timing-and-version-strings) section below for why we upload before the release rather than after.

## Note on upload timing and version strings

We upload datasets before making a release. This means the version strings in the uploaded file names will look like `spatialdata_0.7.0a1.dev2+gc70554d2e` instead of a clean `spatialdata_0.7.1`. Here is why.

**The problem:**

1. The list of downloadable converted datasets shown in the stable docs is generated as a static list when Read the Docs builds the documentation (to avoid a problem with CORS).
2. The stable docs are only built on release.
3. Before making a release, the `spatialdata` and `spatialdata-io` versions in `config.py` point to `main` (because we release from the main branch). The `to_zarr` step writes these versions into the zarr metadata, so the version suffix ends up being a pre-release dev string (e.g. `spatialdata_0.7.0a1.dev2+gc70554d2e`).

**Why not upload after the release?**

In theory, after making the release we could set `spatialdata` and `spatialdata-io` to `None` in `config.py` (which uses the latest release), re-run the full pipeline, and then upload with clean version strings. However:
- The dataset list in the stable docs would not include the new datasets, because the docs were already built at release time. A new release would be needed just to update the list.
- Re-running the full pipeline takes a significant amount of time.

**Current solution:**

We accept the ugly pre-release version strings and upload whenever the tests pass before making a release.

**Possible future improvement:**

The dataset list in the docs could be generated dynamically (e.g. fetched from S3 at page load) instead of being a static list built at docs build time. Even with this change, getting clean version strings would still require either re-running the pipeline after release or manually specifying the release version string.

## Publishing spatialdata's reference stores

spatialdata commits small reference stores of each storage format version in
[`tests/data/reference_stores/`](https://github.com/scverse/spatialdata/tree/main/tests/data/reference_stores),
with a manifest, `manifest.json`, listing every file and its sha256. They are published unchanged at
<https://exampledata.scverse.org/spatialdata/reference_stores/> (`s3://scverse-exampledata/spatialdata/reference_stores/`).

After a pull request that adds stores is merged into spatialdata's `main`, and once the workspace's `spatialdata`
checkout is on an up-to-date `main`, trigger the `upload_reference_stores` DAG (paused on creation), or run

```bash
pixi run python -m spatialdata_data_converter upload-reference-stores --dry-run  # what would be uploaded
pixi run python -m spatialdata_data_converter upload-reference-stores
```

The command uploads, byte for byte, the files `manifest.json` lists that are not published yet, and `manifest.json`
last. It refuses to run if the checkout is not on `main` (`--any-ref` overrides this), if a local file doesn't
match `manifest.json`, or if a published zip or `requirements.txt` differs from the committed one: published stores
are never replaced. Other files (`README.md`, `LICENSE`, descriptions) are replaced when they changed. Like
`upload`, it runs only Python from this repository's environment and no spatialdata code, with the same S3
credentials.

spatialdata's "Reference stores mirror" workflow compares the published copy with the committed one twice a
month and opens an issue there when they differ.

## Some screenshots

### DAG list for manual execution, schedule and status
![DAG list with manual and scheduled execution](screenshots/manual%20and%20scheduled%20execution.png)

### "Test workflow" DAG
![DAG for the test workflow](screenshots/dag%20test%20all.png)

### "To Zarr" DAG
![Example to_zarr DAGs](screenshots/example%20to%20zarr%20dags.png)

### History of runs for each DAG
![Previous DAG runs](screenshots/previous%20run%20dags.png)

### Latest DAG runs
![Old DAG runs](screenshots/old%20dag%20runs.png)

### Gantt chart for the "Test workflow" DAG
![Gantt chart of a workflow run](screenshots/gantt.png)

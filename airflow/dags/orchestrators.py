import os

from airflow import DAG
from spatialdata_data_converter.airflow_operators import TriggerUnpausedDagRunOperator
from airflow.providers.standard.operators.bash import BashOperator
from airflow.providers.standard.operators.python import PythonOperator
from airflow.sdk import Param
from airflow.sdk.exceptions import AirflowFailException
from spatialdata_data_converter.config import Config, get_airflow_default_args, get_cli_command

default_args = get_airflow_default_args()

# --------- First Run Orchestrator ---------
# Executes the initial setup sequence:
# 1. config_update_repos
# 2. config_create_symlinks
# 3. config_install_env
# 4. download_all
orchestrator_first_run = DAG(
    '0_orchestrator_first_run',
    default_args=default_args,
    description='First run: setup repos, symlinks, env, then download all data',
    schedule=None,
    catchup=False,
    is_paused_upon_creation=False,
    max_active_runs=1,  # runs share one workspace and one ome_sdc env: a second run waits (queued)
)

first_run_update_repos = TriggerUnpausedDagRunOperator(
    task_id='trigger_config_update_repos',
    trigger_dag_id='config_update_repos',
    wait_for_completion=True,
    dag=orchestrator_first_run,
)

first_run_create_symlinks = TriggerUnpausedDagRunOperator(
    task_id='trigger_config_create_symlinks',
    trigger_dag_id='config_create_symlinks',
    wait_for_completion=True,
    dag=orchestrator_first_run,
)

first_run_install_env = TriggerUnpausedDagRunOperator(
    task_id='trigger_config_install_env',
    trigger_dag_id='config_install_env',
    wait_for_completion=True,
    dag=orchestrator_first_run,
)

first_run_download_all = TriggerUnpausedDagRunOperator(
    task_id='trigger_download_all',
    trigger_dag_id='download_all',
    wait_for_completion=True,
    dag=orchestrator_first_run,
)

first_run_update_repos >> first_run_create_symlinks >> first_run_install_env >> first_run_download_all

# --------- Test Workflow Orchestrator ---------
# Executes the testing workflow sequence:
# 1. config_update_repos (ensure repos are up-to-date)
# 2. config_install_env (ensure environment is current)
# 3. tests_all
# 4. to_zarr_all
# 5. notebook_docs_all
orchestrator_test_workflow = DAG(
    '0_orchestrator_test_workflow',
    default_args=default_args,
    description='Test workflow: update repos, env, run tests, convert to zarr, run notebooks',
    # Every day at midnight (UTC); an instance can set its own cron, or '' for manual runs only.
    schedule=os.environ.get('SDC_TEST_WORKFLOW_SCHEDULE', '0 0 * * *') or None,
    catchup=False,
    is_paused_upon_creation=True,  # the only scheduled DAG (nightly): switched on deliberately per instance
    max_active_runs=1,  # runs share one workspace and one ome_sdc env: a second run waits (queued)
    # Per-run branch overrides, forwarded to config_update_repos; empty = use Config.REPOSITORIES.
    # Same syntax as Config.REPOSITORIES: 'main', 'branch-name', 'pr 329', 'tag v0.4.0', 'None' (latest release).
    params={
        **{
            repo: Param(
                None,
                type=["null", "string"],  # nullable, so the trigger form doesn't mark it required
                description=f"Branch / 'pr <n>' / 'tag <t>' / 'None' for {repo}; empty = config.py ({Config.REPOSITORIES[repo]!r})"
                + ("; render runs: 'None' (latest release)" if repo in Config.RENDER_RELEASED_REPOSITORIES else ""),
            )
            for repo in Config.REPOSITORIES
        },
        # Render run (see src/spatialdata_data_converter/render.py): the libraries at their latest release
        # (unless set above), no tests_all / to_zarr_all, and the executed docs notebooks are kept, normalized and
        # stamped with their versions + an environment lock file, in <workspace>/_render/<run id>/.
        "render": Param(False, type="boolean", description="Render the docs notebooks against the released libraries"),
    },
)


def _repo_conf(repo):
    if repo in Config.RENDER_RELEASED_REPOSITORIES:
        return "{{ params['%s'] or ('None' if params['render'] else '') }}" % repo
    return "{{ params['%s'] or '' }}" % repo


test_workflow_update_repos = TriggerUnpausedDagRunOperator(
    task_id='trigger_config_update_repos',
    trigger_dag_id='config_update_repos',
    conf={repo: _repo_conf(repo) for repo in Config.REPOSITORIES},
    wait_for_completion=True,
    dag=orchestrator_test_workflow,
)

test_workflow_install_env = TriggerUnpausedDagRunOperator(
    task_id='trigger_config_install_env',
    trigger_dag_id='config_install_env',
    wait_for_completion=True,
    dag=orchestrator_test_workflow,
)

test_workflow_tests_all = TriggerUnpausedDagRunOperator(
    task_id='trigger_tests_all',
    trigger_dag_id='tests_all',
    skip_in_render_runs=True,
    wait_for_completion=True,
    dag=orchestrator_test_workflow,
)

test_workflow_to_zarr_all = TriggerUnpausedDagRunOperator(
    task_id='trigger_to_zarr_all',
    trigger_dag_id='to_zarr_all',
    skip_in_render_runs=True,
    trigger_rule='none_failed',  # runs after a skipped tests_all (render run), not after a failed one
    wait_for_completion=True,
    dag=orchestrator_test_workflow,
)

test_workflow_notebook_docs_all = TriggerUnpausedDagRunOperator(
    task_id='trigger_notebook_docs_all',
    trigger_dag_id='notebook_docs_all',
    conf={'render_run': "{{ run_id if params['render'] else '' }}"},
    trigger_rule='none_failed',
    wait_for_completion=True,
    dag=orchestrator_test_workflow,
)

# Render runs only (exit 99 = skipped otherwise); also after failed notebooks, to collect the ones that ran through.
test_workflow_render_finalize = BashOperator(
    task_id='render_finalize',
    bash_command="{% if params['render'] %}"
    + get_cli_command("render-finalize --render-run '{{ run_id }}'")
    + "{% else %}echo 'not a render run'; exit 99{% endif %}",
    trigger_rule='all_done',
    dag=orchestrator_test_workflow,
)


# render_finalize runs even when an earlier step failed, and as the last task its state would decide the run's:
# this one fails the run whenever any step failed.
def _fail(**_):
    raise AirflowFailException("a step of this run failed, see the failed task(s)")


test_workflow_any_failed = PythonOperator(
    task_id='fail_if_any_step_failed',
    python_callable=_fail,
    trigger_rule='one_failed',
    dag=orchestrator_test_workflow,
)

test_workflow_update_repos >> test_workflow_install_env >> test_workflow_tests_all >> test_workflow_to_zarr_all >> test_workflow_notebook_docs_all >> test_workflow_render_finalize
[
    test_workflow_update_repos,
    test_workflow_install_env,
    test_workflow_tests_all,
    test_workflow_to_zarr_all,
    test_workflow_notebook_docs_all,
    test_workflow_render_finalize,
] >> test_workflow_any_failed

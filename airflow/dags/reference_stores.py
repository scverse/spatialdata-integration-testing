from airflow import DAG
from airflow.providers.standard.operators.bash import BashOperator
from spatialdata_data_converter.config import get_airflow_default_args, get_cli_command

# Publishes spatialdata's reference stores (tests/data/reference_stores) to
# s3://scverse-exampledata/spatialdata/reference_stores/. Run it by hand after a pull request that adds
# stores is merged into spatialdata's main, once the workspace's spatialdata checkout is on an up-to-date
# main (the command refuses any other branch). It uploads only the files not published yet, and fails
# before uploading anything if a published store differs from the committed one.
dag = DAG(
    'upload_reference_stores',
    default_args=get_airflow_default_args(),
    description="Publish spatialdata's reference stores to S3",
    schedule=None,
    catchup=False,
    is_paused_upon_creation=True,  # publishes to S3: switched on deliberately per instance
)

upload_reference_stores = BashOperator(
    task_id='upload_reference_stores',
    bash_command=get_cli_command('upload-reference-stores'),
    dag=dag,
    retries=0,
)

globals()['upload_reference_stores_dag'] = dag

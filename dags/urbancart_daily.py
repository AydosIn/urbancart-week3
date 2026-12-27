"""
UrbanCart daily sales pipeline (Week 3).

Every day at 06:00 Tashkent time, load yesterday's POS files into the warehouse, check the data
quality, publish the mart and write the daily report. Requirements: TASKS.md, T8-T10.

Tasks:   [wait_for_sales, create_tables] >> load_sales >> check_quality >> build_daily_summary >> write_report

The scheduler re-parses this file all the time, so the top level only defines the DAG: variables,
files and the database are touched inside the tasks, and the pipeline code is imported there.
"""
from __future__ import annotations

from datetime import timedelta

import pendulum
from airflow.providers.standard.sensors.python import PythonSensor
from airflow.sdk import DAG, task

TIMEZONE = "Asia/Tashkent"


def business_date_of_run(logical_date):
    """The 06:00 run of 6 December loads business day 5 December, which ended at 04:00."""
    return pendulum.instance(logical_date).in_timezone(TIMEZONE).date() - timedelta(days=1)


def landing_dir() -> str:
    from airflow.sdk import Variable

    return Variable.get("urbancart_landing_dir", default="/opt/airflow/data/landing")


def warehouse_connection():
    """A warehouse connection that closes itself at the end of a `with` block."""
    from contextlib import closing

    from airflow.providers.postgres.hooks.postgres import PostgresHook

    return closing(PostgresHook(postgres_conn_id="urbancart_dw").get_conn())


def enough_files_arrived(logical_date) -> bool:
    from airflow.sdk import Variable
    from urbancart import files

    min_share = float(Variable.get("urbancart_min_store_share", default="0.8"))
    return files.sales_ready(landing_dir(), business_date_of_run(logical_date), min_share)


with DAG(
    dag_id="urbancart_daily",
    description="Load yesterday's POS files, check them, publish the mart and the daily report",
    schedule="0 6 * * *",       # in the time zone of start_date
    start_date=pendulum.datetime(2026, 12, 2, tz=TIMEZONE),
    end_date=pendulum.datetime(2026, 12, 15, 6, tz=TIMEZONE),
    catchup=True,
    max_active_runs=1,
    default_args={"owner": "data-team", "retries": 2, "retry_delay": timedelta(minutes=5)},
    tags=["urbancart"],
) as dag:

    wait_for_sales = PythonSensor(
        task_id="wait_for_sales",
        python_callable=enough_files_arrived,
        mode="reschedule",      # free the worker slot between two checks
        poke_interval=timedelta(minutes=10).total_seconds(),
        timeout=timedelta(hours=3).total_seconds(),
    )

    @task(task_id="create_tables")
    def create_tables_task() -> None:
        from urbancart import warehouse

        with warehouse_connection() as conn:
            warehouse.create_tables(conn)

    @task(task_id="load_sales")
    def load_sales_task(logical_date=None) -> dict:
        from urbancart import files, transform, warehouse

        business_date = business_date_of_run(logical_date)
        landing = landing_dir()
        expected = files.expected_stores(landing, business_date)
        catalog = transform.load_catalog(landing)
        batches = {
            store_id: transform.read_sales_file(path, business_date, catalog)
            for store_id, path in files.list_sales_files(landing, business_date).items()
            if store_id in expected
        }
        with warehouse_connection() as conn:
            warehouse.load_sales(conn, business_date, batches)
        return {
            "business_date": business_date.isoformat(),
            "stores": len(batches),
            "rows_loaded": sum(len(batch.rows) for batch in batches.values()),
        }

    @task(task_id="check_quality")
    def check_quality_task(logical_date=None) -> None:
        from airflow.sdk.exceptions import AirflowFailException
        from airflow.sdk import Variable
        from urbancart import warehouse

        business_date = business_date_of_run(logical_date)
        max_reject_rate = float(Variable.get("urbancart_max_reject_rate", default="0.05"))
        with warehouse_connection() as conn:
            problems = warehouse.check_quality(conn, business_date, max_reject_rate)
        if problems:
            # Retrying doesn't fix bad data: fail now, without the retries.
            raise AirflowFailException(f"Quality gate failed for {business_date}: {', '.join(problems)}")

    @task(task_id="build_daily_summary")
    def build_daily_summary_task(logical_date=None) -> None:
        from urbancart import warehouse

        with warehouse_connection() as conn:
            warehouse.build_daily_summary(conn, business_date_of_run(logical_date))

    @task(task_id="write_report")
    def write_report_task(logical_date=None) -> str:
        import json
        from pathlib import Path

        from airflow.sdk import Variable
        from urbancart import files, report

        business_date = business_date_of_run(logical_date)
        landing = landing_dir()
        with warehouse_connection() as conn:
            content = report.build_report(
                conn,
                business_date,
                files.expected_stores(landing, business_date),
                files.list_sales_files(landing, business_date),
            )
        reports_dir = Path(Variable.get("urbancart_reports_dir", default="/opt/airflow/reports"))
        reports_dir.mkdir(parents=True, exist_ok=True)
        target = reports_dir / f"{business_date.isoformat()}.json"
        target.write_text(json.dumps(content, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return str(target)

    (
        [wait_for_sales, create_tables_task()]
        >> load_sales_task()
        >> check_quality_task()
        >> build_daily_summary_task()
        >> write_report_task()
    )

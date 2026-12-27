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
from airflow.sdk import DAG

TIMEZONE = "Asia/Tashkent"


def business_date_of_run(logical_date):
    """The 06:00 run of 6 December loads business day 5 December, which ended at 04:00."""
    return pendulum.instance(logical_date).in_timezone(TIMEZONE).date() - timedelta(days=1)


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
    pass        # the tasks come with T9

"""Detach billing from a GCP project when this month's cost reaches LIMIT.

Spend comes from the Cloud Billing export to BigQuery. Stopping means
unlinking the project from its billing account, which shuts down every paid
service in the project, and some resources may be deleted. Read gcp.md first.
"""

import logging
import os
import re

from google.cloud import bigquery, billing_v1

LIMIT = float(os.environ.get("STOP_SPEND_LIMIT", "25"))
PROJECT_ID = os.environ.get("STOP_SPEND_GCP_PROJECT", "")
# Full table id, e.g. billing-admin.billing.gcp_billing_export_v1_0123AB_456CDE_789EF0
BILLING_TABLE = os.environ.get("STOP_SPEND_BILLING_TABLE", "")
DRY_RUN = os.environ.get("STOP_SPEND_DRY_RUN") == "1"

# Cost plus credits (credits are negative) for this project's current invoice
# month. Google bills by Pacific time, so the month is computed in that zone.
QUERY = """
SELECT
  SUM(cost)
  + SUM(IFNULL((SELECT SUM(c.amount) FROM UNNEST(credits) AS c), 0)) AS total
FROM `{table}`
WHERE project.id = @project
  AND invoice.month = FORMAT_TIMESTAMP('%Y%m', CURRENT_TIMESTAMP(), 'America/Los_Angeles')
  {recent}
"""
# A month of rows is never older than this, so older partitions can be skipped.
RECENT = "AND _PARTITIONTIME >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 40 DAY)"

log = logging.getLogger("stop-spend.gcp")


def read_spend() -> float:
    """Takes nothing. Returns this invoice month's net cost for PROJECT_ID."""
    # A table name can't be a query parameter, so check its shape instead.
    if not re.fullmatch(r"[\w-]+\.\w+\.\w+", BILLING_TABLE):
        raise ValueError(f"STOP_SPEND_BILLING_TABLE looks wrong: {BILLING_TABLE!r}")
    # Run the query in the export's project: the watched one may have no billing.
    client = bigquery.Client(project=BILLING_TABLE.split(".")[0])
    # Only ingestion-time partitioned tables have _PARTITIONTIME; others get a full scan.
    partitioning = client.get_table(BILLING_TABLE).time_partitioning
    recent = RECENT if partitioning is not None and partitioning.field is None else ""
    job_config = bigquery.QueryJobConfig(
        query_parameters=[bigquery.ScalarQueryParameter("project", "STRING", PROJECT_ID)]
    )
    sql = QUERY.format(table=BILLING_TABLE, recent=recent)
    total = next(iter(client.query(sql, job_config=job_config).result())).total
    return float(total or 0)  # SUM over no rows is NULL


def too_much(spend: float, limit: float) -> bool:
    """Takes two numbers. Returns True if spend has reached the limit."""
    return spend >= limit


def stop_spend() -> None:
    """Takes nothing. Returns nothing. Unlinks PROJECT_ID from its billing account."""
    client = billing_v1.CloudBillingClient()
    name = f"projects/{PROJECT_ID}"
    if not client.get_project_billing_info(name=name).billing_enabled:
        log.info("Billing is already disabled for %s", PROJECT_ID)
        return
    if DRY_RUN:
        log.info("Dry run: would disable billing for %s", PROJECT_ID)
        return
    client.update_project_billing_info(
        name=name,
        project_billing_info=billing_v1.ProjectBillingInfo(billing_account_name=""),
    )
    log.warning("Disabled billing for %s", PROJECT_ID)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    if not PROJECT_ID or not BILLING_TABLE:
        raise SystemExit("Set STOP_SPEND_GCP_PROJECT and STOP_SPEND_BILLING_TABLE")
    spend = read_spend()
    log.info("Spend %.2f of %.2f limit", spend, LIMIT)
    if too_much(spend, LIMIT):
        log.warning("Limit reached, disabling billing")
        stop_spend()


if __name__ == "__main__":
    main()

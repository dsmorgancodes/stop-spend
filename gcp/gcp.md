# GCP

`gcp.py` reads one project's cost for the current invoice month and, once it
reaches `STOP_SPEND_LIMIT`, unlinks the project from its billing account.

Unlinking billing is how Google itself suggests capping costs
(["Disable billing usage with notifications"](https://cloud.google.com/billing/docs/how-to/disable-billing-with-notifications)).
Google's version is triggered by a budget alert through Pub/Sub and a Cloud
Run function. This script checks on a schedule instead, so it needs no
Pub/Sub topic or function. Google has no direct "current spend" API, so the
script reads the billing export in BigQuery.

## What stopping does

**Read this before you run it.** Without a billing account, every paid
service in the project stops: VMs shut down, APIs start returning errors. Google
warns that resources may be deleted and not recoverable, and free-tier
resources can be affected too. To turn the project back on, link a billing
account again in the console.

Use it on projects where losing state is acceptable, or keep backups outside
the project.

## What counts as spend

The sum of `cost` plus `credits` (credits are negative) for the project, where
`invoice.month` is the current month in Pacific time, which is the time zone
Google bills in. Amounts are in your billing account's currency, so the limit
is in that currency too.

The export lags usage by several hours, sometimes a day.

## One-time setup

1. **Install the GCP dependencies:** `uv sync --extra gcp`.
2. **Make a separate project for the billing export**, such as
   `billing-admin`, and don't watch it with this script. If the export
   lived in the watched project, disabling billing there could take the
   billing data down with everything else. The script also runs its query in
   the export's project, so it keeps working after the watched project loses
   billing.
3. **Turn on the billing export.** In the console, go to *Billing* →
   *Billing export* → *BigQuery export* → *Standard usage cost*, and choose a
   dataset in the export project. Google then creates a table named
   `gcp_billing_export_v1_<BILLING_ACCOUNT_ID>`. Data starts from the moment
   you turn it on, and the first rows can take a day to arrive.
4. **Create a service account** for the script and grant it:
   - `roles/bigquery.dataViewer` on the export dataset
   - `roles/bigquery.jobUser` on the export project (queries run there)
   - `roles/billing.projectManager` on the watched project (to unlink billing)
5. **Give the script credentials.** On a Compute Engine VM, attach the service
   account to the VM. Elsewhere, use `gcloud auth application-default login`
   for testing, or point `GOOGLE_APPLICATION_CREDENTIALS` at a key file.

## Query cost

If the export table is partitioned by ingestion time, the script reads only
the last 40 days of partitions, so each run costs about the same however much
history the table holds. Otherwise it scans the whole table. Check which
you have under the table's *Details* tab in BigQuery, or with
`bq show billing-admin:billing.gcp_billing_export_v1_<ID>`. For a small
account a full scan is still far below BigQuery's free monthly query
allowance, but the table covers every project on the billing account and
grows every month.

## Configuration

| Variable                   | Default | Meaning                                      |
| -------------------------- | ------- | -------------------------------------------- |
| `STOP_SPEND_LIMIT`         | `25`    | Budget, in the billing account's currency    |
| `STOP_SPEND_GCP_PROJECT`   | none    | Project ID to watch and shut off             |
| `STOP_SPEND_BILLING_TABLE` | none    | `project.dataset.table` of the billing export |
| `STOP_SPEND_DRY_RUN`       | unset   | `1` logs what would happen, changes nothing  |

## Try it

```sh
STOP_SPEND_DRY_RUN=1 STOP_SPEND_LIMIT=0 \
STOP_SPEND_GCP_PROJECT=my-project \
STOP_SPEND_BILLING_TABLE=billing-admin.billing.gcp_billing_export_v1_0123AB_456CDE_789EF0 \
.venv/bin/python gcp/gcp.py
```

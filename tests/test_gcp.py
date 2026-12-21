"""Tests for gcp/gcp.py, with the Google clients replaced by mocks."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import gcp

# The export lives in its own project, separate from the watched one.
TABLE = "billing-admin.billing.gcp_billing_export_v1_0123AB_456CDE_789EF0"


@pytest.fixture(autouse=True)
def config(monkeypatch):
    monkeypatch.setattr(gcp, "PROJECT_ID", "my-project")
    monkeypatch.setattr(gcp, "BILLING_TABLE", TABLE)
    monkeypatch.setattr(gcp, "DRY_RUN", False)


@pytest.fixture
def bq(monkeypatch):
    """A BigQuery client whose table is ingestion-time partitioned."""
    client = MagicMock()
    client.get_table.return_value.time_partitioning = SimpleNamespace(field=None)
    client.query.return_value.result.return_value = [SimpleNamespace(total=12.34)]
    factory = MagicMock(return_value=client)
    monkeypatch.setattr(gcp.bigquery, "Client", factory)
    client.factory = factory
    return client


@pytest.fixture
def billing(monkeypatch):
    client = MagicMock()
    monkeypatch.setattr(gcp.billing_v1, "CloudBillingClient", MagicMock(return_value=client))
    return client


def sql(bq):
    return bq.query.call_args.args[0]


def test_too_much_at_and_over_limit():
    assert gcp.too_much(25, 25)
    assert not gcp.too_much(24.99, 25)


def test_read_spend_returns_total(bq):
    assert gcp.read_spend() == 12.34
    assert f"`{TABLE}`" in sql(bq)
    params = bq.query.call_args.kwargs["job_config"].query_parameters
    assert params[0].value == "my-project"


def test_read_spend_runs_in_the_export_project(bq):
    gcp.read_spend()
    bq.factory.assert_called_once_with(project="billing-admin")


def test_read_spend_skips_old_partitions(bq):
    gcp.read_spend()
    assert "_PARTITIONTIME >=" in sql(bq)


@pytest.mark.parametrize("partitioning", [None, SimpleNamespace(field="usage_start_time")])
def test_read_spend_without_ingestion_partitions_scans_all(bq, partitioning):
    bq.get_table.return_value.time_partitioning = partitioning
    gcp.read_spend()
    assert "_PARTITIONTIME" not in sql(bq)


def test_read_spend_with_no_rows_is_zero(bq):
    bq.query.return_value.result.return_value = [SimpleNamespace(total=None)]
    assert gcp.read_spend() == 0.0


@pytest.mark.parametrize("table", ["", "dataset.table", "p.d.t`; DROP TABLE x; --"])
def test_read_spend_rejects_bad_table(monkeypatch, bq, table):
    monkeypatch.setattr(gcp, "BILLING_TABLE", table)
    with pytest.raises(ValueError):
        gcp.read_spend()
    bq.query.assert_not_called()


def test_stop_spend_unlinks_billing(billing):
    billing.get_project_billing_info.return_value.billing_enabled = True
    gcp.stop_spend()
    kwargs = billing.update_project_billing_info.call_args.kwargs
    assert kwargs["name"] == "projects/my-project"
    assert kwargs["project_billing_info"].billing_account_name == ""


def test_stop_spend_skips_when_already_disabled(billing):
    billing.get_project_billing_info.return_value.billing_enabled = False
    gcp.stop_spend()
    billing.update_project_billing_info.assert_not_called()


def test_stop_spend_dry_run_changes_nothing(monkeypatch, billing):
    monkeypatch.setattr(gcp, "DRY_RUN", True)
    billing.get_project_billing_info.return_value.billing_enabled = True
    gcp.stop_spend()
    billing.update_project_billing_info.assert_not_called()


def test_main_requires_config(monkeypatch):
    monkeypatch.setattr(gcp, "PROJECT_ID", "")
    with pytest.raises(SystemExit):
        gcp.main()


@pytest.mark.parametrize(("spend", "stops"), [(10.0, False), (25.0, True)])
def test_main_stops_only_over_limit(monkeypatch, spend, stops):
    calls = []
    monkeypatch.setattr(gcp, "LIMIT", 25.0)
    monkeypatch.setattr(gcp, "read_spend", lambda: spend)
    monkeypatch.setattr(gcp, "stop_spend", lambda: calls.append(True))
    gcp.main()
    assert bool(calls) == stops

"""Tests for aws/aws.py.

botocore's Stubber checks each call against the real AWS API model, so a
misspelled parameter fails here instead of in production.
"""

from datetime import UTC, datetime

import boto3
import pytest
from botocore.stub import ANY, Stubber

import aws

# The filters decide which instances get stopped, so every test pins them.
DESCRIBE_PARAMS = {
    "Filters": [
        {"Name": "tag:stop-spend", "Values": ["true"]},
        {"Name": "instance-state-name", "Values": ["pending", "running"]},
    ]
}


@pytest.fixture
def clients(monkeypatch):
    """Make boto3.client hand out stubbed clients; yield their Stubbers."""
    made = {
        name: boto3.client(
            name,
            region_name="us-east-1",
            aws_access_key_id="test",
            aws_secret_access_key="test",
        )
        for name in ("cloudwatch", "ec2", "autoscaling")
    }
    stubs = {name: Stubber(client) for name, client in made.items()}
    monkeypatch.setattr(aws.boto3, "client", lambda name, **_: made[name])
    monkeypatch.setattr(aws, "TAG_KEY", "stop-spend")
    monkeypatch.setattr(aws, "DRY_RUN", False)
    for stub in stubs.values():
        stub.activate()
    yield stubs
    for stub in stubs.values():
        stub.assert_no_pending_responses()


def point(day, amount):
    return {"Timestamp": datetime(2026, 12, day, tzinfo=UTC), "Maximum": amount}


def instance(instance_id, group=None):
    tags = [{"Key": "stop-spend", "Value": "true"}]
    if group:
        tags.append({"Key": aws.ASG_TAG, "Value": group})
    return {"InstanceId": instance_id, "Tags": tags}


def describe(clients, *instances):
    clients["ec2"].add_response(
        "describe_instances", {"Reservations": [{"Instances": list(instances)}]}, DESCRIBE_PARAMS
    )


def expect_stop(clients, instance_id):
    clients["ec2"].add_response(
        "stop_instances", {"StoppingInstances": []}, {"InstanceIds": [instance_id]}
    )


def test_too_much_at_and_over_limit():
    assert aws.too_much(25, 25)
    assert aws.too_much(30.5, 25)
    assert not aws.too_much(24.99, 25)


def test_read_spend_uses_newest_point(clients):
    # The older point is larger, as it would be just after the monthly reset.
    clients["cloudwatch"].add_response(
        "get_metric_statistics",
        {"Datapoints": [point(1, 3.0), point(2, 4.5)]},
        {
            "Namespace": "AWS/Billing",
            "MetricName": "EstimatedCharges",
            "Dimensions": [{"Name": "Currency", "Value": "USD"}],
            "StartTime": ANY,
            "EndTime": ANY,
            "Period": 21600,
            "Statistics": ["Maximum"],
        },
    )
    assert aws.read_spend() == 4.5


def test_read_spend_without_data_raises(clients):
    clients["cloudwatch"].add_response("get_metric_statistics", {"Datapoints": []})
    with pytest.raises(RuntimeError, match="billing alerts"):
        aws.read_spend()


def test_stop_spend_stops_each_tagged_instance(clients):
    describe(clients, instance("i-aaa"), instance("i-bbb"))
    expect_stop(clients, "i-aaa")
    expect_stop(clients, "i-bbb")
    aws.stop_spend()


def test_stop_spend_keeps_going_when_one_instance_fails(clients):
    describe(clients, instance("i-spot"), instance("i-bbb"))
    clients["ec2"].add_client_error(
        "stop_instances", "UnsupportedOperation", expected_params={"InstanceIds": ["i-spot"]}
    )
    expect_stop(clients, "i-bbb")
    with pytest.raises(RuntimeError, match="i-spot"):
        aws.stop_spend()


def test_stop_spend_suspends_auto_scaling_groups_first(clients):
    describe(clients, instance("i-aaa", "web"), instance("i-bbb", "web"))
    clients["autoscaling"].add_response("suspend_processes", {}, {"AutoScalingGroupName": "web"})
    expect_stop(clients, "i-aaa")
    expect_stop(clients, "i-bbb")
    aws.stop_spend()


def test_stop_spend_still_stops_when_suspend_fails(clients):
    describe(clients, instance("i-aaa", "web"))
    clients["autoscaling"].add_client_error("suspend_processes", "AccessDenied")
    expect_stop(clients, "i-aaa")
    with pytest.raises(RuntimeError, match="web"):
        aws.stop_spend()


def test_stop_spend_dry_run_stops_nothing(clients, monkeypatch):
    monkeypatch.setattr(aws, "DRY_RUN", True)
    describe(clients, instance("i-aaa", "web"))
    aws.stop_spend()  # Stubber fails on any unexpected call


def test_stop_spend_with_no_tagged_instances(clients):
    clients["ec2"].add_response("describe_instances", {"Reservations": []}, DESCRIBE_PARAMS)
    aws.stop_spend()


@pytest.mark.parametrize(("spend", "stops"), [(10.0, False), (25.0, True)])
def test_main_stops_only_over_limit(monkeypatch, spend, stops):
    calls = []
    monkeypatch.setattr(aws, "LIMIT", 25.0)
    monkeypatch.setattr(aws, "read_spend", lambda: spend)
    monkeypatch.setattr(aws, "stop_spend", lambda: calls.append(True))
    aws.main()
    assert bool(calls) == stops

"""Stop tagged EC2 instances when this month's AWS bill reaches LIMIT.

Spend comes from the CloudWatch metric AWS/Billing EstimatedCharges, which is
the whole account's month-to-date total. It costs almost nothing to read,
unlike Cost Explorer, which charges $0.01 per request. See aws.md for setup.
"""

import logging
import os
from datetime import UTC, datetime, timedelta

import boto3
from botocore.exceptions import ClientError

LIMIT = float(os.environ.get("STOP_SPEND_LIMIT", "25"))
REGION = os.environ.get("STOP_SPEND_AWS_REGION", "us-east-1")
TAG_KEY = os.environ.get("STOP_SPEND_TAG", "stop-spend")
DRY_RUN = os.environ.get("STOP_SPEND_DRY_RUN") == "1"
# AWS puts this tag on every instance an Auto Scaling group launches.
ASG_TAG = "aws:autoscaling:groupName"

log = logging.getLogger("stop-spend.aws")


def read_spend() -> float:
    """Takes nothing. Returns month-to-date estimated charges in USD."""
    # Billing metrics live only in us-east-1, whatever region you run in.
    cloudwatch = boto3.client("cloudwatch", region_name="us-east-1")
    now = datetime.now(UTC)
    resp = cloudwatch.get_metric_statistics(
        Namespace="AWS/Billing",
        MetricName="EstimatedCharges",
        Dimensions=[{"Name": "Currency", "Value": "USD"}],
        StartTime=now - timedelta(days=2),
        EndTime=now,
        Period=6 * 60 * 60,
        Statistics=["Maximum"],
    )
    points = resp["Datapoints"]
    if not points:
        raise RuntimeError("No EstimatedCharges data. Are CloudWatch billing alerts on? See aws.md")
    # Use the newest point, not the largest: the metric resets to zero at the
    # start of each month, so the largest could still be last month's total.
    newest = max(points, key=lambda p: p["Timestamp"])
    return float(newest["Maximum"])


def too_much(spend: float, limit: float) -> bool:
    """Takes two numbers. Returns True if spend has reached the limit."""
    return spend >= limit


def stop_spend() -> None:
    """Takes nothing. Returns nothing. Stops running instances tagged TAG_KEY=true."""
    ec2 = boto3.client("ec2", region_name=REGION)
    pages = ec2.get_paginator("describe_instances").paginate(
        Filters=[
            {"Name": f"tag:{TAG_KEY}", "Values": ["true"]},
            {"Name": "instance-state-name", "Values": ["pending", "running"]},
        ]
    )
    instances = [i for page in pages for r in page["Reservations"] for i in r["Instances"]]
    if not instances:
        log.warning("No running instances in %s are tagged %s=true", REGION, TAG_KEY)
        return
    ids = [i["InstanceId"] for i in instances]
    tags = [t for i in instances for t in i.get("Tags", [])]
    groups = sorted({t["Value"] for t in tags if t["Key"] == ASG_TAG})
    if DRY_RUN:
        log.info("Dry run: would suspend groups [%s], stop [%s]", ", ".join(groups), ", ".join(ids))
        return
    failed = []
    # A group replaces stopped instances unless its processes are suspended first.
    autoscaling = boto3.client("autoscaling", region_name=REGION) if groups else None
    for group in groups:
        try:
            autoscaling.suspend_processes(AutoScalingGroupName=group)
            log.warning("Suspended Auto Scaling group %s", group)
        except ClientError as err:
            log.error("Could not suspend group %s: %s", group, err)
            failed.append(group)
    # One call per instance: a batch call can fail whole on one instance that
    # can't stop (a one-time Spot instance, say), and then stop nothing.
    for instance_id in ids:
        try:
            ec2.stop_instances(InstanceIds=[instance_id])
            log.warning("Stopped %s", instance_id)
        except ClientError as err:
            log.error("Could not stop %s: %s", instance_id, err)
            failed.append(instance_id)
    if failed:
        raise RuntimeError(f"Could not stop everything: {', '.join(failed)}")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    spend = read_spend()
    log.info("Spend $%.2f of $%.2f limit", spend, LIMIT)
    if too_much(spend, LIMIT):
        log.warning("Limit reached, stopping instances")
        stop_spend()


if __name__ == "__main__":
    main()

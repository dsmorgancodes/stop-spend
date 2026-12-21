# AWS

`aws.py` reads the account's month-to-date bill and stops every running EC2
instance tagged `stop-spend=true` once the bill reaches `STOP_SPEND_LIMIT`.

## What counts as spend

The script reads the CloudWatch metric `AWS/Billing` → `EstimatedCharges`
(dimension `Currency=USD`). That is the whole account's estimated charges for
the month, across all services and regions, not only EC2.

- AWS updates the metric a few times a day, so it lags real usage by hours.
- It only exists in `us-east-1`. The script always reads it from there.
- It resets at the start of each calendar month (UTC).

Cost Explorer (`ce:GetCostAndUsage`) is more precise, but each request costs
$0.01. An hourly cron would add about $7 a month to a $25 budget, so this script
doesn't use it.

## One-time setup

1. **Install the AWS dependency:** `uv sync --extra aws`.
2. **Turn on billing metrics.** In the Billing console, go to
   *Billing preferences* → *Alert preferences* and turn on
   *Receive CloudWatch billing alerts*. Until you do, the metric has no data
   and the script exits with an error. The first data point can take a few
   hours to appear.
3. **Tag the instances to stop** with `stop-spend` = `true`. Untagged instances
   are never touched. If an instance belongs to an Auto Scaling group, tag the
   group too, with *Tag new instances* checked so its instances get the tag
   (see [Auto Scaling groups](#auto-scaling-groups)).
4. **Give the script credentials** with only these permissions:

   ```json
   {
     "Version": "2012-10-17",
     "Statement": [
       { "Effect": "Allow", "Action": "cloudwatch:GetMetricStatistics", "Resource": "*" },
       { "Effect": "Allow", "Action": "ec2:DescribeInstances", "Resource": "*" },
       {
         "Effect": "Allow",
         "Action": ["ec2:StopInstances", "autoscaling:SuspendProcesses"],
         "Resource": "*",
         "Condition": { "StringEquals": { "aws:ResourceTag/stop-spend": "true" } }
       }
     ]
   }
   ```

   The condition means that even a bug in the script can't stop an instance
   or freeze a group you didn't tag. When the script runs on an EC2 instance,
   attach this policy to the instance's IAM role rather than storing access
   keys.

## Configuration

| Variable                 | Default      | Meaning                                 |
| ------------------------ | ------------ | --------------------------------------- |
| `STOP_SPEND_LIMIT`       | `25`         | Budget in USD                           |
| `STOP_SPEND_AWS_REGION`  | `us-east-1`  | Region where the instances run          |
| `STOP_SPEND_TAG`         | `stop-spend` | Tag key to look for (value `true`)      |
| `STOP_SPEND_DRY_RUN`     | unset        | `1` logs what would stop, stops nothing |

The script looks in one region. If you have tagged instances in several
regions, run one cron entry per region with a different
`STOP_SPEND_AWS_REGION`.

If you change `STOP_SPEND_TAG`, change the tag key in the IAM condition too.

## What stopping does

`StopInstances` shuts the instance down. EBS volumes and their data are kept,
and you can start the instance again later. While stopped you still pay for
EBS storage and Elastic IPs, but not for compute. Instance store volumes are
wiped.

The script stops instances one at a time. If one can't be stopped, it logs
the error, stops the rest, and then exits with an error so cron reports it.
One-time Spot instances are the usual case: AWS only lets you stop Spot
instances that came from a persistent Spot request.

Only EC2 instances are stopped. Other services that cost money, such as RDS,
NAT gateways or load balancers, keep running. The spend that triggers the stop
still includes them.

The script runs every hour, so it stops a tagged instance again if someone
starts it before the month resets. Untag it or raise the limit first.

If the script runs on one of the tagged instances, it stops itself last, which
is fine: there is nothing left for it to do.

### Auto Scaling groups

An Auto Scaling group treats a stopped instance as unhealthy and launches a
replacement, so stopping its instances alone doesn't stop the spend. The script
finds each tagged instance's group, from the `aws:autoscaling:groupName` tag AWS
adds, and suspends all of that group's processes before stopping the instances.
A suspended group doesn't launch, replace or terminate anything, and the
stopped instances keep their EBS volumes.

To bring a group back, resume its processes and start its instances:

```sh
aws autoscaling resume-processes --auto-scaling-group-name my-group
aws ec2 start-instances --instance-ids i-0123456789abcdef0
```

## Try it

```sh
STOP_SPEND_DRY_RUN=1 STOP_SPEND_LIMIT=0 .venv/bin/python aws/aws.py
```

A limit of `0` is always reached, so this shows which instances and groups
would stop.

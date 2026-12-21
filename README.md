# stop-spend

Small Python scripts that shut down a cloud service when its spend hits a budget you set.

There is one script for AWS and one for GCP. They work the same way: read the current spend, compare it to a limit, and if the limit is reached, turn the service off.

| Provider | Reads spend from                                  | Turns off                                      |
| -------- | ------------------------------------------------- | ---------------------------------------------- |
| [AWS](aws/aws.md) | CloudWatch `EstimatedCharges` (whole account) | EC2 instances tagged `stop-spend=true`, and suspends their Auto Scaling groups |
| [GCP](gcp/gcp.md) | The Cloud Billing export in BigQuery (one project) | The project's billing, which stops every paid service in it |


## Disclaimer

These scripts come from my own projects. I don't keep them updated. If a provider changes its API or billing behavior, a script may stop working, and it may fail without telling you. I can't be held responsible for your cloud bill. Test with a low limit before you rely on one, and keep the provider's own budget alerts turned on as well.

## How it works

Every script follows the skeleton in [`templates/money_faucet_off.py`](templates/money_faucet_off.py):

| Function        | Takes           | Returns       | Does                                   |
| --------------- | --------------- | ------------- | -------------------------------------- |
| `read_spend()`  | nothing         | the spend     | asks the provider what you've spent    |
| `too_much()`    | spend, limit    | `True`/`False`| compares spend to the limit            |
| `stop_spend()`  | nothing         | nothing       | spins the service down                 |
| `main()`        | nothing         | nothing       | ties the three together                |

Only `read_spend()` and `stop_spend()` differ between providers, because each one has its own SDK. The comparison logic is the same everywhere.

## Setup

You need Python 3.11 or newer and [uv](https://docs.astral.sh/uv/).

1. Clone the repo and install only the provider you need:

   ```sh
   git clone https://github.com/dsmorgancodes/stop-spend.git
   cd stop-spend
   uv sync --extra aws    # or --extra gcp
   ```

2. Follow the provider's notes ([AWS](aws/aws.md), [GCP](gcp/gcp.md)). Each one lists the exact permissions the script needs, so its credentials can't do anything else.
3. Set your budget with the `STOP_SPEND_LIMIT` environment variable (the default is `25`).
4. Do a dry run. `STOP_SPEND_DRY_RUN=1` logs what the script would stop without stopping it, and `STOP_SPEND_LIMIT=0` makes sure the limit is reached:

   ```sh
   STOP_SPEND_DRY_RUN=1 STOP_SPEND_LIMIT=0 .venv/bin/python aws/aws.py
   ```

5. Run it on a schedule with cron, for example once an hour while your service is live:

   ```
   0 * * * * STOP_SPEND_LIMIT=25 /path/to/stop-spend/.venv/bin/python /path/to/stop-spend/aws/aws.py
   ```

Cron runs jobs with almost no environment, so put every `STOP_SPEND_*` variable the script needs on the cron line itself. On GCP that includes `STOP_SPEND_GCP_PROJECT` and `STOP_SPEND_BILLING_TABLE`. Credentials need the same care. An EC2 instance role or a GCP VM's service account works from cron with no setup. Anywhere else, give the job credentials explicitly, such as `AWS_PROFILE` or `GOOGLE_APPLICATION_CREDENTIALS`.

The scripts log to stderr and exit non-zero on errors, such as missing credentials or missing billing data, so cron's mail or your log collector will show failures.

Because the scripts are small, you can run them on the same instance as your app. If that instance is the one running up the bill, the script that shuts it down is already there.

## Layout

```
stop-spend/
├── aws/         aws.py, aws.md
├── gcp/         gcp.py, gcp.md
├── templates/   money_faucet_off.py
└── tests/       unit tests, no cloud account needed
```

Each provider folder has the script and a short `.md` with notes that wouldn't fit in the script's comments.

## Design goals

- **Short.** Each script is about 100 lines, so you can read the whole thing before you run it.
- **Light.** A script runs briefly from cron and exits. It never stays running next to your app or uses memory between runs. You install only the SDK for your provider.
- **Provider-agnostic logic.** The script only cares how much you've spent. It doesn't care what the service does.

## Development

```sh
uv sync --all-extras   # install both providers' SDKs plus the dev tools
uv run pytest          # run the tests
uv run ruff check .    # lint
uv run ruff format .   # format
```

The tests never talk to a cloud provider. The AWS tests use botocore's `Stubber`, which checks every request against the real AWS API model. The GCP tests replace the Google clients with mocks. CI runs the tests and the linter on Python 3.11, 3.12 and 3.13.

## Limitations

- Billing data lags. Providers report spend minutes to hours late, so the shutdown can come after you pass the limit. Set `STOP_SPEND_LIMIT` below the amount you can actually afford.
- Cron only checks as often as you schedule it.
- Stopping a service can lose data or break dependents. Know what `stop_spend()` does before you run it.
- The AWS script stops EC2 only. Other services, such as RDS or NAT gateways, keep running and keep billing.

## Why Python and not Rust?

Nothing against Rust. Python is what I know best, and for a script that runs for a few seconds, the language's speed wasn't something I was considering while working. I may port these to Rust later.

## License

[MIT](LICENSE)

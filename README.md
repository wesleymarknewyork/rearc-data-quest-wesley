# Rearc Data Quest

This repository contains a complete Rearc Data Quest implementation for Parts 1 through 4.

It mirrors the BLS PR time-series dataset to S3, stores the Data USA population response as JSON, builds the required Pandas reports, and deploys an AWS pipeline that recomputes the report logic when the population JSON is refreshed.

## Submission Map

This repo is organized around the four quest parts:

- Part 1: BLS dataset sync source code is in `src/bls_sync.py`; public S3 outputs are `PublicDatasetListUrl` and `CurrentDataFileUrl`.
- Part 2: Data USA population JSON is also handled by `src/bls_sync.py`; the public S3 output is `PopulationJsonUrl`.
- Part 3: Pandas analysis and results are in `part3_analysis.ipynb`; shared report logic is in `src/report_analysis.py`.
- Part 4: AWS infrastructure and pipeline automation are in `template.yaml`; the operator script is `scripts/quest.sh`.

Current deployed links:

- Part 1 BLS dataset list: [PublicDatasetListUrl](https://amzn-s3-rearc-dataquest-wmark-2.s3.us-east-1.amazonaws.com/?list-type=2&prefix=bls/pr/)
- Part 1 BLS current data file: [CurrentDataFileUrl](https://amzn-s3-rearc-dataquest-wmark-2.s3.us-east-1.amazonaws.com/bls/pr/pr.data.0.Current)
- Part 2 Data USA population JSON: [PopulationJsonUrl](https://amzn-s3-rearc-dataquest-wmark-2.s3.us-east-1.amazonaws.com/datausa/population.json)

See [SUBMISSION.md](SUBMISSION.md) for the final pre-submit checklist.

AI assistance is documented in [docs/AI_USAGE.md](docs/AI_USAGE.md).

## Architecture

```text
EventBridge daily schedule
  -> Sync Lambda
     -> mirrors BLS PR files to S3
     -> writes datausa/population.json to S3
        -> S3 ObjectCreated notification
           -> SQS queue
              -> Report Lambda
                 -> recomputes Part 3 reports
                 -> logs results to CloudWatch
```

## Repository Layout

```text
src/
  bls_sync.py          Part 1 and Part 2 Lambda logic
  report_analysis.py   Shared Part 3 report calculations
  report_handler.py    SQS-triggered Lambda that logs Part 3 reports
tests/
  test_bls_sync.py
  test_report_analysis.py
scripts/
  quest.sh             Main deploy, run, verify, and logs script
part3_analysis.ipynb   Pandas notebook for Part 3
template.yaml          AWS SAM/CloudFormation infrastructure
quest.env.example      Local deployment config example
requirements.txt       Local notebook dependency
SUBMISSION.md          Submission checklist
docs/RUNBOOK.md        Operator runbook
```

## What It Builds

- Public S3 mirror of the BLS PR dataset under `bls/pr/`.
- Private S3 manifest used to detect new, changed, and removed BLS files.
- Public S3 object for `datausa/population.json`.
- Daily EventBridge schedule for the sync Lambda.
- S3 notification to SQS when the population JSON is written.
- SQS-triggered report Lambda that logs the Part 3 report results.
- Stack outputs for public URLs, S3 URIs, Lambda names, Lambda ARNs, queue URL, queue ARN, log groups, and schedule rule.

## Prerequisites

Install these locally before starting from a fresh clone:

- Git Bash on Windows, or any Bash-compatible shell.
- Python 3.10 or newer.
- AWS CLI v2.
- AWS credentials configured for the target account.
- A globally unique S3 bucket name for the data bucket.
- A globally unique S3 bucket name for the CloudFormation artifact bucket.
- Pandas for the notebook.
- VS Code, Jupyter, or another notebook runner for `part3_analysis.ipynb`.
- `curl` is optional, but useful for public URL checks.

Confirm AWS is working:

```bash
aws sts get-caller-identity
```

Install the local notebook dependency:

```bash
python -m pip install -r requirements.txt
```

## Configure

Copy the example environment file:

```bash
cp quest.env.example quest.env
```

Edit `quest.env`:

```bash
REGION=us-east-1
STACK_NAME=rearc-data-quest-part-1
ARTIFACT_BUCKET=amzn-s3-rearc-artifact-wmark
DATA_BUCKET=amzn-s3-rearc-dataquest-wmark-2
BLS_CONTACT_EMAIL=your-email@example.com
LOG_RETENTION_DAYS=30
```

`quest.env` is ignored by git. Keep account-specific values there instead of hardcoding them in the source files.

Optional values:

```bash
AWS_PROFILE=default
AWS_CLI="/c/Program Files/Amazon/AWSCLIV2/aws.exe"
PYTHON_BIN=python
```

On Windows, if `bash` opens WSL instead of Git Bash, run the script with:

```powershell
& "C:\Program Files\Git\bin\bash.exe" scripts/quest.sh all
```

## Run the Project

Use the operator script:

```bash
scripts/quest.sh all
```

That command:

1. Checks AWS identity and Python.
2. Runs unit tests.
3. Validates the notebook JSON.
4. Validates the CloudFormation template.
5. Creates the artifact bucket if needed.
6. Packages the Lambda source from `src/`.
7. Deploys `template.yaml`.
8. Invokes the sync Lambda once.
9. Applies Lambda log retention when log groups exist.
10. Verifies the public S3 URLs.
11. Checks the report queue depth.
12. Tails the report Lambda logs.

You can also run each step separately:

```bash
scripts/quest.sh validate
scripts/quest.sh deploy
scripts/quest.sh run
scripts/quest.sh retention
scripts/quest.sh verify
scripts/quest.sh logs
```

Use a different config file when needed:

```bash
scripts/quest.sh all --config my-quest.env
```

## Part 1: BLS Sync

`src/bls_sync.py` discovers files from:

```text
https://download.bls.gov/pub/time.series/pr/
```

It uploads new or changed files to S3 and deletes mirrored objects when the matching source file disappears. It uses a manifest object in S3 so unchanged files are skipped on the next run.

The public BLS output is available from these stack outputs:

- `PublicDatasetListUrl`
- `CurrentDataFileUrl`
- `DatasetPrefixS3Uri`
- `CurrentDataFileS3Uri`

## Part 2: Data USA JSON

The same sync Lambda fetches the Data USA population API and writes:

```text
s3://<data-bucket>/datausa/population.json
```

That single JSON object is publicly readable. The stack outputs are:

- `PopulationJsonUrl`
- `PopulationJsonS3Uri`

The rest of the `datausa/` prefix is not opened publicly by the bucket policy.

## Part 3: Pandas Analysis

Open and run:

```text
part3_analysis.ipynb
```

The notebook loads the public BLS and population JSON URLs, trims whitespace, filters out `Q05` annual-average rows for the quarterly report, and produces:

- Population mean and standard deviation for 2013 through 2018.
- Best year per BLS series based on summed quarterly values.
- Joined report for `series_id = PRS30006032` and `period = Q01` with population by year when available.

The Lambda pipeline does not run the notebook. It uses the shared plain Python calculations in `src/report_analysis.py` so the same report logic can run without Jupyter or Pandas in AWS.

## Part 4: AWS Pipeline

`template.yaml` creates the automated pipeline:

- Sync Lambda for Parts 1 and 2.
- EventBridge daily schedule.
- S3 notification for `datausa/population.json`.
- SQS queue for population JSON write events.
- Report Lambda that recomputes and logs Part 3 reports.
- IAM roles and scoped permissions.
- Public read policy for the BLS prefix and the single population JSON object.

The Lambda source upload is controlled by these SAM properties:

```yaml
CodeUri: src/
Handler: bls_sync.handler
```

and:

```yaml
CodeUri: src/
Handler: report_handler.handler
```

During deployment, `aws cloudformation package` uploads the local `src/` code to the artifact bucket and writes a generated `packaged.yaml`.

## Validation

Run local checks:

```bash
python -m unittest
python -m json.tool part3_analysis.ipynb
aws cloudformation validate-template --template-body file://template.yaml
```

After deployment:

```bash
scripts/quest.sh run
scripts/quest.sh verify
scripts/quest.sh logs
```

## Current Deployed Links

The current project config uses:

- BLS current data: `https://amzn-s3-rearc-dataquest-wmark-2.s3.us-east-1.amazonaws.com/bls/pr/pr.data.0.Current`
- Data USA population JSON: `https://amzn-s3-rearc-dataquest-wmark-2.s3.us-east-1.amazonaws.com/datausa/population.json`

For another deployment, use the CloudFormation stack outputs instead of these URLs.

## More Operations

See [docs/RUNBOOK.md](docs/RUNBOOK.md) for day-to-day commands and troubleshooting.

See [SUBMISSION.md](SUBMISSION.md) for the quest submission checklist.

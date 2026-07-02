# Runbook

Operational commands for the deployed Rearc Data Quest AWS pipeline.

Use [README.md](../README.md) for first-time setup and deployment.

## Load Local Config

Most commands assume `quest.env` exists and contains the deployed stack values:

```bash
REGION=us-east-1
STACK_NAME=rearc-data-quest-part-1
ARTIFACT_BUCKET=amzn-s3-rearc-artifact-wmark
DATA_BUCKET=amzn-s3-rearc-dataquest-wmark-2
BLS_CONTACT_EMAIL=your-email@example.com
```

The operator script loads `quest.env` automatically.

## Check AWS Identity

```bash
aws sts get-caller-identity
```

If this fails, fix local AWS credentials before running pipeline commands.

## View Stack Outputs

```bash
aws cloudformation describe-stacks \
  --stack-name rearc-data-quest-part-1 \
  --query "Stacks[0].Outputs" \
  --output table
```

Important outputs:

- `CurrentDataFileUrl`
- `PopulationJsonUrl`
- `PublicDatasetListUrl`
- `SyncFunctionName`
- `ReportFunctionName`
- `ReportQueueUrl`
- `SyncLogGroupName`
- `ReportLogGroupName`

## Run The Sync Lambda

Preferred:

```bash
scripts/quest.sh run
```

Manual:

```bash
SYNC_FUNCTION=$(aws cloudformation describe-stacks \
  --stack-name rearc-data-quest-part-1 \
  --query "Stacks[0].Outputs[?OutputKey=='SyncFunctionName'].OutputValue" \
  --output text)

aws lambda invoke \
  --function-name "$SYNC_FUNCTION" \
  response.json
```

Expected result:

- BLS files are synced under `bls/pr/`.
- `datausa/population.json` is written.
- S3 sends an ObjectCreated notification to SQS.
- Report Lambda recomputes and logs the Part 3 reports.

## Verify Public Data

Preferred:

```bash
scripts/quest.sh verify
```

Manual:

```bash
curl -I "https://amzn-s3-rearc-dataquest-wmark-2.s3.us-east-1.amazonaws.com/bls/pr/pr.data.0.Current"
curl -I "https://amzn-s3-rearc-dataquest-wmark-2.s3.us-east-1.amazonaws.com/datausa/population.json"
```

Both URLs should return a successful HTTP response without AWS credentials.

## Check Queue Depth

```bash
QUEUE_URL=$(aws cloudformation describe-stacks \
  --stack-name rearc-data-quest-part-1 \
  --query "Stacks[0].Outputs[?OutputKey=='ReportQueueUrl'].OutputValue" \
  --output text)

aws sqs get-queue-attributes \
  --queue-url "$QUEUE_URL" \
  --attribute-names ApproximateNumberOfMessages ApproximateNumberOfMessagesNotVisible ApproximateNumberOfMessagesDelayed
```

Expected result after the report Lambda runs:

```json
{
  "ApproximateNumberOfMessages": "0",
  "ApproximateNumberOfMessagesNotVisible": "0",
  "ApproximateNumberOfMessagesDelayed": "0"
}
```

## Tail Report Logs

Preferred:

```bash
scripts/quest.sh logs
```

Manual:

```bash
REPORT_FUNCTION=$(aws cloudformation describe-stacks \
  --stack-name rearc-data-quest-part-1 \
  --query "Stacks[0].Outputs[?OutputKey=='ReportFunctionName'].OutputValue" \
  --output text)

aws logs tail "/aws/lambda/$REPORT_FUNCTION" --since 1h --format short
```

Look for a log line beginning with:

```text
Part 3 reports for SQS message
```

## Apply Log Retention

```bash
scripts/quest.sh retention
```

Default retention is 30 days. Override it in `quest.env`:

```bash
LOG_RETENTION_DAYS=14
```

## Validate Before Redeploy

```bash
scripts/quest.sh validate
```

This runs:

- unit tests
- notebook JSON validation
- CloudFormation template validation

## Redeploy

```bash
scripts/quest.sh deploy
```

Use this after changes to:

- `template.yaml`
- files under `src/`
- Lambda environment variables or IAM policies

## Full Smoke Test

```bash
scripts/quest.sh validate
scripts/quest.sh deploy
scripts/quest.sh run
scripts/quest.sh retention
scripts/quest.sh verify
scripts/quest.sh logs
```

## Common Issues

`aws sts get-caller-identity` fails:

Configure AWS credentials or set `AWS_PROFILE` in `quest.env`.

Git Bash cannot find AWS CLI:

Add this to `quest.env`:

```bash
AWS_CLI="/c/Program Files/Amazon/AWSCLIV2/aws.exe"
```

`bash` opens WSL instead of Git Bash on Windows:

Run Git Bash directly:

```powershell
& "C:\Program Files\Git\bin\bash.exe" scripts/quest.sh verify
```

BLS sync returns 403:

Confirm `BLS_CONTACT_EMAIL` is set. The sync Lambda sends it in the `User-Agent`.

Population JSON is updated but no report logs appear:

Check queue depth first, then inspect the report Lambda logs. If the queue has messages, the Lambda event source mapping or permissions may be the issue.

Public URL returns 403:

Check the bucket policy in `template.yaml` and confirm the deployed stack output URL matches the current bucket.

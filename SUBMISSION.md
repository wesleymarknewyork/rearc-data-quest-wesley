# Submission Checklist

Use this checklist before sending the project.

## Part 1

- Source code: `src/bls_sync.py`
- Tests: `tests/test_bls_sync.py`
- Public BLS dataset list output: `PublicDatasetListUrl`
- Public current data file output: `CurrentDataFileUrl`
- Current deployed current data file:

```text
https://amzn-s3-rearc-dataquest-wmark-2.s3.us-east-1.amazonaws.com/bls/pr/pr.data.0.Current
```

## Part 2

- Source code: `src/bls_sync.py`
- Tests: `tests/test_bls_sync.py`
- Public population JSON output: `PopulationJsonUrl`
- Current deployed population JSON:

```text
https://amzn-s3-rearc-dataquest-wmark-2.s3.us-east-1.amazonaws.com/datausa/population.json
```

## Part 3

- Notebook: `part3_analysis.ipynb`
- Shared report logic: `src/report_analysis.py`
- Tests: `tests/test_report_analysis.py`

The notebook should show:

- Population summary for 2013 through 2018.
- Best year per BLS series.
- Joined `PRS30006032` and `Q01` report with population when available.

## Part 4

- Infrastructure source: `template.yaml`
- Operator script: `scripts/quest.sh`
- Report Lambda source: `src/report_handler.py`
- Report logic source: `src/report_analysis.py`

The deployed stack includes:

- Daily sync Lambda.
- S3 bucket for BLS and population JSON.
- S3 notification when `datausa/population.json` is written.
- SQS queue for the notification.
- Report Lambda that logs the Part 3 reports.

## Final Validation

Run:

```bash
scripts/quest.sh validate
scripts/quest.sh deploy
scripts/quest.sh run
scripts/quest.sh retention
scripts/quest.sh verify
scripts/quest.sh logs
```

Confirm:

- Unit tests pass.
- Notebook JSON validates.
- CloudFormation template validates.
- The BLS public URL opens without AWS credentials.
- The population JSON public URL opens without AWS credentials.
- The report queue drains after the report Lambda runs.
- CloudWatch logs contain the Part 3 report output.

## AI Usage

- Disclosure: `docs/AI_USAGE.md`

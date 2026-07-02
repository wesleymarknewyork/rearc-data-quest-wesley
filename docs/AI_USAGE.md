# AI Usage Disclosure

This project used AI as a reference, implementation, debugging, and documentation assistant. The code, infrastructure, notebook, tests, and AWS behavior were reviewed and validated during the project.

## AI Tool Used

- OpenAI Codex was used inside the local project workspace.

## Engineering Decisions I Drove

I used AI as a collaborator, but I directed the project structure, reviewed the quest requirements, made data interpretation decisions, requested tests and validation paths, and verified the deployed AWS behavior.

- I reviewed the BLS access policy and added a contact-based `User-Agent` so the pipeline follows BLS programmatic access guidance.
- I inspected the BLS period values and confirmed `Q05` is an annual average, not a quarter, so Report 2 only uses `Q01` through `Q04`.
- I requested unit tests that simulate S3 behavior locally instead of hitting real AWS during tests.
- I added a config-driven deployment pattern with `quest.env.example` so another user can clone the repo and supply their own AWS values.
- I added `scripts/quest.sh` to make validation, deployment, manual Lambda runs, public URL checks, SQS checks, log retention, and log inspection repeatable.
- I added public S3 output links near the top of the README so reviewers can quickly verify Parts 1 and 2.
- I separated the Part 3 notebook from the Lambda report logic so the notebook is easy to review while AWS can run plain Python without Jupyter or Pandas.
- I added CloudWatch log retention so deployed Lambda logs do not remain indefinitely. The default retention is 30 days.
- I added stack outputs for reviewer-facing links and operator-facing AWS resources.
- I organized the docs into README, runbook, submission checklist, and AI usage disclosure so each file has a clear purpose.
- I verified the deployed stack end to end by checking public S3 URLs, SQS queue depth, and Report Lambda logs.

## Inputs I Provided

I provided:

- The Rearc Data Quest README requirements.
- The expected public S3 bucket names, artifact bucket name, AWS region, stack name, and contact email.
- The desired approach for Part 3: use Pandas instead of Databricks or Spark.
- Questions about how to test sync behavior without contacting AWS.
- Direction to add tests for the sync and report behavior.
- Direction to create a local configuration pattern where deployment variables could be read from a file instead of hardcoded.
- Questions about how the Lambda, SQS, S3 notification, and CloudFormation pieces fit together.
- Feedback on documentation structure, especially keeping the README as the entry point and the runbook as an operations guide.

## What AI Helped Solve

AI helped with:

- Designing the BLS sync flow using a manifest to detect new, changed, unchanged, and deleted files.
- Creating unit tests with fake clients so tests do not make live AWS calls.
- Creating a local test environment that simulates AWS behavior without using real S3 during unit tests.
- Updating CloudFormation/SAM for public S3 access to the BLS prefix and the single Data USA JSON object.
- Creating the Part 3 notebook and matching Lambda report logic.
- Implementing the Part 4 pipeline:
  - daily EventBridge schedule
  - sync Lambda
  - S3 notification
  - SQS queue
  - report Lambda
  - CloudWatch logging
- Building `scripts/quest.sh` for validation, deployment, manual Lambda runs, verification, retention, and logs.

## Things AI Got Wrong Or Needed Correction

Some items needed correction during the project:

- Git Bash on Windows converted `/aws/lambda/...` log group paths before passing them to `aws.exe`; the script was updated to disable MSYS path conversion for AWS CLI calls.
- Part 3 initially needed clarification around `Q05`; it was confirmed as an annual average, not a fifth quarter.
- Report 3 needed clarification that rows should remain even when population is unavailable.
- The initial runbook overlapped too much with the README, so it was rewritten as an operations-only guide.
- The first documentation structure was too broad, so it was refined into separate reviewer, operator, submission, and AI usage docs.
- Part 4 initially needed clarification around whether AWS should run the notebook directly; the final design keeps the notebook as the submission artifact and uses plain Python report logic for Lambda.

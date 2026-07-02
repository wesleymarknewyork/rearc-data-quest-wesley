#!/usr/bin/env bash
set -euo pipefail

ACTION="all"
CONFIG_FILE="${CONFIG_FILE:-quest.env}"

load_config() {
  local file="$1"
  if [[ -f "$file" ]]; then
    set -a
    # shellcheck source=/dev/null
    source "$file"
    set +a
  fi
}

apply_defaults() {
  REGION="${REGION:-us-east-1}"
  STACK_NAME="${STACK_NAME:-rearc-data-quest-part-1}"
  ARTIFACT_BUCKET="${ARTIFACT_BUCKET:-}"
  DATA_BUCKET="${DATA_BUCKET:-}"
  BLS_CONTACT_EMAIL="${BLS_CONTACT_EMAIL:-${EMAIL:-}}"
  PROFILE="${AWS_PROFILE:-}"
  PACKAGED_TEMPLATE="${PACKAGED_TEMPLATE:-packaged.yaml}"
  RESPONSE_FILE="${RESPONSE_FILE:-response.json}"
  PYTHON_BIN="${PYTHON_BIN:-python}"
  LOG_RETENTION_DAYS="${LOG_RETENTION_DAYS:-30}"
}

if [[ -f "$CONFIG_FILE" ]]; then
  set -a
  # shellcheck source=/dev/null
  source "$CONFIG_FILE"
  set +a
fi

apply_defaults

usage() {
  cat <<'USAGE'
Run and verify the Rearc Data Quest pipeline.

Usage:
  scripts/quest.sh [validate|deploy|run|verify|retention|logs|all] [options]

Actions:
  validate    Run local tests, notebook JSON check, and CloudFormation validation
  deploy      Package and deploy the CloudFormation/SAM stack
  run         Invoke the sync Lambda once
  verify      Check public URLs and report queue depth
  retention   Apply CloudWatch log retention to Lambda log groups
  logs        Tail the report Lambda logs
  all         validate, deploy, run, retention, verify, logs

Options:
  --config FILE
  --artifact-bucket NAME
  --data-bucket NAME
  --email EMAIL
  --region REGION
  --stack-name NAME
  --profile PROFILE

Environment overrides:
  CONFIG_FILE  Config file to load, default quest.env
  AWS_CLI      Path to aws/aws.exe if it is not on PATH
  PYTHON_BIN   Python executable, default python
  LOG_RETENTION_DAYS  Lambda log retention, default 30
USAGE
}

if [[ $# -gt 0 && "$1" != --* ]]; then
  ACTION="$1"
  shift
fi

while [[ $# -gt 0 ]]; do
  case "$1" in
    --config)
      CONFIG_FILE="$2"
      if [[ -f "$CONFIG_FILE" ]]; then
        load_config "$CONFIG_FILE"
        apply_defaults
      else
        echo "Config file not found: $CONFIG_FILE" >&2
        exit 1
      fi
      shift 2
      ;;
    --artifact-bucket)
      ARTIFACT_BUCKET="$2"
      shift 2
      ;;
    --data-bucket)
      DATA_BUCKET="$2"
      shift 2
      ;;
    --email)
      BLS_CONTACT_EMAIL="$2"
      shift 2
      ;;
    --region)
      REGION="$2"
      shift 2
      ;;
    --stack-name)
      STACK_NAME="$2"
      shift 2
      ;;
    --profile)
      PROFILE="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown argument: $1" >&2
      usage
      exit 1
      ;;
  esac
done

AWS_ARGS=(--region "$REGION")
if [[ -n "$PROFILE" ]]; then
  AWS_ARGS+=(--profile "$PROFILE")
fi

resolve_aws() {
  if [[ -n "${AWS_CLI:-}" && -x "$AWS_CLI" ]]; then
    echo "$AWS_CLI"
    return
  fi
  if command -v aws >/dev/null 2>&1; then
    command -v aws
    return
  fi
  for candidate in \
    "/c/Program Files/Amazon/AWSCLIV2/aws.exe" \
    "/c/PROGRA~1/Amazon/AWSCLIV2/aws.exe"
  do
    if [[ -x "$candidate" ]]; then
      echo "$candidate"
      return
    fi
  done
  echo "AWS CLI not found. Install AWS CLI v2 or set AWS_CLI to aws.exe." >&2
  exit 1
}

AWS_BIN="$(resolve_aws)"

require_deploy_config() {
  local missing=()
  [[ -n "$ARTIFACT_BUCKET" ]] || missing+=("ARTIFACT_BUCKET")
  [[ -n "$DATA_BUCKET" ]] || missing+=("DATA_BUCKET")
  [[ -n "$BLS_CONTACT_EMAIL" ]] || missing+=("BLS_CONTACT_EMAIL")
  if [[ "${#missing[@]}" -gt 0 ]]; then
    echo "Missing required deploy config: ${missing[*]}" >&2
    echo "Copy quest.env.example to quest.env and fill in your values, or pass CLI options." >&2
    exit 1
  fi
}

aws_cli() {
  MSYS2_ARG_CONV_EXCL='*' "$AWS_BIN" "$@" "${AWS_ARGS[@]}"
}

stack_output() {
  local key="$1"
  local value
  value="$(aws_cli cloudformation describe-stacks \
    --stack-name "$STACK_NAME" \
    --query "Stacks[0].Outputs[?OutputKey=='${key}'].OutputValue" \
    --output text)"
  value="${value//$'\r'/}"
  printf '%s\n' "$value"
}

preflight() {
  echo "AWS CLI: $("$AWS_BIN" --version)"
  echo "Checking AWS identity..."
  aws_cli sts get-caller-identity >/dev/null
  echo "Checking Python..."
  "$PYTHON_BIN" --version
}

validate() {
  preflight
  echo "Running unit tests..."
  "$PYTHON_BIN" -m unittest
  echo "Validating notebook JSON..."
  "$PYTHON_BIN" -m json.tool part3_analysis.ipynb >/dev/null
  echo "Validating CloudFormation template..."
  aws_cli cloudformation validate-template --template-body file://template.yaml >/dev/null
  echo "Validation passed."
}

deploy() {
  require_deploy_config
  preflight
  echo "Ensuring artifact bucket exists: $ARTIFACT_BUCKET"
  if ! aws_cli s3api head-bucket --bucket "$ARTIFACT_BUCKET" >/dev/null 2>&1; then
    aws_cli s3 mb "s3://$ARTIFACT_BUCKET"
  fi

  echo "Packaging Lambda code..."
  aws_cli cloudformation package \
    --template-file template.yaml \
    --s3-bucket "$ARTIFACT_BUCKET" \
    --output-template-file "$PACKAGED_TEMPLATE"

  echo "Deploying stack: $STACK_NAME"
  aws_cli cloudformation deploy \
    --template-file "$PACKAGED_TEMPLATE" \
    --stack-name "$STACK_NAME" \
    --capabilities CAPABILITY_IAM CAPABILITY_AUTO_EXPAND \
    --parameter-overrides \
      BucketName="$DATA_BUCKET" \
      BlsContactEmail="$BLS_CONTACT_EMAIL"

  echo "Stack outputs:"
  aws_cli cloudformation describe-stacks \
    --stack-name "$STACK_NAME" \
    --query "Stacks[0].Outputs" \
    --output table
}

run_once() {
  preflight
  local sync_function
  sync_function="$(stack_output SyncFunctionName)"
  echo "Invoking sync Lambda: $sync_function"
  aws_cli lambda invoke \
    --function-name "$sync_function" \
    "$RESPONSE_FILE" >/dev/null
  cat "$RESPONSE_FILE"
  echo
}

check_url() {
  local label="$1"
  local url="$2"
  echo "Checking $label: $url"
  if command -v curl >/dev/null 2>&1; then
    curl -fsSI "$url" >/dev/null
  elif command -v curl.exe >/dev/null 2>&1; then
    curl.exe -fsSI --ssl-no-revoke "$url" >/dev/null
  else
    echo "curl not found; skipping $label HTTP check"
  fi
}

verify() {
  preflight
  local current_data_url population_json_url queue_url
  current_data_url="$(stack_output CurrentDataFileUrl)"
  population_json_url="$(stack_output PopulationJsonUrl)"
  queue_url="$(stack_output ReportQueueUrl)"

  check_url "BLS current data file" "$current_data_url"
  check_url "Data USA population JSON" "$population_json_url"

  echo "Checking report queue depth..."
  aws_cli sqs get-queue-attributes \
    --queue-url "$queue_url" \
    --attribute-names ApproximateNumberOfMessages ApproximateNumberOfMessagesNotVisible ApproximateNumberOfMessagesDelayed
}

logs() {
  preflight
  local report_function
  report_function="$(stack_output ReportFunctionName)"
  echo "Tailing report Lambda logs: $report_function"
  aws_cli logs tail "/aws/lambda/$report_function" --since 1h --format short
}

set_retention_for_log_group() {
  local log_group="$1"
  local existing
  existing="$(aws_cli logs describe-log-groups \
    --log-group-name-prefix "$log_group" \
    --query "logGroups[?logGroupName=='${log_group}'].logGroupName" \
    --output text)"
  existing="${existing//$'\r'/}"

  if [[ "$existing" == "$log_group" ]]; then
    echo "Setting $LOG_RETENTION_DAYS-day retention on $log_group"
    aws_cli logs put-retention-policy \
      --log-group-name "$log_group" \
      --retention-in-days "$LOG_RETENTION_DAYS"
  else
    echo "Log group not created yet: $log_group"
  fi
}

retention() {
  preflight
  local sync_function report_function
  sync_function="$(stack_output SyncFunctionName)"
  report_function="$(stack_output ReportFunctionName)"
  set_retention_for_log_group "/aws/lambda/$sync_function"
  set_retention_for_log_group "/aws/lambda/$report_function"
}

case "$ACTION" in
  validate)
    validate
    ;;
  deploy)
    deploy
    ;;
  run)
    run_once
    ;;
  verify)
    verify
    ;;
  logs)
    logs
    ;;
  retention)
    retention
    ;;
  all)
    require_deploy_config
    validate
    deploy
    run_once
    sleep 20
    retention
    verify
    logs
    ;;
  -h|--help|help)
    usage
    ;;
  *)
    echo "Unknown action: $ACTION" >&2
    usage
    exit 1
    ;;
esac

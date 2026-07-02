from __future__ import annotations

import json
import logging
import os
from typing import Any

try:
    from report_analysis import build_reports
except ImportError:
    from src.report_analysis import build_reports

logger = logging.getLogger()
logger.setLevel(os.getenv("LOG_LEVEL", "INFO"))


def handler(event: dict[str, Any], context: object) -> dict[str, int]:
    s3_client = make_s3_client()
    bucket_name = require_env("BUCKET_NAME")
    bls_data_key = require_env("BLS_DATA_KEY")
    population_json_key = require_env("POPULATION_JSON_KEY")
    records = event.get("Records", [])

    messages_processed = 0
    for record in records:
        bls_text = read_s3_text(s3_client, bucket_name, bls_data_key)
        population_text = read_s3_text(s3_client, bucket_name, population_json_key)
        reports = build_reports(bls_text, population_text)
        logger.info(
            "Part 3 reports for SQS message %s: %s",
            record.get("messageId", "unknown"),
            json.dumps(reports, sort_keys=True),
        )
        messages_processed += 1

    return {"messages_processed": messages_processed}


def make_s3_client() -> Any:
    import boto3

    return boto3.client("s3")


def read_s3_text(s3_client: Any, bucket_name: str, key: str) -> str:
    response = s3_client.get_object(Bucket=bucket_name, Key=key)
    return response["Body"].read().decode("utf-8")


def require_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise ValueError(f"Missing required environment variable: {name}")
    return value

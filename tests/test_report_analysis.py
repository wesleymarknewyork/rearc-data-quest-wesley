from __future__ import annotations

import json
import os
import unittest
from io import BytesIO
from typing import Any
from unittest.mock import patch

from src import report_handler
from src.report_analysis import build_reports


BLS_TEXT = """ series_id \tyear\t period \tvalue\tfootnote_codes
 AAA \t2020\t Q01 \t1.0\t
 AAA \t2020\t Q02 \t1.0\t
 AAA \t2020\t Q03 \t1.0\t
 AAA \t2020\t Q04 \t1.0\t
 AAA \t2020\t Q05 \t999.0\t
 AAA \t2021\t Q01 \t2.0\t
 AAA \t2021\t Q02 \t2.0\t
 AAA \t2021\t Q03 \t2.0\t
 AAA \t2021\t Q04 \t2.0\t
 PRS30006032 \t2012\t Q01 \t1.5\t
 PRS30006032 \t2013\t Q01 \t2.5\t
"""

POPULATION_TEXT = json.dumps(
    {
        "data": [
            {"Year": "2013", "Population": "100.0"},
            {"Year": "2014", "Population": "200"},
            {"Year": "2019", "Population": "999"},
        ]
    }
)


class FakeS3:
    def __init__(self, objects: dict[str, bytes]) -> None:
        self.objects = objects

    def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:
        return {"Body": BytesIO(self.objects[Key])}


class ReportAnalysisTests(unittest.TestCase):
    def test_build_reports_matches_part_3_logic(self) -> None:
        reports = build_reports(BLS_TEXT, POPULATION_TEXT)

        self.assertEqual(
            reports["population_summary"],
            {
                "start_year": 2013,
                "end_year": 2018,
                "mean_population": 150.0,
                "std_population": 50.0,
            },
        )
        self.assertIn(
            {"series_id": "AAA", "best_year": 2021, "summed_value": 8.0},
            reports["best_year_report"],
        )
        self.assertEqual(
            reports["target_report"],
            [
                {
                    "series_id": "PRS30006032",
                    "year": 2012,
                    "period": "Q01",
                    "value": 1.5,
                    "Population": None,
                },
                {
                    "series_id": "PRS30006032",
                    "year": 2013,
                    "period": "Q01",
                    "value": 2.5,
                    "Population": 100,
                },
            ],
        )

    def test_report_handler_logs_reports_for_sqs_message(self) -> None:
        s3 = FakeS3(
            {
                "bls/pr/pr.data.0.Current": BLS_TEXT.encode("utf-8"),
                "datausa/population.json": POPULATION_TEXT.encode("utf-8"),
            }
        )
        event = {"Records": [{"messageId": "msg-1", "body": "{}"}]}

        with (
            patch.object(report_handler, "make_s3_client", return_value=s3),
            patch.dict(
                os.environ,
                {
                    "BUCKET_NAME": "bucket",
                    "BLS_DATA_KEY": "bls/pr/pr.data.0.Current",
                    "POPULATION_JSON_KEY": "datausa/population.json",
                },
            ),
            self.assertLogs(level="INFO") as logs,
        ):
            result = report_handler.handler(event, object())

        self.assertEqual(result, {"messages_processed": 1})
        self.assertIn("Part 3 reports for SQS message msg-1", logs.output[0])
        self.assertIn('"mean_population": 150.0', logs.output[0])


if __name__ == "__main__":
    unittest.main()

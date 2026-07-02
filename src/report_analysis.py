from __future__ import annotations

import csv
import json
import statistics
from io import StringIO
from typing import Any

QUARTER_PERIODS = {"Q01", "Q02", "Q03", "Q04"}
TARGET_SERIES_ID = "PRS30006032"
TARGET_PERIOD = "Q01"


def build_reports(bls_text: str, population_text: str) -> dict[str, object]:
    bls_rows = parse_bls_rows(bls_text)
    population_rows = parse_population_rows(population_text)
    return {
        "population_summary": population_summary(population_rows),
        "best_year_report": best_year_report(bls_rows),
        "target_report": target_report(bls_rows, population_rows),
    }


def parse_bls_rows(bls_text: str) -> list[dict[str, object]]:
    reader = csv.DictReader(StringIO(bls_text), delimiter="\t")
    rows: list[dict[str, object]] = []
    for raw_row in reader:
        row = {trim_text(key): trim_text(value) for key, value in raw_row.items() if key is not None}
        rows.append(
            {
                "series_id": row["series_id"],
                "year": int(row["year"]),
                "period": row["period"],
                "value": float(row["value"]),
            }
        )
    return rows


def parse_population_rows(population_text: str) -> list[dict[str, int]]:
    payload = json.loads(population_text)
    records = payload["data"]
    rows: list[dict[str, int]] = []
    for raw_row in records:
        row = {trim_text(key): trim_text(value) for key, value in raw_row.items()}
        rows.append(
            {
                "Year": int(row["Year"]),
                "Population": int(float(row["Population"])),
            }
        )
    return rows


def population_summary(population_rows: list[dict[str, int]]) -> dict[str, float | int]:
    populations = [
        row["Population"]
        for row in population_rows
        if 2013 <= row["Year"] <= 2018
    ]
    return {
        "start_year": 2013,
        "end_year": 2018,
        "mean_population": round(statistics.fmean(populations), 3),
        "std_population": round(statistics.pstdev(populations), 3),
    }


def best_year_report(bls_rows: list[dict[str, object]]) -> list[dict[str, object]]:
    annual_values: dict[tuple[str, int], float] = {}
    for row in bls_rows:
        period = str(row["period"])
        if period not in QUARTER_PERIODS:
            continue
        key = (str(row["series_id"]), int(row["year"]))
        annual_values[key] = annual_values.get(key, 0.0) + float(row["value"])

    best_by_series: dict[str, dict[str, object]] = {}
    for (series_id, year), summed_value in annual_values.items():
        current = best_by_series.get(series_id)
        if current is None or summed_value > float(current["summed_value"]) or (
            summed_value == float(current["summed_value"]) and year < int(current["best_year"])
        ):
            best_by_series[series_id] = {
                "series_id": series_id,
                "best_year": year,
                "summed_value": round(summed_value, 3),
            }

    return sorted(
        best_by_series.values(),
        key=lambda row: (str(row["series_id"]), int(row["best_year"])),
    )


def target_report(
    bls_rows: list[dict[str, object]],
    population_rows: list[dict[str, int]],
) -> list[dict[str, object]]:
    population_by_year = {row["Year"]: row["Population"] for row in population_rows}
    rows = [
        {
            "series_id": str(row["series_id"]),
            "year": int(row["year"]),
            "period": str(row["period"]),
            "value": float(row["value"]),
            "Population": population_by_year.get(int(row["year"])),
        }
        for row in bls_rows
        if row["series_id"] == TARGET_SERIES_ID and row["period"] == TARGET_PERIOD
    ]
    return sorted(rows, key=lambda row: (str(row["series_id"]), int(row["year"])))


def trim_text(value: Any) -> str:
    return "" if value is None else str(value).strip()

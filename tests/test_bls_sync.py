from __future__ import annotations

import hashlib
import json
import unittest
from io import BytesIO
from typing import Any
from unittest.mock import patch

from src import bls_sync
from src.bls_sync import (
    PopulationConfig,
    SyncConfig,
    discover_bls_files,
    load_manifest,
    sync_bls_dataset,
    sync_population_dataset,
)


class MissingObject(Exception):
    def __init__(self) -> None:
        self.response = {"Error": {"Code": "NoSuchKey"}}


class FakeS3:
    def __init__(self, objects: dict[str, bytes] | None = None) -> None:
        self.objects = objects or {}
        self.puts: list[str] = []
        self.put_kwargs: dict[str, dict[str, object]] = {}
        self.deleted: list[str] = []

    def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:
        if Key not in self.objects:
            raise MissingObject()
        return {"Body": BytesIO(self.objects[Key])}

    def put_object(self, Bucket: str, Key: str, Body: bytes, **kwargs: object) -> None:
        self.objects[Key] = Body
        self.puts.append(Key)
        self.put_kwargs[Key] = kwargs

    def delete_objects(self, Bucket: str, Delete: dict[str, Any]) -> None:
        for item in Delete["Objects"]:
            key = item["Key"]
            self.objects.pop(key, None)
            self.deleted.append(key)

    def get_paginator(self, name: str) -> "FakeS3":
        return self

    def paginate(self, Bucket: str, Prefix: str) -> list[dict[str, Any]]:
        contents = [{"Key": key} for key in sorted(self.objects) if key.startswith(Prefix)]
        return [{"Contents": contents}]


class BlsSyncTests(unittest.TestCase):
    # Part 1: finds BLS files from the source page.
    def test_discovers_files_from_directory_links(self) -> None:
        html = """
        <a href="?C=N;O=D">Name</a>
        <a href="../">Parent Directory</a>
        <a href="pr.area">pr.area</a>
        <a href="pr.data.0.Current">pr.data.0.Current</a>
        <a href="nested/">nested</a>
        """

        files = discover_bls_files(html, "https://download.bls.gov/pub/time.series/pr/")

        self.assertEqual([file.name for file in files], ["pr.area", "pr.data.0.Current"])
        self.assertEqual(
            files[1].url,
            "https://download.bls.gov/pub/time.series/pr/pr.data.0.Current",
        )

    # Part 1: uploads new files, skips unchanged files, and deletes removed files.
    def test_sync_uploads_changed_files_skips_unchanged_and_deletes_removed(self) -> None:
        old_body = b"old"
        unchanged_body = b"same"
        changed_body = b"changed"
        manifest = {
            "version": 1,
            "files": {
                "a.txt": {
                    "source_url": "https://example.test/a.txt",
                    "source_size": len(unchanged_body),
                    "source_modified": "2024-01-01T00:00:00+00:00",
                    "sha256": hashlib.sha256(unchanged_body).hexdigest(),
                    "s3_key": "bls/pr/a.txt",
                },
                "old.txt": {
                    "source_url": "https://example.test/old.txt",
                    "source_size": len(old_body),
                    "source_modified": "2024-01-01T00:00:00+00:00",
                    "sha256": hashlib.sha256(old_body).hexdigest(),
                    "s3_key": "bls/pr/old.txt",
                },
            },
        }
        s3 = FakeS3(
            {
                "_state/bls-pr-manifest.json": json.dumps(manifest).encode("utf-8"),
                "bls/pr/a.txt": unchanged_body,
                "bls/pr/old.txt": old_body,
            }
        )
        config = SyncConfig(
            bucket_name="bucket",
            dataset_prefix="bls/pr/",
            manifest_key="_state/bls-pr-manifest.json",
            contact_email="owner@example.com",
            source_url="https://example.test/",
        )

        def fetch_url(url: str, user_agent: str) -> tuple[bytes, dict[str, str]]:
            if user_agent != "rearc-data-quest-part-1/1.0 (owner@example.com)":
                raise AssertionError(f"unexpected User-Agent {user_agent}")
            if url == "https://example.test/":
                return b'<a href="a.txt">a</a><a href="b.txt">b</a>', {}
            if url == "https://example.test/b.txt":
                return changed_body, {"Last-Modified": "Tue, 02 Jan 2024 00:00:00 GMT"}
            raise AssertionError(f"unexpected GET {url}")

        def fetch_head(url: str, user_agent: str) -> dict[str, str]:
            if url == "https://example.test/a.txt":
                return {
                    "Content-Length": str(len(unchanged_body)),
                    "Last-Modified": "Mon, 01 Jan 2024 00:00:00 GMT",
                }
            if url == "https://example.test/b.txt":
                return {
                    "Content-Length": str(len(changed_body)),
                    "Last-Modified": "Tue, 02 Jan 2024 00:00:00 GMT",
                }
            raise AssertionError(f"unexpected HEAD {url}")

        counts = sync_bls_dataset(s3, config, fetch_url, fetch_head)

        self.assertEqual(counts.discovered, 2)
        self.assertEqual(counts.uploaded, 1)
        self.assertEqual(counts.skipped, 1)
        self.assertEqual(counts.deleted, 1)
        self.assertEqual(counts.failed, 0)
        self.assertIn("bls/pr/b.txt", s3.puts)
        self.assertNotIn("bls/pr/a.txt", s3.puts)
        self.assertEqual(s3.deleted, ["bls/pr/old.txt"])

    # Part 1: starts with an empty manifest when no previous sync exists.
    def test_load_manifest_returns_empty_manifest_when_missing(self) -> None:
        manifest = load_manifest(FakeS3(), "bucket", "_state/bls-pr-manifest.json")

        self.assertEqual(manifest, {"version": 1, "files": {}})

    # Part 2: saves the Data USA population response to S3.
    def test_sync_population_dataset_writes_json_to_s3(self) -> None:
        payload = {
            "data": [
                {"Year": "2018", "Population": 327167439},
                {"Year": "2017", "Population": 325122128},
            ]
        }
        s3 = FakeS3()
        config = PopulationConfig(
            bucket_name="bucket",
            population_api_url="https://example.test/population",
            population_json_key="datausa/population.json",
        )

        def fetch_url(url: str, user_agent: str) -> tuple[bytes, dict[str, str]]:
            self.assertEqual(url, "https://example.test/population")
            self.assertEqual(user_agent, bls_sync.POPULATION_USER_AGENT)
            return json.dumps(payload).encode("utf-8"), {}

        result = sync_population_dataset(s3, config, fetch_url)

        self.assertEqual(result.source_url, "https://example.test/population")
        self.assertEqual(result.s3_key, "datausa/population.json")
        self.assertEqual(result.record_count, 2)
        self.assertEqual(result.uploaded, 1)
        self.assertIn("datausa/population.json", s3.puts)
        self.assertEqual(json.loads(s3.objects["datausa/population.json"].decode("utf-8")), payload)
        self.assertEqual(s3.put_kwargs["datausa/population.json"]["ContentType"], "application/json")
        self.assertEqual(
            s3.put_kwargs["datausa/population.json"]["Metadata"],
            {
                "source-url": "https://example.test/population",
                "sha256": bls_sync.hashlib.sha256(s3.objects["datausa/population.json"]).hexdigest(),
                "record-count": "2",
            },
        )

    # Part 1 + Part 2: Lambda handler runs both sync steps.
    def test_handler_returns_part1_and_part2_results(self) -> None:
        s3 = FakeS3()
        bls_config = SyncConfig(
            bucket_name="bucket",
            dataset_prefix="bls/pr/",
            manifest_key="_state/bls-pr-manifest.json",
            contact_email="owner@example.com",
            source_url="https://example.test/",
        )
        population_config = PopulationConfig(
            bucket_name="bucket",
            population_api_url="https://example.test/population",
            population_json_key="datausa/population.json",
        )
        bls_counts = bls_sync.SyncCounts(discovered=2, uploaded=1, skipped=1, deleted=0, failed=0)
        population_result = bls_sync.PopulationSyncResult(
            source_url="https://example.test/population",
            s3_key="datausa/population.json",
            record_count=2,
            uploaded=1,
        )

        with (
            patch.object(bls_sync, "make_s3_client", return_value=s3),
            patch.object(bls_sync, "config_from_env", return_value=bls_config),
            patch.object(bls_sync, "population_config_from_env", return_value=population_config),
            patch.object(bls_sync, "sync_bls_dataset", return_value=bls_counts) as sync_bls,
            patch.object(bls_sync, "sync_population_dataset", return_value=population_result) as sync_population,
        ):
            result = bls_sync.handler({}, object())

        sync_bls.assert_called_once_with(s3, bls_config)
        sync_population.assert_called_once_with(s3, population_config)
        self.assertEqual(
            result,
            {
                "part1": {"discovered": 2, "uploaded": 1, "skipped": 1, "deleted": 0, "failed": 0},
                "part2": {
                    "source_url": "https://example.test/population",
                    "s3_key": "datausa/population.json",
                    "record_count": 2,
                    "uploaded": 1,
                },
            },
        )


if __name__ == "__main__":
    unittest.main()

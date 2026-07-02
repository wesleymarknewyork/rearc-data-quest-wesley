from __future__ import annotations

import hashlib
import json
import logging
import os
import posixpath
from dataclasses import asdict, dataclass
from datetime import timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from typing import Any, Callable, Mapping
from urllib.parse import unquote, urljoin, urlparse
from urllib.request import Request, urlopen

logger = logging.getLogger()
logger.setLevel(os.getenv("LOG_LEVEL", "INFO"))

# BLS folder to mirror into S3.
BLS_SOURCE_URL = "https://download.bls.gov/pub/time.series/pr/"
POPULATION_API_URL = (
    "https://api.datausa.io/tesseract/data.jsonrecords"
    "?cube=acs_yg_total_population_5&drilldowns=Nation%2CYear&measures=Population"
)
POPULATION_JSON_KEY = "datausa/population.json"
POPULATION_USER_AGENT = "rearc-data-quest-part-2/1.0"


# These records store one snapshot of sync data.
@dataclass(frozen=True)
class SourceFile:
    # One file found in the BLS listing.
    name: str
    url: str
    source_size: int | None = None
    source_modified: str | None = None


@dataclass(frozen=True)
class SyncConfig:
    # Settings for one BLS sync run.
    bucket_name: str
    dataset_prefix: str
    manifest_key: str
    contact_email: str
    source_url: str

    @property
    def user_agent(self) -> str:
        # BLS asks automated clients to identify themselves.
        return f"rearc-data-quest-part-1/1.0 ({self.contact_email})"


@dataclass(frozen=True)
class PopulationConfig:
    bucket_name: str
    population_api_url: str
    population_json_key: str


@dataclass(frozen=True)
class SyncCounts:
    # Counts returned after a sync run.
    discovered: int
    uploaded: int
    skipped: int
    deleted: int
    failed: int


@dataclass(frozen=True)
class PopulationSyncResult:
    source_url: str
    s3_key: str
    record_count: int | None
    uploaded: int


class DirectoryLinkParser(HTMLParser):
    # Pull links from the BLS HTML directory page.
    def __init__(self) -> None:
        super().__init__()
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a":
            return
        for name, value in attrs:
            if name.lower() == "href" and value:
                self.hrefs.append(value)


FetchUrl = Callable[[str, str], tuple[bytes, dict[str, str]]]
FetchHead = Callable[[str, str], dict[str, str]]


def handler(event: dict[str, object], context: object) -> dict[str, object]:
    # Lambda starts here.
    s3_client = make_s3_client()
    bls_counts = sync_bls_dataset(s3_client, config_from_env())
    population_result = sync_population_dataset(s3_client, population_config_from_env())
    result = {"part1": asdict(bls_counts), "part2": asdict(population_result)}
    logger.info("Daily sync completed: %s", json.dumps(result, sort_keys=True))
    return result


def make_s3_client() -> Any:
    import boto3

    return boto3.client("s3")


def config_from_env() -> SyncConfig:
    # Read settings from Lambda environment variables.
    return SyncConfig(
        bucket_name=require_env("BUCKET_NAME"),
        dataset_prefix=normalize_prefix(os.getenv("DATASET_PREFIX", "bls/pr/")),
        manifest_key=os.getenv("MANIFEST_KEY", "_state/bls-pr-manifest.json"),
        contact_email=require_env("BLS_CONTACT_EMAIL"),
        source_url=ensure_trailing_slash(os.getenv("BLS_SOURCE_URL", BLS_SOURCE_URL)),
    )


def population_config_from_env() -> PopulationConfig:
    return PopulationConfig(
        bucket_name=require_env("BUCKET_NAME"),
        population_api_url=os.getenv("POPULATION_API_URL", POPULATION_API_URL),
        population_json_key=os.getenv("POPULATION_JSON_KEY", POPULATION_JSON_KEY),
    )


def require_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise ValueError(f"Missing required environment variable: {name}")
    return value


def normalize_prefix(prefix: str) -> str:
    if not prefix:
        return ""
    return prefix if prefix.endswith("/") else f"{prefix}/"


def ensure_trailing_slash(value: str) -> str:
    return value if value.endswith("/") else f"{value}/"


def sync_bls_dataset(
    s3_client: Any,
    config: SyncConfig,
    fetch_url_fn: FetchUrl | None = None,
    fetch_head_fn: FetchHead | None = None,
) -> SyncCounts:
    # Compare BLS with S3, then upload, skip, or delete files.
    fetch_url_fn = fetch_url if fetch_url_fn is None else fetch_url_fn
    fetch_head_fn = fetch_head if fetch_head_fn is None else fetch_head_fn

    # The manifest remembers files from the last run.
    manifest = load_manifest(s3_client, config.bucket_name, config.manifest_key)
    manifest_files = manifest.get("files", {})
    if not isinstance(manifest_files, dict):
        manifest_files = {}

    # Read the current BLS files and current S3 files.
    listing_body, _ = fetch_url_fn(config.source_url, config.user_agent)
    source_files = discover_bls_files(listing_body.decode("utf-8"), config.source_url)
    existing_keys = set(list_s3_keys(s3_client, config.bucket_name, config.dataset_prefix))
    source_keys = {dataset_key(config.dataset_prefix, source_file.name) for source_file in source_files}

    # Build fresh state for this run.
    next_manifest_files: dict[str, dict[str, object]] = {}
    uploaded = 0
    skipped = 0
    failed = 0

    for source_file in source_files:
        entry = manifest_files.get(source_file.name, {})
        if not isinstance(entry, dict):
            entry = {}

        try:
            key = dataset_key(config.dataset_prefix, source_file.name)

            # HEAD checks metadata without downloading the file.
            source_file = source_file_with_optional_head(source_file, fetch_head_fn, config.user_agent)

            if manifest_entry_matches_source(entry, source_file, key, existing_keys):
                next_manifest_files[source_file.name] = dict(entry)
                skipped += 1
                continue

            # Download when the file is new or changed.
            body, headers = fetch_url_fn(source_file.url, config.user_agent)
            source_file = source_file_with_get_headers(source_file, headers, len(body))
            sha256 = hashlib.sha256(body).hexdigest()

            if entry.get("sha256") == sha256 and key in existing_keys:
                next_manifest_files[source_file.name] = manifest_entry(source_file, key, sha256)
                skipped += 1
                continue

            s3_client.put_object(
                Bucket=config.bucket_name,
                Key=key,
                Body=body,
                ContentType="text/plain; charset=utf-8",
                Metadata=s3_metadata(source_file, sha256),
            )
            next_manifest_files[source_file.name] = manifest_entry(source_file, key, sha256)
            uploaded += 1
        except Exception:
            logger.exception("Failed to sync BLS source file: %s", source_file.url)
            if entry:
                next_manifest_files[source_file.name] = dict(entry)
            failed += 1

    # Delete S3 files that disappeared from BLS.
    deleted = delete_removed_dataset_objects(
        s3_client,
        config.bucket_name,
        existing_keys - source_keys,
    )

    # Save state for the next run.
    save_manifest(
        s3_client,
        config.bucket_name,
        config.manifest_key,
        {
            "version": 1,
            "source_url": config.source_url,
            "dataset_prefix": config.dataset_prefix,
            "files": next_manifest_files,
        },
    )

    counts = SyncCounts(
        discovered=len(source_files),
        uploaded=uploaded,
        skipped=skipped,
        deleted=deleted,
        failed=failed,
    )
    logger.info("BLS sync counts: %s", json.dumps(asdict(counts), sort_keys=True))
    if failed:
        raise RuntimeError(f"BLS sync failed for {failed} file(s)")
    return counts


def sync_population_dataset(
    s3_client: Any,
    config: PopulationConfig,
    fetch_url_fn: FetchUrl | None = None,
) -> PopulationSyncResult:
    fetch_url_fn = fetch_url if fetch_url_fn is None else fetch_url_fn

    body, _ = fetch_url_fn(config.population_api_url, POPULATION_USER_AGENT)
    payload = json.loads(body.decode("utf-8"))
    serialized = json.dumps(payload, indent=2, sort_keys=True).encode("utf-8")
    sha256 = hashlib.sha256(serialized).hexdigest()
    record_count = population_record_count(payload)

    s3_client.put_object(
        Bucket=config.bucket_name,
        Key=config.population_json_key,
        Body=serialized,
        ContentType="application/json",
        Metadata=population_metadata(config.population_api_url, sha256, record_count),
    )

    result = PopulationSyncResult(
        source_url=config.population_api_url,
        s3_key=config.population_json_key,
        record_count=record_count,
        uploaded=1,
    )
    logger.info("Population API sync result: %s", json.dumps(asdict(result), sort_keys=True))
    return result


def population_record_count(payload: object) -> int | None:
    if not isinstance(payload, dict):
        return None
    records = payload.get("data")
    if not isinstance(records, list):
        return None
    return len(records)


def population_metadata(source_url: str, sha256: str, record_count: int | None) -> dict[str, str]:
    metadata = {
        "source-url": source_url,
        "sha256": sha256,
    }
    if record_count is not None:
        metadata["record-count"] = str(record_count)
    return metadata


def discover_bls_files(listing_html: str, base_url: str) -> list[SourceFile]:
    # Turn the BLS directory page into file records.
    parser = DirectoryLinkParser()
    parser.feed(listing_html)

    files: dict[str, SourceFile] = {}
    for href in parser.hrefs:
        if href.startswith("?") or href.startswith("#"):
            continue
        parsed = urlparse(href)
        if parsed.path.endswith("/"):
            continue
        name = unquote(posixpath.basename(parsed.path))
        if not name or name in {".", ".."}:
            continue
        files[name] = SourceFile(name=name, url=urljoin(base_url, href))

    return [files[name] for name in sorted(files)]


def source_file_with_optional_head(
    source_file: SourceFile,
    fetch_head_fn: FetchHead,
    user_agent: str,
) -> SourceFile:
    # If HEAD fails, the later GET still gives us the file.
    try:
        return source_file_with_head(source_file, fetch_head_fn(source_file.url, user_agent))
    except Exception:
        logger.warning("Could not read BLS metadata with HEAD, downloading file: %s", source_file.url)
        return source_file


def source_file_with_head(source_file: SourceFile, headers: Mapping[str, str]) -> SourceFile:
    # Return a new file record with HEAD metadata.
    return SourceFile(
        name=source_file.name,
        url=source_file.url,
        source_size=parse_optional_int(header_value(headers, "content-length")),
        source_modified=normalize_http_date(header_value(headers, "last-modified")),
    )


def source_file_with_get_headers(
    source_file: SourceFile,
    headers: Mapping[str, str],
    body_size: int,
) -> SourceFile:
    # Use GET headers, or the body length, for metadata.
    return SourceFile(
        name=source_file.name,
        url=source_file.url,
        source_size=source_file.source_size or parse_optional_int(header_value(headers, "content-length")) or body_size,
        source_modified=source_file.source_modified or normalize_http_date(header_value(headers, "last-modified")),
    )


def header_value(headers: Mapping[str, str], name: str) -> str | None:
    lower_name = name.lower()
    for key, value in headers.items():
        if key.lower() == lower_name:
            return value
    return None


def parse_optional_int(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except ValueError:
        return None


def normalize_http_date(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return parsedate_to_datetime(value).astimezone(timezone.utc).isoformat()
    except (TypeError, ValueError):
        return value


def manifest_entry_matches_source(
    entry: Mapping[str, object],
    source_file: SourceFile,
    key: str,
    existing_keys: set[str],
) -> bool:
    # Skip only when S3 has the file and metadata still matches.
    return (
        key in existing_keys
        and bool(entry.get("sha256"))
        and source_file.source_size is not None
        and source_file.source_modified is not None
        and entry.get("source_size") == source_file.source_size
        and entry.get("source_modified") == source_file.source_modified
    )


def dataset_key(dataset_prefix: str, name: str) -> str:
    return f"{dataset_prefix}{name}"


def manifest_entry(source_file: SourceFile, key: str, sha256: str) -> dict[str, object]:
    # Save details needed to compare the next run.
    return {
        "source_url": source_file.url,
        "source_size": source_file.source_size,
        "source_modified": source_file.source_modified,
        "sha256": sha256,
        "s3_key": key,
    }


def s3_metadata(source_file: SourceFile, sha256: str) -> dict[str, str]:
    # Add source details to each S3 object.
    return {
        "source-url": source_file.url,
        "source-size": "" if source_file.source_size is None else str(source_file.source_size),
        "source-modified": source_file.source_modified or "",
        "sha256": sha256,
    }


def load_manifest(s3_client: Any, bucket_name: str, manifest_key: str) -> dict[str, object]:
    # No manifest means this is the first sync.
    try:
        response = s3_client.get_object(Bucket=bucket_name, Key=manifest_key)
    except Exception as exc:
        if exception_code(exc) in {"NoSuchKey", "NoSuchBucket", "404"}:
            return {"version": 1, "files": {}}
        raise

    manifest = json.loads(response["Body"].read().decode("utf-8"))
    if not isinstance(manifest, dict):
        return {"version": 1, "files": {}}
    if not isinstance(manifest.get("files"), dict):
        manifest["files"] = {}
    return manifest


def exception_code(exc: Exception) -> str | None:
    response = getattr(exc, "response", None)
    if not isinstance(response, dict):
        return None
    error = response.get("Error")
    if not isinstance(error, dict):
        return None
    code = error.get("Code")
    return str(code) if code is not None else None


def save_manifest(
    s3_client: Any,
    bucket_name: str,
    manifest_key: str,
    manifest: Mapping[str, object],
) -> None:
    # Keep the manifest outside the public dataset prefix.
    s3_client.put_object(
        Bucket=bucket_name,
        Key=manifest_key,
        Body=json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8"),
        ContentType="application/json",
    )


def list_s3_keys(s3_client: Any, bucket_name: str, prefix: str) -> list[str]:
    # List existing mirrored S3 files.
    paginator = s3_client.get_paginator("list_objects_v2")
    keys: list[str] = []
    for page in paginator.paginate(Bucket=bucket_name, Prefix=prefix):
        keys.extend(item["Key"] for item in page.get("Contents", []))
    return keys


def delete_removed_dataset_objects(s3_client: Any, bucket_name: str, keys: set[str]) -> int:
    # S3 deletes at most 1,000 objects per request.
    sorted_keys = sorted(keys)
    for start in range(0, len(sorted_keys), 1000):
        chunk = sorted_keys[start : start + 1000]
        if chunk:
            s3_client.delete_objects(
                Bucket=bucket_name,
                Delete={"Objects": [{"Key": key} for key in chunk]},
            )
    return len(sorted_keys)


def fetch_url(url: str, user_agent: str) -> tuple[bytes, dict[str, str]]:
    # GET helper with the required User-Agent.
    request = Request(url, headers={"User-Agent": user_agent})
    with urlopen(request, timeout=60) as response:
        return response.read(), dict(response.headers.items())


def fetch_head(url: str, user_agent: str) -> dict[str, str]:
    # HEAD helper for checking metadata.
    request = Request(url, method="HEAD", headers={"User-Agent": user_agent})
    with urlopen(request, timeout=30) as response:
        return dict(response.headers.items())

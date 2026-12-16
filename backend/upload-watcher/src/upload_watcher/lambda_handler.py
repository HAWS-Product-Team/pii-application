"""S3 ObjectCreated entrypoint for upload completion events."""

from __future__ import annotations

import logging
import os
import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import unquote_plus

import boto3

from upload_watcher.workflow import get_item, reconcile_ticket

logger = logging.getLogger(__name__)


def _ticket_id_from_key(encoded_key: str) -> str | None:
    if re.search(r"%(?![0-9a-fA-F]{2})", encoded_key):
        return None
    try:
        key = unquote_plus(encoded_key, errors="strict")
    except UnicodeDecodeError:
        return None
    if not key.startswith("uploads/"):
        return None
    prefix, separator, remaining = key[len("uploads/") :].partition("/")
    if (
        not separator
        or not re.fullmatch(r"[A-Za-z0-9_-]+", prefix)
        or not remaining
        or remaining.startswith("/")
    ):
        return None
    return prefix


def handler(
    event: dict[str, Any],
    context: Any = None,
    dynamodb_client: Any = None,
    s3_client: Any = None,
    stepfunctions_client: Any = None,
    now: datetime | None = None,
) -> dict[str, int]:
    """Process each object key in an S3 upload event independently."""
    records = event.get("Records", []) if isinstance(event, dict) else []
    parsed_records = []
    for record in records:
        try:
            bucket = record["s3"]["bucket"]["name"]
            encoded_key = record["s3"]["object"]["key"]
        except (KeyError, TypeError):
            continue
        if not isinstance(bucket, str) or not isinstance(encoded_key, str):
            continue
        ticket_id = _ticket_id_from_key(encoded_key)
        if ticket_id:
            parsed_records.append((bucket, ticket_id))

    if not parsed_records:
        return {"processed": 0}

    table_name = os.environ.get("TICKETS_TABLE_NAME")
    bucket_name = os.environ.get("UPLOADS_BUCKET_NAME")
    output_bucket_name = os.environ.get("OUTPUT_BUCKET_NAME")
    state_machine_arn = os.environ.get("STATE_MACHINE_ARN")
    if not table_name or not bucket_name or not output_bucket_name or not state_machine_arn:
        raise RuntimeError(
            "TICKETS_TABLE_NAME, UPLOADS_BUCKET_NAME, OUTPUT_BUCKET_NAME, "
            "and STATE_MACHINE_ARN are required"
        )

    dynamodb_client = dynamodb_client or boto3.client("dynamodb")
    s3_client = s3_client or boto3.client("s3")
    stepfunctions_client = stepfunctions_client or boto3.client("stepfunctions")
    now = now or datetime.now(UTC)

    processed = 0
    for event_bucket, ticket_id in parsed_records:
        if event_bucket != bucket_name:
            logger.warning("Ignoring upload event for unexpected bucket, ticket %s", ticket_id)
            continue
        item = get_item(dynamodb_client, table_name, ticket_id)
        if item is None:
            logger.info("No ticket row found for upload event, ticket %s", ticket_id)
            continue
        outcome = reconcile_ticket(
            ticket_id=ticket_id,
            item=item,
            table_name=table_name,
            bucket_name=bucket_name,
            output_bucket_name=output_bucket_name,
            state_machine_arn=state_machine_arn,
            dynamodb_client=dynamodb_client,
            s3_client=s3_client,
            stepfunctions_client=stepfunctions_client,
            now=now,
        )
        if outcome == "started":
            processed += 1

    return {"processed": processed}
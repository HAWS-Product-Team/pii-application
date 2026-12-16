"""Scheduled handler for expiring incomplete uploads and retrying pipeline starts."""

from __future__ import annotations

import logging
import os
from datetime import UTC, datetime
from typing import Any

import boto3

from upload_watcher.workflow import reconcile_ticket

logger = logging.getLogger(__name__)


def _scan_tickets(dynamodb_client: Any, table_name: str):
    start_key = None
    while True:
        params: dict[str, Any] = {
            "TableName": table_name,
            "FilterExpression": "#status IN (:awaiting, :starting)",
            "ProjectionExpression": "#ticket, #status, #count, #deadline",
            "ExpressionAttributeNames": {
                "#ticket": "ticket_id",
                "#status": "job_status",
                "#count": "expected_file_count",
                "#deadline": "upload_deadline_at",
            },
            "ExpressionAttributeValues": {
                ":awaiting": {"S": "AWAITING_UPLOAD"},
                ":starting": {"S": "STARTING_PIPELINE"},
            },
        }
        if start_key:
            params["ExclusiveStartKey"] = start_key
        response = dynamodb_client.scan(**params)
        yield from response.get("Items", [])
        start_key = response.get("LastEvaluatedKey")
        if not start_key:
            break


def handler(
    event: dict[str, Any],
    context: Any = None,
    dynamodb_client: Any = None,
    s3_client: Any = None,
    stepfunctions_client: Any = None,
    now: datetime | None = None,
) -> dict[str, int]:
    """Reconcile expired awaiting tickets and retry durable pipeline starts."""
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

    expired = 0
    started = 0
    for item in _scan_tickets(dynamodb_client, table_name):
        ticket_id = item.get("ticket_id", {}).get("S")
        if not ticket_id:
            continue
        if item.get("job_status", {}).get("S") == "AWAITING_UPLOAD":
            deadline_value = item.get("upload_deadline_at", {}).get("N")
            if deadline_value is None or now.timestamp() < int(deadline_value):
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
        expired += outcome == "expired"
        started += outcome == "started"

    logger.info("Upload sweep finished: started=%d expired=%d", started, expired)
    return {"started": started, "expired": expired}
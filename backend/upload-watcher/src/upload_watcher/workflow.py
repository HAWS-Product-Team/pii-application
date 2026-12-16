"""Shared ticket reconciliation and state transition logic."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any

from botocore.exceptions import ClientError

logger = logging.getLogger(__name__)


def item_number(item: dict[str, Any], attribute: str) -> int | None:
    value = item.get(attribute, {}).get("N")
    return int(value) if value is not None else None


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def count_pdf_objects(
    s3_client: Any,
    bucket_name: str,
    prefix: str,
    upload_deadline_at: int | None,
) -> int:
    """Count PDFs under a ticket prefix, optionally excluding objects after its deadline."""
    count = 0
    paginator = s3_client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket_name, Prefix=prefix):
        for object_info in page.get("Contents", []):
            key = object_info.get("Key", "")
            if not key.lower().endswith(".pdf"):
                continue

            if upload_deadline_at is not None:
                last_modified = object_info.get("LastModified")
                if last_modified is None or _as_utc(last_modified).timestamp() > upload_deadline_at:
                    continue

            count += 1
    return count


def _is_conditional_failure(error: Exception) -> bool:
    return (
        isinstance(error, ClientError)
        and error.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException"
    )


def _mark_starting(
    dynamodb_client: Any,
    table_name: str,
    ticket_id: str,
    now: datetime,
) -> bool:
    try:
        dynamodb_client.update_item(
            TableName=table_name,
            Key={"ticket_id": {"S": ticket_id}},
            UpdateExpression="SET #status = :new_status, #start_requested = :start_requested",
            ExpressionAttributeNames={
                "#status": "job_status",
                "#start_requested": "pipeline_start_requested_at",
            },
            ExpressionAttributeValues={
                ":old_status": {"S": "AWAITING_UPLOAD"},
                ":new_status": {"S": "STARTING_PIPELINE"},
                ":start_requested": {"N": str(int(_as_utc(now).timestamp()))},
            },
            ConditionExpression="#status = :old_status",
        )
        return True
    except Exception as error:
        if _is_conditional_failure(error):
            logger.info("Ticket %s was advanced by another invocation", ticket_id)
            return False
        raise


def _mark_processing(dynamodb_client: Any, table_name: str, ticket_id: str) -> None:
    try:
        dynamodb_client.update_item(
            TableName=table_name,
            Key={"ticket_id": {"S": ticket_id}},
            UpdateExpression="SET #status = :processing",
            ExpressionAttributeNames={"#status": "job_status"},
            ExpressionAttributeValues={
                ":starting": {"S": "STARTING_PIPELINE"},
                ":processing": {"S": "PROCESSING"},
            },
            ConditionExpression="#status = :starting",
        )
    except Exception as error:
        if _is_conditional_failure(error):
            return
        raise


def _mark_expired(
    dynamodb_client: Any,
    table_name: str,
    ticket_id: str,
    upload_deadline_at: int,
) -> bool:
    try:
        dynamodb_client.update_item(
            TableName=table_name,
            Key={"ticket_id": {"S": ticket_id}},
            UpdateExpression="SET #status = :new_status",
            ExpressionAttributeNames={"#status": "job_status", "#deadline": "upload_deadline_at"},
            ExpressionAttributeValues={
                ":awaiting": {"S": "AWAITING_UPLOAD"},
                ":new_status": {"S": "UPLOAD_EXPIRED"},
                ":deadline": {"N": str(upload_deadline_at)},
            },
            ConditionExpression="#status = :awaiting AND #deadline = :deadline",
        )
        logger.info("Expired incomplete upload batch for ticket %s", ticket_id)
        return True
    except Exception as error:
        if _is_conditional_failure(error):
            return False
        raise


def _start_execution(
    ticket_id: str,
    bucket_name: str,
    output_bucket_name: str,
    state_machine_arn: str,
    stepfunctions_client: Any,
) -> None:
    try:
        stepfunctions_client.start_execution(
            stateMachineArn=state_machine_arn,
            name=ticket_id,
            input=json.dumps(
                {
                    "uploads": f"s3://{bucket_name}/uploads/{ticket_id}/",
                    "ticket": ticket_id,
                    "inputCsv": f"s3://{bucket_name}/{ticket_id}/purchase_data.csv",
                    "classifiedCsv": f"s3://{bucket_name}/{ticket_id}/classified.csv",
                    "piiReportJson": f"s3://{output_bucket_name}/{ticket_id}/pii-report.json",
                }
            ),
        )
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") != "ExecutionAlreadyExists":
            raise


def _launch_pipeline(
    ticket_id: str,
    bucket_name: str,
    output_bucket_name: str,
    state_machine_arn: str,
    dynamodb_client: Any,
    stepfunctions_client: Any,
    table_name: str,
) -> bool:
    _start_execution(
        ticket_id, bucket_name, output_bucket_name, state_machine_arn, stepfunctions_client
    )
    _mark_processing(dynamodb_client, table_name, ticket_id)
    return True


def reconcile_ticket(
    ticket_id: str,
    item: dict[str, Any],
    table_name: str,
    bucket_name: str,
    output_bucket_name: str,
    state_machine_arn: str,
    dynamodb_client: Any,
    s3_client: Any,
    stepfunctions_client: Any,
    now: datetime,
) -> str | None:
    """Reconcile a ticket and return `started`, `expired`, or None."""
    status = item.get("job_status", {}).get("S")

    if status == "STARTING_PIPELINE":
        _launch_pipeline(
            ticket_id,
            bucket_name,
            output_bucket_name,
            state_machine_arn,
            dynamodb_client,
            stepfunctions_client,
            table_name,
        )
        return "started"

    if status != "AWAITING_UPLOAD":
        return None

    expected_count = item_number(item, "expected_file_count")
    if expected_count is None:
        logger.warning("Ticket %s is missing expected_file_count", ticket_id)
        return None

    deadline = item_number(item, "upload_deadline_at")
    prefix = f"uploads/{ticket_id}/"
    pdf_count = count_pdf_objects(s3_client, bucket_name, prefix, deadline)
    if pdf_count >= expected_count:
        if not _mark_starting(dynamodb_client, table_name, ticket_id, now):
            return None
        _launch_pipeline(
            ticket_id,
            bucket_name,
            output_bucket_name,
            state_machine_arn,
            dynamodb_client,
            stepfunctions_client,
            table_name,
        )
        return "started"

    if (
        deadline is not None
        and _as_utc(now).timestamp() >= deadline
        and _mark_expired(dynamodb_client, table_name, ticket_id, deadline)
    ):
        return "expired"

    return None


def get_item(dynamodb_client: Any, table_name: str, ticket_id: str) -> dict[str, Any] | None:
    response = dynamodb_client.get_item(
        TableName=table_name,
        Key={"ticket_id": {"S": ticket_id}},
        ConsistentRead=True,
    )
    return response.get("Item")
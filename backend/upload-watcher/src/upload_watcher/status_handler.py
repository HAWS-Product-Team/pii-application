"""Authenticated ticket status endpoint for upload expiry feedback."""

from __future__ import annotations

import json
import logging
import os
from typing import Any

import boto3

logger = logging.getLogger(__name__)

HEADERS = {
    "Content-Type": "application/json",
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": "Content-Type,Authorization",
    "Access-Control-Allow-Methods": "GET,OPTIONS",
}


def _response(status_code: int, body: dict[str, Any]) -> dict[str, Any]:
    return {"statusCode": status_code, "headers": HEADERS, "body": json.dumps(body)}


def _authorized_ticket_id(event: dict[str, Any]) -> str | None:
    request_context = event.get("requestContext") or {}
    authorizer = request_context.get("authorizer") or {}
    ticket_id = authorizer.get("ticketId")
    if not ticket_id:
        ticket_id = (authorizer.get("lambda") or {}).get("ticketId")
    return ticket_id if isinstance(ticket_id, str) and ticket_id else None


def handler(
    event: dict[str, Any],
    context: Any = None,
    dynamodb_client: Any = None,
) -> dict[str, Any]:
    """Return status only for the ticket identity injected by the API authorizer."""
    request_context = event.get("requestContext") or {} if isinstance(event, dict) else {}
    http_method = event.get("httpMethod") or request_context.get("http", {}).get("method")
    if http_method == "OPTIONS":
        return {"statusCode": 200, "headers": HEADERS, "body": ""}

    ticket_id = _authorized_ticket_id(event) if isinstance(event, dict) else None
    if ticket_id is None:
        return _response(401, {"error": "Unauthorized"})

    table_name = os.environ.get("TICKETS_TABLE_NAME")
    if not table_name:
        logger.error("TICKETS_TABLE_NAME is not configured")
        return _response(500, {"error": "Internal configuration error"})

    dynamodb_client = dynamodb_client or boto3.client("dynamodb")
    try:
        response = dynamodb_client.get_item(
            TableName=table_name,
            Key={"ticket_id": {"S": ticket_id}},
            ProjectionExpression="#status, #deadline, #count",
            ExpressionAttributeNames={
                "#status": "job_status",
                "#deadline": "upload_deadline_at",
                "#count": "expected_file_count",
            },
            ConsistentRead=True,
        )
    except Exception as error:  # noqa: BLE001
        logger.error("Ticket status lookup failed for ticket %s: %s", ticket_id, error)
        return _response(500, {"error": "Unable to read ticket status"})

    item = response.get("Item")
    if not item:
        return _response(404, {"error": "Ticket not found"})

    status = item.get("job_status", {}).get("S")
    body: dict[str, Any] = {"jobStatus": status}
    deadline = item.get("upload_deadline_at", {}).get("N")
    expected_count = item.get("expected_file_count", {}).get("N")
    if deadline is not None:
        body["uploadDeadlineAt"] = int(deadline)
    if expected_count is not None:
        body["expectedFileCount"] = int(expected_count)
    return _response(200, body)
import json
import logging
from unittest.mock import MagicMock

import pytest

from status_handler.lambda_handler import handler


def test_options_preflight_is_allowed_without_ticket_context():
    response = handler({"httpMethod": "OPTIONS"})

    assert response["statusCode"] == 200
    assert response["body"] == ""
    assert response["headers"]["Access-Control-Allow-Methods"] == "GET,OPTIONS"


def test_status_uses_only_authorizer_ticket_identity(monkeypatch):
    monkeypatch.setenv("TICKETS_TABLE_NAME", "tickets-test")
    client = MagicMock()
    client.get_item.return_value = {
        "Item": {
            "ticket_id": {"S": "01ARZ3NDEKTSV4RRFFQ69G5FAV"},
            "job_status": {"S": "UPLOAD_EXPIRED"},
            "upload_deadline_at": {"N": "2000"},
        }
    }

    response = handler(
        {
            "requestContext": {"authorizer": {"ticketId": "01ARZ3NDEKTSV4RRFFQ69G5FAV"}},
            "queryStringParameters": {"ticketId": "attacker-controlled"},
        },
        dynamodb_client=client,
    )

    assert response["statusCode"] == 200
    body = json.loads(response["body"])
    assert body["jobStatus"] == "UPLOAD_EXPIRED"
    assert body["uploadDeadlineAt"] == 2000
    assert "secret" not in body
    assert client.get_item.call_args.kwargs["Key"] == {
        "ticket_id": {"S": "01ARZ3NDEKTSV4RRFFQ69G5FAV"}
    }


def test_status_without_authorizer_identity_is_unauthorized():
    client = MagicMock()

    response = handler(
        {"queryStringParameters": {"ticketId": "forged"}}, dynamodb_client=client
    )

    assert response["statusCode"] == 401
    client.get_item.assert_not_called()


def test_status_for_missing_ticket_returns_not_found(monkeypatch):
    monkeypatch.setenv("TICKETS_TABLE_NAME", "tickets-test")
    client = MagicMock()
    client.get_item.return_value = {}

    response = handler(
        {"requestContext": {"authorizer": {"ticketId": "01ARZ3NDEKTSV4RRFFQ69G5FAV"}}},
        dynamodb_client=client,
    )

    assert response["statusCode"] == 404


def test_missing_table_returns_configuration_error(monkeypatch):
    monkeypatch.delenv("TICKETS_TABLE_NAME", raising=False)
    client = MagicMock()
    response = handler({"requestContext": {"authorizer": {"ticketId": "ticket-1"}}},
                       dynamodb_client=client)
    assert response["statusCode"] == 500
    client.get_item.assert_not_called()


def test_database_error_does_not_expose_details(monkeypatch):
    monkeypatch.setenv("TICKETS_TABLE_NAME", "tickets-test")
    client = MagicMock()
    client.get_item.side_effect = RuntimeError("private error")
    response = handler({"requestContext": {"authorizer": {"ticketId": "ticket-1"}}},
                       dynamodb_client=client)
    assert response["statusCode"] == 500
    assert "private error" not in response["body"]


@pytest.mark.parametrize(
    ("status", "error_code", "code", "message", "actionable"),
    [
        ("UPLOAD_EXPIRED", None, "UPLOAD_EXPIRED", "Your upload expired before all the files arrived. Please start a new upload with all of your PDFs.", True),
        ("FAILED_NO_VALID_INPUTS", None, "NO_VALID_INPUTS", "We couldn't find any purchases in the files you uploaded. Please upload Amazon order history pages saved as PDFs.", True),
        ("FAILED", "INSUFFICIENT_DATA", "INSUFFICIENT_DATA", "There isn't enough purchase history to calculate your inflation. Please upload at least four months in a row, with a purchase in each month.", True),
        ("FAILED", "PROCESSING_FAILED", "PROCESSING_FAILED", "Something went wrong on our end. Please start a new upload to try again.", False),
    ],
)
def test_failure_catalog(monkeypatch, status, error_code, code, message, actionable):
    monkeypatch.setenv("TICKETS_TABLE_NAME", "tickets-test")
    item = {"job_status": {"S": status}, "expected_file_count": {"N": "3"},
            "upload_deadline_at": {"N": "2000"}, "secret": {"S": "private"}}
    if error_code:
        item["error_code"] = {"S": error_code}
    client = MagicMock()
    client.get_item.return_value = {"Item": item}

    response = handler({"requestContext": {"authorizer": {"lambda": {"ticketId": "ticket-1"}}}}, dynamodb_client=client)

    assert response["statusCode"] == 200
    assert json.loads(response["body"]) == {
        "jobStatus": status, "expectedFileCount": 3, "uploadDeadlineAt": 2000,
        "failure": {"code": code, "message": message, "userActionable": actionable},
        "links": [{"rel": "upload", "href": "/spending-history"}],
    }
    assert "error_code" in client.get_item.call_args.kwargs["ExpressionAttributeNames"].values()


@pytest.mark.parametrize("error_code", [None, "s3://private/purchase-data"])
def test_failed_missing_or_unknown_code_is_generic_and_warns(monkeypatch, caplog, error_code):
    monkeypatch.setenv("TICKETS_TABLE_NAME", "tickets-test")
    client = MagicMock()
    item = {"job_status": {"S": "FAILED"}}
    if error_code is not None:
        item["error_code"] = {"S": error_code}
    client.get_item.return_value = {"Item": item}

    with caplog.at_level(logging.WARNING):
        response = handler({"requestContext": {"authorizer": {"ticketId": "ticket-1"}}}, dynamodb_client=client)

    assert json.loads(response["body"])["failure"] == {
        "code": "PROCESSING_FAILED",
        "message": "Something went wrong on our end. Please start a new upload to try again.",
        "userActionable": False,
    }
    assert "ticket-1" in caplog.text
    assert error_code is None or error_code not in response["body"]


@pytest.mark.parametrize("status", ["COMPLETED", "PROCESSING"])
def test_non_failure_status_has_no_failure_or_links(monkeypatch, status):
    monkeypatch.setenv("TICKETS_TABLE_NAME", "tickets-test")
    client = MagicMock()
    client.get_item.return_value = {"Item": {"job_status": {"S": status}, "error_code": {"S": "INSUFFICIENT_DATA"}}}

    response = handler({"requestContext": {"authorizer": {"ticketId": "ticket-1"}}}, dynamodb_client=client)

    assert json.loads(response["body"]) == {"jobStatus": status}
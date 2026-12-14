import json
from unittest.mock import MagicMock

from upload_watcher.status_handler import handler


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
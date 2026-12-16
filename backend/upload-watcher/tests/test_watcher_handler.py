import json
from datetime import UTC, datetime
from unittest.mock import MagicMock
from urllib.parse import quote

import pytest
from botocore.exceptions import ClientError

from upload_watcher.lambda_handler import handler

TICKET_ID = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
BUCKET = "uploads-test"
OUTPUT_BUCKET = "output-test"
TABLE = "tickets-test"
STATE_MACHINE_ARN = "arn:aws:states:us-east-1:123456789012:stateMachine:pipeline"


def object_page(*keys, last_modified=900):
    return {
        "Contents": [
            {
                "Key": key,
                "LastModified": datetime.fromtimestamp(last_modified, UTC),
            }
            for key in keys
        ]
    }


def make_s3(*pages):
    client = MagicMock()
    client.get_paginator.return_value.paginate.return_value = pages
    return client


def make_ticket(status="AWAITING_UPLOAD", expected_count=2, deadline=2_000):
    item = {
        "ticket_id": {"S": TICKET_ID},
        "job_status": {"S": status},
        "expected_file_count": {"N": str(expected_count)},
    }
    if deadline is not None:
        item["upload_deadline_at"] = {"N": str(deadline)}
    return item


def make_event(key=None):
    object_key = key or f"uploads/{TICKET_ID}/jan%20statement.pdf"
    return {
        "Records": [
            {
                "s3": {
                    "bucket": {"name": BUCKET},
                    "object": {"key": object_key},
                }
            }
        ]
    }


def configure(monkeypatch):
    monkeypatch.setenv("TICKETS_TABLE_NAME", TABLE)
    monkeypatch.setenv("UPLOADS_BUCKET_NAME", BUCKET)
    monkeypatch.setenv("OUTPUT_BUCKET_NAME", OUTPUT_BUCKET)
    monkeypatch.setenv("STATE_MACHINE_ARN", STATE_MACHINE_ARN)


def expected_input():
    return {
        "uploads": f"s3://{BUCKET}/uploads/{TICKET_ID}/",
        "ticket": TICKET_ID,
        "inputCsv": f"s3://{BUCKET}/{TICKET_ID}/purchase_data.csv",
        "classifiedCsv": f"s3://{BUCKET}/{TICKET_ID}/classified.csv",
        "piiReportJson": f"s3://{OUTPUT_BUCKET}/{TICKET_ID}/pii-report.json",
    }


def test_starts_once_when_paginated_pdf_count_is_complete(monkeypatch):
    configure(monkeypatch)
    ddb = MagicMock()
    ddb.get_item.return_value = {"Item": make_ticket()}
    s3 = make_s3(
        object_page(f"uploads/{TICKET_ID}/jan statement.pdf"),
        object_page(f"uploads/{TICKET_ID}/feb.pdf"),
    )
    stepfunctions = MagicMock()

    result = handler(
        make_event(),
        dynamodb_client=ddb,
        s3_client=s3,
        stepfunctions_client=stepfunctions,
        now=datetime.fromtimestamp(1_000, UTC),
    )

    assert result["processed"] == 1
    assert ddb.update_item.call_count == 2
    assert ddb.update_item.call_args_list[0].kwargs["ExpressionAttributeValues"][":new_status"] == {
        "S": "STARTING_PIPELINE"
    }
    assert ddb.update_item.call_args_list[0].kwargs["ConditionExpression"] == "#status = :old_status"
    assert ddb.update_item.call_args_list[1].kwargs["ExpressionAttributeValues"][":processing"] == {
        "S": "PROCESSING"
    }
    stepfunctions.start_execution.assert_called_once()
    start_call = stepfunctions.start_execution.call_args.kwargs
    assert start_call["stateMachineArn"] == STATE_MACHINE_ARN
    assert start_call["name"] == TICKET_ID
    assert json.loads(start_call["input"]) == expected_input()


def test_count_short_does_not_change_ticket_or_start_pipeline(monkeypatch):
    configure(monkeypatch)
    ddb = MagicMock()
    ddb.get_item.return_value = {"Item": make_ticket()}
    s3 = make_s3(object_page(f"uploads/{TICKET_ID}/jan.pdf"))
    stepfunctions = MagicMock()

    handler(
        make_event(),
        dynamodb_client=ddb,
        s3_client=s3,
        stepfunctions_client=stepfunctions,
        now=datetime.fromtimestamp(1_000, UTC),
    )

    ddb.update_item.assert_not_called()
    stepfunctions.start_execution.assert_not_called()


def test_conditional_start_race_does_not_start_second_execution(monkeypatch):
    configure(monkeypatch)
    ddb = MagicMock()
    ddb.get_item.return_value = {"Item": make_ticket()}
    ddb.update_item.side_effect = ClientError(
        {"Error": {"Code": "ConditionalCheckFailedException", "Message": "race"}},
        "UpdateItem",
    )
    s3 = make_s3(
        object_page(f"uploads/{TICKET_ID}/jan.pdf", f"uploads/{TICKET_ID}/feb.pdf")
    )
    stepfunctions = MagicMock()

    handler(
        make_event(),
        dynamodb_client=ddb,
        s3_client=s3,
        stepfunctions_client=stepfunctions,
        now=datetime.fromtimestamp(1_000, UTC),
    )

    stepfunctions.start_execution.assert_not_called()


def test_start_failure_leaves_retryable_starting_state(monkeypatch):
    configure(monkeypatch)
    ddb = MagicMock()
    ddb.get_item.return_value = {"Item": make_ticket()}
    s3 = make_s3(
        object_page(f"uploads/{TICKET_ID}/jan.pdf", f"uploads/{TICKET_ID}/feb.pdf")
    )
    stepfunctions = MagicMock()
    stepfunctions.start_execution.side_effect = RuntimeError("temporary Step Functions error")

    try:
        handler(
            make_event(),
            dynamodb_client=ddb,
            s3_client=s3,
            stepfunctions_client=stepfunctions,
            now=datetime.fromtimestamp(1_000, UTC),
        )
    except RuntimeError as error:
        assert "temporary" in str(error)
    else:
        raise AssertionError("the failed StartExecution call must surface for retry")

    assert ddb.update_item.call_count == 1
    assert ddb.update_item.call_args.kwargs["ExpressionAttributeValues"][":new_status"] == {
        "S": "STARTING_PIPELINE"
    }


def test_execution_already_exists_is_success(monkeypatch):
    configure(monkeypatch)
    ddb = MagicMock()
    ddb.get_item.return_value = {"Item": make_ticket("STARTING_PIPELINE")}
    s3 = make_s3()
    stepfunctions = MagicMock()
    stepfunctions.start_execution.side_effect = ClientError(
        {"Error": {"Code": "ExecutionAlreadyExists", "Message": "exists"}},
        "StartExecution",
    )

    result = handler(
        make_event(),
        dynamodb_client=ddb,
        s3_client=s3,
        stepfunctions_client=stepfunctions,
        now=datetime.fromtimestamp(1_000, UTC),
    )

    assert result["processed"] == 1
    assert ddb.update_item.call_count == 1
    assert ddb.update_item.call_args.kwargs["ExpressionAttributeValues"][":processing"] == {
        "S": "PROCESSING"
    }


def test_nonmatching_key_is_ignored(monkeypatch):
    configure(monkeypatch)
    ddb = MagicMock()
    s3 = make_s3()
    stepfunctions = MagicMock()

    result = handler(
        make_event(quote("random/file.pdf")),
        dynamodb_client=ddb,
        s3_client=s3,
        stepfunctions_client=stepfunctions,
    )

    assert result["processed"] == 0
    ddb.get_item.assert_not_called()
    stepfunctions.start_execution.assert_not_called()


@pytest.mark.parametrize("key", [
    "uploads/", "uploads/ticket/", "uploads//file.pdf", "uploads/ticket",
    "uploads/bad%20ticket/file.pdf", "uploads/ticket%2F/file.pdf",
    "uploads/ticket/file%ZZ.pdf", "uploads/ticket/%FF.pdf",
])
def test_invalid_keys_are_ignored(monkeypatch, key):
    configure(monkeypatch)
    ddb = MagicMock()
    assert handler(make_event(key), dynamodb_client=ddb) == {"processed": 0}
    ddb.get_item.assert_not_called()


def test_encoded_key_and_unexpected_bucket(monkeypatch):
    configure(monkeypatch)
    ddb = MagicMock()
    ddb.get_item.return_value = {"Item": make_ticket(expected_count=1)}
    event = make_event(quote(f"uploads/{TICKET_ID}/a statement.pdf", safe=""))
    unexpected = make_event()
    unexpected["Records"][0]["s3"]["bucket"]["name"] = "unexpected"
    event["Records"] += unexpected["Records"]
    stepfunctions = MagicMock()
    assert handler(event, dynamodb_client=ddb, s3_client=make_s3(object_page("file.pdf")),
                   stepfunctions_client=stepfunctions, now=datetime.fromtimestamp(1000, UTC)) == {"processed": 1}
    assert ddb.get_item.call_count == 1
    assert json.loads(stepfunctions.start_execution.call_args.kwargs["input"]) == expected_input()


@pytest.mark.parametrize("variable", ["UPLOADS_BUCKET_NAME", "OUTPUT_BUCKET_NAME"])
def test_missing_bucket_configuration_fails_before_updates(monkeypatch, variable):
    configure(monkeypatch)
    monkeypatch.delenv(variable)
    ddb = MagicMock()
    with pytest.raises(RuntimeError, match=variable):
        handler(make_event(), dynamodb_client=ddb)
    ddb.get_item.assert_not_called()
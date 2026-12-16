import json
from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest
from botocore.exceptions import ClientError
from test_watcher_handler import (
    BUCKET,
    OUTPUT_BUCKET,
    STATE_MACHINE_ARN,
    TABLE,
    TICKET_ID,
    expected_input,
    make_event,
    make_s3,
    make_ticket,
    object_page,
)

from upload_watcher.lambda_handler import handler as watcher_handler
from upload_watcher.sweeper import handler


def configure(monkeypatch):
    monkeypatch.setenv("TICKETS_TABLE_NAME", TABLE)
    monkeypatch.setenv("UPLOADS_BUCKET_NAME", BUCKET)
    monkeypatch.setenv("OUTPUT_BUCKET_NAME", OUTPUT_BUCKET)
    monkeypatch.setenv("STATE_MACHINE_ARN", STATE_MACHINE_ARN)


def test_sweep_expires_incomplete_batch_only_after_deadline(monkeypatch):
    configure(monkeypatch)
    ddb = MagicMock()
    ddb.scan.return_value = {"Items": [make_ticket(expected_count=2, deadline=1_000)]}
    s3 = make_s3(object_page(f"uploads/{TICKET_ID}/jan.pdf", last_modified=900))
    stepfunctions = MagicMock()

    result = handler(
        {},
        dynamodb_client=ddb,
        s3_client=s3,
        stepfunctions_client=stepfunctions,
        now=datetime.fromtimestamp(1_001, UTC),
    )

    assert result["expired"] == 1
    assert ddb.update_item.call_count == 1
    update = ddb.update_item.call_args.kwargs
    assert update["ExpressionAttributeValues"][":new_status"] == {"S": "UPLOAD_EXPIRED"}
    assert update["ConditionExpression"] == "#status = :awaiting AND #deadline = :deadline"
    stepfunctions.start_execution.assert_not_called()


def test_sweep_reconciles_complete_batch_after_deadline_before_expiring(monkeypatch):
    configure(monkeypatch)
    ddb = MagicMock()
    ddb.scan.return_value = {"Items": [make_ticket(expected_count=2, deadline=1_000)]}
    s3 = make_s3(
        object_page(f"uploads/{TICKET_ID}/jan.pdf", last_modified=900),
        object_page(f"uploads/{TICKET_ID}/feb.pdf", last_modified=999),
    )
    stepfunctions = MagicMock()

    result = handler(
        {},
        dynamodb_client=ddb,
        s3_client=s3,
        stepfunctions_client=stepfunctions,
        now=datetime.fromtimestamp(1_001, UTC),
    )

    assert result["started"] == 1
    assert ddb.update_item.call_count == 2
    assert ddb.update_item.call_args_list[0].kwargs["ExpressionAttributeValues"][":new_status"] == {
        "S": "STARTING_PIPELINE"
    }
    stepfunctions.start_execution.assert_called_once()
    assert stepfunctions.start_execution.call_args.kwargs["name"] == TICKET_ID
    assert json.loads(stepfunctions.start_execution.call_args.kwargs["input"]) == expected_input()


def test_sweep_does_not_count_objects_created_after_upload_deadline(monkeypatch):
    configure(monkeypatch)
    ddb = MagicMock()
    ddb.scan.return_value = {"Items": [make_ticket(expected_count=2, deadline=1_000)]}
    s3 = make_s3(
        object_page(f"uploads/{TICKET_ID}/jan.pdf", last_modified=900),
        object_page(f"uploads/{TICKET_ID}/late.pdf", last_modified=1_001),
    )
    stepfunctions = MagicMock()

    result = handler(
        {},
        dynamodb_client=ddb,
        s3_client=s3,
        stepfunctions_client=stepfunctions,
        now=datetime.fromtimestamp(1_002, UTC),
    )

    assert result["expired"] == 1
    assert result["started"] == 0
    assert ddb.update_item.call_count == 1
    assert ddb.update_item.call_args.kwargs["ExpressionAttributeValues"][":new_status"] == {
        "S": "UPLOAD_EXPIRED"
    }
    stepfunctions.start_execution.assert_not_called()


def test_sweep_retries_starting_pipeline_and_marks_processing(monkeypatch):
    configure(monkeypatch)
    ddb = MagicMock()
    ddb.scan.return_value = {"Items": [make_ticket("STARTING_PIPELINE")]}
    stepfunctions = MagicMock()

    result = handler(
        {},
        dynamodb_client=ddb,
        s3_client=make_s3(),
        stepfunctions_client=stepfunctions,
        now=datetime.fromtimestamp(1_001, UTC),
    )

    assert result["started"] == 1
    stepfunctions.start_execution.assert_called_once()
    assert stepfunctions.start_execution.call_args.kwargs["name"] == TICKET_ID
    assert json.loads(stepfunctions.start_execution.call_args.kwargs["input"]) == expected_input()
    assert ddb.update_item.call_args.kwargs["ExpressionAttributeValues"][":processing"] == {
        "S": "PROCESSING"
    }


def test_sweeper_retry_preserves_watcher_start_input(monkeypatch):
    configure(monkeypatch)
    ddb = MagicMock()
    ddb.get_item.return_value = {"Item": make_ticket(expected_count=1)}
    ddb.scan.return_value = {"Items": [make_ticket("STARTING_PIPELINE")]}
    s3 = make_s3(object_page(f"uploads/{TICKET_ID}/file.pdf"))
    stepfunctions = MagicMock()
    stepfunctions.start_execution.side_effect = [RuntimeError("ambiguous"), {}]
    now = datetime.fromtimestamp(1_000, UTC)

    with pytest.raises(RuntimeError, match="ambiguous"):
        watcher_handler(make_event(), dynamodb_client=ddb, s3_client=s3,
                        stepfunctions_client=stepfunctions, now=now)
    handler({}, dynamodb_client=ddb, s3_client=s3, stepfunctions_client=stepfunctions, now=now)

    first, retry = stepfunctions.start_execution.call_args_list
    assert first.kwargs == retry.kwargs
    assert json.loads(retry.kwargs["input"]) == expected_input()


def test_sweep_leaves_legacy_ticket_without_deadline_untouched(monkeypatch):
    configure(monkeypatch)
    ddb = MagicMock()
    ddb.scan.return_value = {"Items": [make_ticket(deadline=None)]}

    result = handler(
        {},
        dynamodb_client=ddb,
        s3_client=make_s3(),
        stepfunctions_client=MagicMock(),
        now=datetime.fromtimestamp(9_000, UTC),
    )

    assert result["expired"] == 0
    ddb.update_item.assert_not_called()


@pytest.mark.parametrize("variable", ["UPLOADS_BUCKET_NAME", "OUTPUT_BUCKET_NAME"])
def test_sweep_missing_bucket_configuration_fails_before_scan(monkeypatch, variable):
    configure(monkeypatch)
    monkeypatch.delenv(variable)
    ddb = MagicMock()
    with pytest.raises(RuntimeError, match=variable):
        handler({}, dynamodb_client=ddb)
    ddb.scan.assert_not_called()
    ddb.update_item.assert_not_called()


def test_sweep_conditional_expiry_race_is_safe(monkeypatch):
    configure(monkeypatch)
    ddb = MagicMock()
    ddb.scan.return_value = {"Items": [make_ticket(expected_count=2, deadline=1_000)]}
    ddb.update_item.side_effect = ClientError(
        {"Error": {"Code": "ConditionalCheckFailedException", "Message": "race"}},
        "UpdateItem",
    )
    s3 = make_s3(object_page(f"uploads/{TICKET_ID}/jan.pdf", last_modified=900))

    result = handler(
        {},
        dynamodb_client=ddb,
        s3_client=s3,
        stepfunctions_client=MagicMock(),
        now=datetime.fromtimestamp(1_001, UTC),
    )

    assert result["expired"] == 0
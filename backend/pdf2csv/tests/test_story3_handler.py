import io
import logging

import pytest
from botocore.exceptions import ClientError
from pypdf import PdfWriter
from test_lambda_handler import create_fake_s3_client

from pdf2csv.lambda_handler import Pdf2CsvError, get_s3_client, handler, parse_and_validate_event

TICKET = "01MAJMY94FN2ZAE814HVKTQZ7V"
PREFIX = f"uploads/{TICKET}/"
EVENT = {"ticket": TICKET, "input-s3-uri": f"s3://bucket/{PREFIX}"}


def test_step_functions_event():
    assert parse_and_validate_event(EVENT) == (EVENT["input-s3-uri"], "bucket", PREFIX, TICKET)


def test_invalid_event_and_client_factory(mocker):
    with pytest.raises(Pdf2CsvError, match="event"):
        parse_and_validate_event(None)
    factory = mocker.patch("pdf2csv.lambda_handler.boto3.client")
    assert get_s3_client() is factory.return_value
    factory.assert_called_once_with("s3")


@pytest.mark.parametrize(
    "ticket",
    [None, "", "123", "81MAJMY94FN2ZAE814HVKTQZ7V", "01MAJMY94FN2ZAE814HVKTQZ7I", TICKET.lower()],
)
def test_invalid_ticket(ticket):
    with pytest.raises(Pdf2CsvError, match="ticket"):
        parse_and_validate_event({**EVENT, "ticket": ticket})


@pytest.mark.parametrize(
    "uri",
    [
        f"s3://bucket/uploads/{TICKET}",
        f"s3://bucket/uploads/{TICKET}//",
        f"s3://bucket/uploads/{TICKET}/extra/",
        f"s3://bucket/uploads/{TICKET}/?query=1",
        f"s3://bucket/uploads/{TICKET}/#fragment",
        "s3://bucket/uploads/01MAJMY94FN2ZAE814HVKTQZ7W/",
        "s3://bucket/123/upload/",
        f"s3://user@bucket/uploads/{TICKET}/",
        f" s3://bucket/uploads/{TICKET}/",
    ],
)
def test_invalid_uri(uri):
    with pytest.raises(Pdf2CsvError):
        parse_and_validate_event({**EVENT, "input-s3-uri": uri})


def test_legacy_event_rejected():
    with pytest.raises(Pdf2CsvError, match="ticket"):
        parse_and_validate_event({"input-s3-uri": "s3://bucket/123/upload/"})


@pytest.mark.parametrize("uri", [None, "", 42])
def test_missing_or_invalid_uri(uri):
    with pytest.raises(Pdf2CsvError, match="input-s3-uri"):
        parse_and_validate_event({"ticket": TICKET, "input-s3-uri": uri})
    with pytest.raises(Pdf2CsvError, match="input-s3-uri"):
        parse_and_validate_event({"ticket": TICKET})


@pytest.mark.parametrize("exit_code", [0, 1])
def test_conversion_without_output_is_not_uploaded(mocker, caplog, exit_code):
    mocker.patch("pdf2csv.lambda_handler.process_input", return_value=exit_code)
    key = PREFIX + "failed.pdf"
    client = create_fake_s3_client({key: (b"invalid", 7)})
    with caplog.at_level(logging.ERROR):
        result = handler(EVENT, s3_client=client)
    assert result["status"] == "SUCCEEDED"
    assert not client.uploaded_objects
    assert key in caplog.text


def test_independent_conversions_and_safe_logging(mocker, caplog, capsys):
    secret = "PRIVATE_DOCUMENT_CONTENT"
    objects = {PREFIX + name + ".pdf": (b"dummy", 5) for name in ("good", "bad", "empty", "header")}
    client = create_fake_s3_client(objects)

    def convert(input_path, output_path, **kwargs):
        assert kwargs.get("err_stream") is not None
        name = input_path.rsplit("/", 1)[-1]
        if name == "bad.pdf":
            raise ValueError(secret)
        data = {"good.pdf": "a,b\n1,2\n", "empty.pdf": "", "header.pdf": "a,b\n"}[name]
        with open(output_path, "w") as output:
            output.write(data)
        return 0

    mocker.patch("pdf2csv.lambda_handler.process_input", side_effect=convert)
    with caplog.at_level(logging.ERROR):
        result = handler(EVENT, s3_client=client)
    assert result == {
        "ticket": TICKET,
        "status": "SUCCEEDED",
        "output-s3-uri": EVENT["input-s3-uri"],
    }
    assert set(client.uploaded_objects) == {PREFIX + "good.csv"}
    for name in ("bad", "empty", "header"):
        assert PREFIX + name + ".pdf" in caplog.text
    assert secret not in caplog.text + str(result) + capsys.readouterr().err


def test_real_empty_blank_and_invalid_pdfs(caplog):
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    blank = io.BytesIO()
    writer.write(blank)
    objects = {
        PREFIX + "empty.pdf": (b"", 0),
        PREFIX + "blank.pdf": (blank.getvalue(), len(blank.getvalue())),
        PREFIX + "invalid.pdf": (b"not a pdf", 9),
    }
    client = create_fake_s3_client(objects)
    with caplog.at_level(logging.ERROR):
        result = handler(EVENT, s3_client=client)
    assert result["status"] == "SUCCEEDED"
    assert not client.uploaded_objects
    for key in objects:
        assert key in caplog.text


def test_real_synthetic_pdf_conversion(synthetic_pdf_bytes):
    client = create_fake_s3_client(
        {PREFIX + "valid.pdf": (synthetic_pdf_bytes, len(synthetic_pdf_bytes))}
    )

    assert handler(EVENT, s3_client=client)["status"] == "SUCCEEDED"
    csv_bytes, content_type = client.uploaded_objects[PREFIX + "valid.csv"]
    assert content_type == "text/csv"
    assert b"2026-07-15,Stainless Steel Water Bottle 32oz,1,19.99,19.99" in csv_bytes


def test_missing_pdfs_and_storage_budget():
    with pytest.raises(Pdf2CsvError, match="no PDFs"):
        handler(EVENT, s3_client=create_fake_s3_client())
    client = create_fake_s3_client({PREFIX + "large.pdf": (b"data", 100)})
    with pytest.raises(Pdf2CsvError, match="storage budget"):
        handler(EVENT, s3_client=client, storage_budget=99)
    client.download_file.assert_not_called()


def test_fallback_s3_methods(mocker):
    client = mocker.MagicMock(spec=["list_objects_v2", "get_object", "upload_file"])
    client.list_objects_v2.return_value = {"Contents": [{"Key": PREFIX + "file.pdf", "Size": 4}]}
    client.get_object.return_value = {"Body": io.BytesIO(b"data")}

    def convert(input_path, output_path, **kwargs):
        with open(output_path, "w") as output:
            output.write("header\nrecord\n")
        return 0

    mocker.patch("pdf2csv.lambda_handler.process_input", side_effect=convert)
    assert handler(EVENT, s3_client=client)["status"] == "SUCCEEDED"
    client.upload_file.assert_called_once()


@pytest.mark.parametrize("operation", ["list", "download", "upload"])
def test_s3_failures(mocker, operation):
    client = create_fake_s3_client({PREFIX + "file.pdf": (b"data", 4)})
    error = ClientError({"Error": {"Code": "AccessDenied", "Message": "Denied"}}, "S3")
    if operation == "list":
        client.get_paginator.side_effect = error
    elif operation == "download":
        client.download_file.side_effect = error
    else:
        client.put_object.side_effect = error

        def convert(input_path, output_path, **kwargs):
            with open(output_path, "w") as output:
                output.write("header\nrecord\n")
            return 0

        mocker.patch("pdf2csv.lambda_handler.process_input", side_effect=convert)
    with pytest.raises(Pdf2CsvError, match="S3 (read|write) failure"):
        handler(EVENT, s3_client=client)

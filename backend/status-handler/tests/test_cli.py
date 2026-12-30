import json

from status_handler.cli import main


def test_cli_invokes_handler_with_event(monkeypatch, capsys):
    monkeypatch.setattr("status_handler.cli.handler", lambda event: {"event": event})

    assert main(["--event", '{"httpMethod":"OPTIONS"}']) == 0
    assert json.loads(capsys.readouterr().out) == {"event": {"httpMethod": "OPTIONS"}}


def test_cli_rejects_invalid_json(capsys):
    assert main(["--event", "{"]) == 1
    captured = capsys.readouterr()
    assert not captured.out
    assert "Error" in captured.err


def test_cli_rejects_non_object_event(capsys):
    assert main(["--event", "[]"]) == 1
    assert "object" in capsys.readouterr().err


def test_cli_reports_handler_error(monkeypatch, capsys):
    def fail(event):
        raise RuntimeError("failed")

    monkeypatch.setattr("status_handler.cli.handler", fail)
    assert main(["--event", "{}"]) == 1
    captured = capsys.readouterr()
    assert not captured.out
    assert "failed" in captured.err
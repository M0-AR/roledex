import json

from app.cli import main


def test_cli_init_stats_and_export(fresh_db, capsys):
    assert main(["init-db"]) == 0
    capsys.readouterr()

    assert main(["stats"]) == 0
    stats = json.loads(capsys.readouterr().out)
    assert stats["total_jobs"] == 0

    assert main(["export-day", "--day", "2026-01-02"]) == 0
    manifest = json.loads(capsys.readouterr().out)
    assert manifest["day"] == "2026-01-02"
    assert manifest["rows"] == 0

    assert main([]) == 2
    assert "usage" in capsys.readouterr().out.lower()


def test_cli_fetch_job(fresh_db, capsys, monkeypatch):
    from tests.test_runner import detail_html, make_client

    state = {
        "pages": {},
        "details": {4321: detail_html("Recovered Role", "Python and SQL role.")},
    }
    monkeypatch.setattr("app.collector.http.GuestClient", lambda: make_client(state))
    assert main(["fetch-job", "4321"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert len(payload) == 1
    assert payload[0]["job_id"] == 4321
    assert payload[0]["status"] == "ok"
    assert payload[0]["created"] is True
    assert payload[0]["http_stats"]["2xx"] == 1


def test_cli_delete_retention_and_provenance_export(fresh_db, capsys):
    assert main(["delete"]) == 2
    assert "error" in json.loads(capsys.readouterr().out)

    assert main(["delete", "--from", "2026-01-10", "--to", "2026-01-10", "--actor", "cli"]) == 0
    deleted = json.loads(capsys.readouterr().out)
    assert deleted["action"] == "delete_range"
    assert deleted["actor"] == "cli"
    assert deleted["date_from"] == "2026-01-10"
    assert deleted["counts"]["jobs"] == 0

    assert main(["retention", "--actor", "cli"]) == 0
    retained = json.loads(capsys.readouterr().out)
    assert retained["action"] == "retention"
    assert retained["actor"] == "cli"

    assert main(["export-day", "--day", "2026-01-02", "--include-provenance"]) == 0
    manifest = json.loads(capsys.readouterr().out)
    assert len(manifest["columns"]) == 41
    assert manifest["includes_provenance"] is True

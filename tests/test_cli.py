import io
import json
import sys
from types import SimpleNamespace

from paper_cli.cli import main
from paper_cli.commands import _raw_ids


def test_sources_command(capsys):
    code = main(["sources"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    names = {row["name"] for row in payload["data"]["results"]}
    assert {"pubmed", "europepmc", "arxiv", "openalex", "crossref"} <= names


def test_schema_search(capsys):
    code = main(["schema", "search"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    names = {arg["name"] for arg in payload["data"]["args"]}
    assert {"query", "source", "limit", "sort"} <= names
    assert payload["data"]["args"][0]["type"] == "str"


def test_validation_error_is_json(capsys):
    code = main(["get", "not-an-id"])
    assert code == 2
    err = json.loads(capsys.readouterr().err)
    assert err["ok"] is False
    assert err["error"]["type"] == "validation"
    assert "hint" in err["error"]


def test_unknown_command(capsys):
    code = main(["nope"])
    assert code == 2
    err = json.loads(capsys.readouterr().err)
    assert err["error"]["type"] == "validation"


def test_config_show_masks(capsys):
    code = main(["config", "show"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert "cache_dir" in payload["data"]
    assert "ncbi_api_key" in payload["data"]


def test_schema_nested_command(capsys):
    code = main(["schema", "trial", "search"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    names = {arg["name"] for arg in payload["data"]["args"]}
    assert {"query", "status", "phase", "sponsor"} <= names


def test_get_rejects_unknown_with(capsys):
    code = main(["get", "PMID:26017442", "--with", "bogus"])
    assert code == 2
    err = json.loads(capsys.readouterr().err)
    assert err["error"]["type"] == "validation"


def test_get_dash_reads_stdin_without_treating_dash_as_id(monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO("PMID:1\n"))
    assert _raw_ids(SimpleNamespace(ids=["-"], ids_file=None)) == ["PMID:1"]

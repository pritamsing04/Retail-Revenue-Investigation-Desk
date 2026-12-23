from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from urllib.error import URLError

import duckdb
import pytest

pytest.importorskip("jsonschema")

from retail_desk.brief import generate, load_schema, render, validate_response
from retail_desk.brief_evidence import BriefError, collect_evidence, parse_week
from retail_desk.brief_provider import fixture_response, openai_response, strict_json
from test_export_powerbi import fixture_database


DEMO = "2020-01-27"


@pytest.fixture(scope="module")
def database(tmp_path_factory):
    return fixture_database(tmp_path_factory.mktemp("brief-db"))[0]


@pytest.fixture(scope="module")
def packet(database):
    return collect_evidence(database, parse_week(DEMO))


def test_valid_packet_rerun_and_trace(database, tmp_path, packet):
    first, second = tmp_path / "one", tmp_path / "two"
    assert generate(database, DEMO, first)["status"] == "limited"
    generate(database, DEMO, second)
    for name in ("evidence.json", "response.json", "brief.md", "run_status.json"):
        assert (first / name).read_bytes() == (second / name).read_bytes()
    saved = json.loads((first / "response.json").read_text())
    evidence = json.loads((first / "evidence.json").read_text())
    brief = (first / "brief.md").read_text()
    assert evidence == packet
    assert validate_response(evidence, saved) == saved
    measured = next(item for item in evidence["metrics"] if item["kind"] == "delta_net")
    claim = next(item for item in saved["claims"] if item["ref"] == measured["ref"])
    invoice = evidence["invoices"][0]
    assert saved["invoices"][0]["ref"] == invoice["ref"]
    with duckdb.connect(str(database), read_only=True) as db:
        sql_delta, bps = db.execute("""
            SELECT delta_net, round(net_change_pct * 100)::BIGINT FROM weekly_bridge WHERE week_start = ?
        """, [DEMO]).fetchone()
        key, invoice_id, net = db.execute("""
            SELECT invoice_key, invoice_id, invoice_net FROM invoice_watchlist WHERE week_start = ?
        """, [DEMO]).fetchone()
    assert measured["value"] == claim["value"] == str(int(sql_delta * 10 ** 18))
    assert next(item for item in saved["claims"] if item["kind"] == "net_change_basis_points")["value"] == str(bps)
    assert invoice["invoice_key"] == saved["invoices"][0]["invoice_key"] == key
    assert saved["invoices"][0]["invoice_id"] == invoice_id == "000031"
    assert saved["invoices"][0]["net_units"] == str(int(net * 10 ** 18))
    assert measured["ref"] in brief and invoice["ref"] in brief
    assert "Fixture mode" in brief and "Review lead rank 1, invoice ID 000031" in brief
    serialized = json.dumps(packet)
    assert "Widget" not in serialized
    assert not any(field in serialized for field in ("customer_id", "source_row", "description", "raw_values"))


@pytest.mark.parametrize("bad_field,replacement", [
    ("value", "999999"), ("unit", "basis_points"), ("kind", "current_net_value"),
    ("ref", "weekly_bridge/2020-01-27/current_net_value"), ("direction", "positive"),
])
def test_reject_unsupported_metric(packet, bad_field, replacement):
    response = fixture_response(packet)
    change = next(item for item in response["claims"] if item["kind"] == "delta_net")
    change[bad_field] = replacement
    with pytest.raises(BriefError, match="unsupported claim"):
        validate_response(packet, response)


@pytest.mark.parametrize("field,replacement", [
    ("dimension_key", "00099"), ("rank", 2), ("direction", "positive"),
])
def test_reject_wrong_contribution(packet, field, replacement):
    response = fixture_response(packet)
    product = next(item for item in response["claims"] if item["kind"] == "product_change")
    product[field] = replacement
    with pytest.raises(BriefError, match="unsupported claim"):
        validate_response(packet, response)


@pytest.mark.parametrize("field,replacement", [
    ("invoice_key", "999999"), ("invoice_id", "999999"),
    ("ref", "invoice_watchlist/2020-01-20/000031"),
])
def test_reject_wrong_invoice(packet, field, replacement):
    response = fixture_response(packet)
    response["invoices"][0][field] = replacement
    with pytest.raises(BriefError, match="unsupported invoice"):
        validate_response(packet, response)


def test_reject_week_scope_and_missing_required_coverage(packet):
    response = fixture_response(packet)
    for field, value in (("week", "2020-01-20"), ("packet_id", "sha256:" + "0" * 64)):
        altered = deepcopy(response)
        altered[field] = value
        with pytest.raises(BriefError, match="does not match"):
            validate_response(packet, altered)
    for kind in ("delta_net", "delta_gross", "cancellation_effect", "product_change", "country_change"):
        altered = deepcopy(response)
        altered["claims"] = [claim for claim in altered["claims"] if claim["kind"] != kind]
        with pytest.raises(BriefError, match="required metric or leading negative"):
            validate_response(packet, altered)
    with pytest.raises(BriefError, match="at least one"):
        validate_response(packet, dict(response, invoices=[]))
    with pytest.raises(BriefError, match="every packet omission"):
        validate_response(packet, dict(response, missing_evidence=[]))
    with pytest.raises(BriefError, match="schema validation"):
        validate_response(packet, dict(response, prose="Unsupported cause"))


def test_limited_week_and_missing_baseline(database, tmp_path):
    for week, omission in (("2020-01-13", "baseline_unassessed"), ("2020-02-10", "baseline_missing")):
        out = tmp_path / week
        assert generate(database, week, out)["status"] == "limited"
        evidence = json.loads((out / "evidence.json").read_text())
        response = json.loads((out / "response.json").read_text())
        assert {"watchlist_empty", "comparison_unavailable", omission} <= set(evidence["missing_evidence"])
        assert evidence["invoices"] == []
        assert not any(claim["kind"] == "delta_net" for claim in response["claims"])
        markdown = (out / "brief.md").read_text()
        assert "Comparison unavailable" in markdown
        if omission == "baseline_missing":
            assert "The bridge did not supply coverage for the exact prior Monday." in markdown
        validate_response(evidence, response)


def test_missing_credentials_removes_old_brief_and_exits_nonzero(database, tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    generate(database, DEMO, tmp_path)
    result = subprocess.run([
        sys.executable, "-m", "retail_desk.brief", "--db", str(database), "--week", DEMO,
        "--mode", "live", "--model", "test-model", "--out", str(tmp_path),
    ], check=False, capture_output=True, text=True, cwd=Path(__file__).resolve().parents[1])
    assert result.returncode == 1 and "missing_credentials" in result.stderr
    assert not any((tmp_path / name).exists() for name in ("brief.md", "evidence.json", "response.json"))
    status = json.loads((tmp_path / "run_status.json").read_text())
    assert status["status"] == "failed" and status["mode"] == "live"
    assert status["error_code"] == "missing_credentials"


@pytest.mark.parametrize("text", ["not JSON", '{"a": 1, "a": 2}', '{"a": NaN}', '{"a": 1} {"b": 2}'])
def test_malformed_provider_output(text):
    with pytest.raises(BriefError, match="valid JSON"):
        strict_json(text)


def test_live_adapter_uses_json_contract_and_blocks_bad_output(packet, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-key")
    raw = fixture_response(packet)
    body = {"status": "completed", "output": [{"type": "message", "content": [
        {"type": "output_text", "text": json.dumps(raw)},
    ]}]}

    class FakeConnection:
        def open(self, request, timeout):
            assert timeout == 12
            assert request.full_url == "https://api.openai.com/v1/responses"
            assert request.get_header("Authorization") == "Bearer test-only-key"
            submitted = json.loads(request.data)
            assert json.loads(submitted["input"]) == packet
            assert submitted["store"] is False
            return self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, limit):
            return json.dumps(body).encode()

    monkeypatch.setattr("retail_desk.brief_provider.build_opener", lambda *args: FakeConnection())
    schema = load_schema("response")
    assert validate_response(packet, openai_response(packet, schema, "openai", "test-model", 12)) == raw
    body["output"][0]["content"][0]["text"] = '{"broken"'
    with pytest.raises(BriefError, match="valid JSON"):
        openai_response(packet, schema, "openai", "test-model", 12)


@pytest.mark.parametrize("error,code", [
    (TimeoutError(), "provider_timeout"), (URLError("mock connection failure"), "provider_connection"),
])
def test_provider_connection_failures(packet, monkeypatch, error, code):
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-key")

    class FailedConnection:
        def open(self, request, timeout):
            raise error

    monkeypatch.setattr("retail_desk.brief_provider.build_opener", lambda *args: FailedConnection())
    with pytest.raises(BriefError) as caught:
        openai_response(packet, load_schema("response"), "openai", "test-model", 12)
    assert caught.value.code == code


@pytest.mark.parametrize("date_text", ["2020-01-28", "2020-1-27", "20200127", "2020-02-30", "0001-01-01"])
def test_reject_invalid_week(date_text):
    with pytest.raises(BriefError, match="Supply a Monday"):
        parse_week(date_text)

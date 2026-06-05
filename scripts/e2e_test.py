"""End-to-End Integration Tests for MDT Semantic Version Controller

Run with: python scripts/e2e_test.py
Or: pytest scripts/e2e_test.py -v
"""

import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import pytest

# Ensure project root is on path
PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from fastapi.testclient import TestClient

from src.api.routes import app
from src.version_chain.storage import init_db, _get_conn
from src.version_chain import engine as engine_module
from src.version_chain.dag_builder import build_dag, topological_sort
from src.conflict_detector.detector import get_dangling_events, generate_dangling_report
from src.audit_reporter.reporter import AuditReporter
from src.audit_reporter.hmac_anchor import compute_hmac, verify_hmac

# API test auth header - use the default stub key from auth.py
TEST_API_KEY = "mdtvc-api-key-stub"


# =============================================================================
# Fixtures
# =============================================================================

@pytest.fixture(scope="function", autouse=True)
def clean_engine_state():
    """Clear engine in-memory state before each test."""
    engine_module._sessions.clear()
    engine_module._references.clear()
    yield
    engine_module._sessions.clear()
    engine_module._references.clear()


@pytest.fixture(scope="function")
def clean_db(clean_engine_state):
    """Create a clean in-memory database for each test."""
    os.environ["DATABASE_URL"] = "sqlite:///:memory:"
    init_db()
    yield
    try:
        with _get_conn() as conn:
            conn.execute("DROP TABLE IF EXISTS audit_log")
            conn.execute("DROP TABLE IF EXISTS version_references")
            conn.execute("DROP TABLE IF EXISTS versions")
            conn.execute("DROP TABLE IF EXISTS sessions")
            conn.commit()
    except Exception:
        pass


@pytest.fixture(scope="function")
def client(clean_db):
    """Provide a FastAPI TestClient with clean DB and API auth header."""
    # Use the default stub API key from auth.py
    return TestClient(app, headers={"X-API-Key": TEST_API_KEY})


@pytest.fixture(scope="function")
def sample_jsonl_path():
    """Path to the sample MDT scenarios JSONL file."""
    return PROJECT_ROOT / "data" / "sample_mdt_scenarios.jsonl"


# =============================================================================
# Helpers
# =============================================================================

def ingest_jsonl(jsonl_path: Path) -> dict:
    """Ingest a JSONL file using the engine directly.

    Note: create_version expects datetime objects for timestamp.
    We parse timestamp strings using _parse_timestamp.
    """
    from src.api.cli import _load_jsonl, _parse_timestamp
    from src.version_chain.engine import create_version, register_reference

    records = _load_jsonl(str(jsonl_path))
    results = {"success": 0, "failed": 0, "errors": []}

    for record in records:
        try:
            action = record.get("action")
            if action == "create_version":
                create_version(
                    session_id=record["session_id"],
                    field=record["field"],
                    opinion_text=record["opinion_text"],
                    author_dept=record["author_dept"],
                    timestamp=_parse_timestamp(record["timestamp"]),
                    version_id=record.get("version_id"),
                    parent_version_id=record.get("parent_version_id"),
                    priority_weight=record.get("priority_weight", 0),
                )
                results["success"] += 1
            elif action == "register_reference":
                register_reference(
                    version_id=record["version_id"],
                    dept=record["reference"]["dept"],
                    decision=record["reference"]["decision"],
                    ref_timestamp=_parse_timestamp(record["reference"]["ref_timestamp"]),
                )
                results["success"] += 1
            else:
                results["failed"] += 1
        except Exception as e:
            results["failed"] += 1
            results["errors"].append(str(e))

    return results


# =============================================================================
# Test 1: Ingest → Version Chain → DAG Verification
# =============================================================================

def test_ingest_version_chain(client, sample_jsonl_path, clean_db):
    """Test: ingest sample JSONL → query version chain → verify DAG structure."""
    ingest_result = ingest_jsonl(sample_jsonl_path)
    assert ingest_result["failed"] == 0, f"Ingest failed: {ingest_result['errors']}"
    assert ingest_result["success"] == 25, f"Expected 25 successful ops, got {ingest_result['success']}"

    session_id = "<EXAMPLE_SESSION_A>"
    response = client.get(f"/version/{session_id}/frozen_pathology")
    assert response.status_code == 200, f"Failed to get version DAG: {response.text}"

    dag_data = response.json()
    assert dag_data["session_id"] == session_id
    assert dag_data["field"] == "frozen_pathology"
    assert len(dag_data["versions"]) >= 2

    version_ids = [v["version_id"] for v in dag_data["versions"]]
    assert "frozen_pathology_v1.0.0" in version_ids
    assert "frozen_pathology_v1.0.1" in version_ids

    topo = dag_data["topological_order"]
    idx_v1 = topo.index("frozen_pathology_v1.0.0")
    idx_v2 = topo.index("frozen_pathology_v1.0.1")
    assert idx_v1 < idx_v2, "Parent version should come before child"

    dag_nodes = dag_data["dag"]
    v2_node = dag_nodes.get("frozen_pathology_v1.0.1")
    assert v2_node is not None
    assert "frozen_pathology_v1.0.0" in v2_node["parents"]

    print(f"[PASS] test_ingest_version_chain: ingested {ingest_result['success']} ops, DAG verified")


def test_version_query_all_fields(client, sample_jsonl_path, clean_db):
    """Test querying version chain for all fields in a session."""
    ingest_jsonl(sample_jsonl_path)

    session_id = "<EXAMPLE_SESSION_A>"
    for field in ["frozen_pathology", "surgical_plan", "imaging_review"]:
        response = client.get(f"/version/{session_id}/{field}")
        assert response.status_code == 200, f"Failed to query field {field}: {response.text}"
        data = response.json()
        assert data["session_id"] == session_id
        assert data["field"] == field
        assert len(data["versions"]) >= 1

    print("[PASS] test_version_query_all_fields")


def test_get_latest_version(client, sample_jsonl_path, clean_db):
    """Test getting the latest version of a field."""
    ingest_jsonl(sample_jsonl_path)

    session_id = "<EXAMPLE_SESSION_A>"
    response = client.get(f"/version/{session_id}/frozen_pathology/latest")
    assert response.status_code == 200
    latest = response.json()
    assert latest["version_id"] == "frozen_pathology_v1.0.1"
    assert latest["parent_version_id"] == "frozen_pathology_v1.0.0"

    print("[PASS] test_get_latest_version")


# =============================================================================
# Test 2: Conflict Detection
# =============================================================================

def test_conflict_detection(client, sample_jsonl_path, clean_db):
    """Test: ingest data with dangling references → detect conflicts."""
    ingest_result = ingest_jsonl(sample_jsonl_path)
    assert ingest_result["failed"] == 0

    session_id = "<EXAMPLE_SESSION_A>"
    response = client.post("/conflict/check", json={"session_id": session_id})
    assert response.status_code == 200, f"Conflict check failed: {response.text}"

    conflict_report = response.json()
    assert conflict_report["total_events"] >= 1

    events = conflict_report["events"]
    frozen_events = [e for e in events if "frozen_pathology" in e["old_version_id"]]
    assert len(frozen_events) >= 1

    event = frozen_events[0]
    assert event["old_version_id"] == "frozen_pathology_v1.0.0"
    assert event["new_version_id"] == "frozen_pathology_v1.0.1"
    assert event["time_delta_seconds"] == 720

    print(f"[PASS] test_conflict_detection: {conflict_report['total_events']} events")


def test_conflict_detection_get_endpoint(client, sample_jsonl_path, clean_db):
    """Test GET /conflict/{session_id} endpoint."""
    ingest_jsonl(sample_jsonl_path)

    session_id = "<EXAMPLE_SESSION_A>"
    response = client.get(f"/conflict/{session_id}")
    assert response.status_code == 200
    report = response.json()
    assert "total_events" in report
    assert "events" in report
    assert "summary" in report

    print("[PASS] test_conflict_detection_get_endpoint")


# =============================================================================
# Test 3: Report Generation & HMAC
# =============================================================================

def test_report_generation_json(client, sample_jsonl_path, clean_db):
    """Test: generate JSON report → verify format."""
    ingest_jsonl(sample_jsonl_path)

    session_id = "<EXAMPLE_SESSION_A>"
    response = client.get(f"/report/{session_id}/json")
    assert response.status_code == 200, f"Report JSON failed: {response.text}"

    report = response.json()
    assert report["session_id"] == session_id
    assert report["report_type"] == "compliance_json"
    assert "version_chain_report" in report
    assert "conflict_report" in report

    vc_report = report["version_chain_report"]
    assert "session_id" in vc_report
    assert "fields" in vc_report
    assert len(vc_report["fields"]) >= 3

    print("[PASS] test_report_generation_json")


def test_report_generation_html(client, sample_jsonl_path, clean_db):
    """Test: generate HTML report → verify format."""
    ingest_jsonl(sample_jsonl_path)

    session_id = "<EXAMPLE_SESSION_A>"
    response = client.get(f"/report/{session_id}/html")
    assert response.status_code == 200, f"Report HTML failed: {response.text}"

    html_report = response.json()
    assert html_report["session_id"] == session_id
    assert "html_content" in html_report
    html_content = html_report["html_content"]
    assert len(html_content) > 1000

    print(f"[PASS] test_report_generation_html: {len(html_content)} chars")


def test_report_anchoring(client, sample_jsonl_path, clean_db):
    """Test: generate report → verify HMAC anchoring."""
    ingest_jsonl(sample_jsonl_path)

    session_id = "<EXAMPLE_SESSION_A>"
    secret_key = "test-secret-key-12345"

    response = client.get(f"/report/{session_id}/json")
    assert response.status_code == 200
    report = response.json()
    report_content = json.dumps(report, sort_keys=True, ensure_ascii=False)

    hmac_value = compute_hmac(report_content, secret_key)
    assert len(hmac_value) == 64

    is_valid = verify_hmac(report_content, hmac_value, secret_key)
    assert is_valid is True

    tampered = report_content.replace("frozen_pathology", "tampered_pathology")
    is_valid_tampered = verify_hmac(tampered, hmac_value, secret_key)
    assert is_valid_tampered is False

    print("[PASS] test_report_anchoring")


def test_compliance_package_generation(client, sample_jsonl_path, clean_db):
    """Test generating a full compliance package."""
    ingest_jsonl(sample_jsonl_path)

    session_id = "<EXAMPLE_SESSION_A>"
    reporter = AuditReporter(session_id=session_id)
    pkg = reporter.generate_compliance_package()

    assert "package_id" in pkg
    assert "version_chain_report" in pkg
    assert "conflict_report" in pkg
    assert "html_report_length" in pkg
    assert "audit_log" in pkg
    assert pkg["html_report_length"] > 1000

    print("[PASS] test_compliance_package_generation")


# =============================================================================
# Test 4: API Endpoints
# =============================================================================

def test_api_health(client):
    """Test GET /health endpoint."""
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "timestamp" in data
    print("[PASS] test_api_health")


def test_api_ready(client):
    """Test GET /ready endpoint."""
    response = client.get("/ready")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] in ["ready", "not_ready"]
    assert "database" in data
    print("[PASS] test_api_ready")


def test_api_metrics(client, sample_jsonl_path, clean_db):
    """Test GET /metrics endpoint."""
    ingest_jsonl(sample_jsonl_path)

    response = client.get("/metrics")
    assert response.status_code == 200
    data = response.json()
    assert "total_versions" in data
    assert "total_sessions" in data
    assert "dangling_events_count" in data
    assert data["total_versions"] >= 20, f"Expected >=20, got {data['total_versions']}"
    print(f"[PASS] test_api_metrics: {data['total_versions']} versions")


def test_api_version_endpoints(client, sample_jsonl_path, clean_db):
    """Test version management API endpoints."""
    ingest_jsonl(sample_jsonl_path)

    session_id = "<EXAMPLE_SESSION_A>"
    field = "frozen_pathology"

    response = client.get(f"/version/{session_id}/{field}")
    assert response.status_code == 200

    response = client.get(f"/version/{session_id}/{field}/latest")
    assert response.status_code == 200
    latest = response.json()
    assert latest["version_id"] == "frozen_pathology_v1.0.1"

    print("[PASS] test_api_version_endpoints")


def test_api_conflict_endpoints(client, sample_jsonl_path, clean_db):
    """Test conflict detection API endpoints."""
    ingest_jsonl(sample_jsonl_path)

    session_id = "<EXAMPLE_SESSION_A>"

    response = client.post("/conflict/check", json={"session_id": session_id})
    assert response.status_code == 200
    data = response.json()
    assert data["total_events"] >= 1

    response = client.get(f"/conflict/{session_id}")
    assert response.status_code == 200
    assert "events" in response.json()

    print("[PASS] test_api_conflict_endpoints")


def test_api_report_endpoints(client, sample_jsonl_path, clean_db):
    """Test report generation API endpoints."""
    ingest_jsonl(sample_jsonl_path)

    session_id = "<EXAMPLE_SESSION_A>"

    response = client.get(f"/report/{session_id}")
    assert response.status_code == 200

    response = client.get(f"/report/{session_id}/json")
    assert response.status_code == 200
    assert response.json()["report_type"] == "compliance_json"

    response = client.get(f"/report/{session_id}/html")
    assert response.status_code == 200
    assert "html_content" in response.json()

    print("[PASS] test_api_report_endpoints")


def test_api_config_endpoints(client, sample_jsonl_path, clean_db):
    """Test config API endpoints."""
    ingest_jsonl(sample_jsonl_path)

    response = client.get("/config/priority")
    assert response.status_code == 200
    data = response.json()
    assert "priority_rules" in data
    assert "dept_mapping" in data
    assert "alert_thresholds" in data

    response = client.post("/config/reload")
    assert response.status_code == 200
    assert response.json()["status"] == "success"

    print("[PASS] test_api_config_endpoints")


# =============================================================================
# Test 5: CLI Commands (via direct function calls)
# =============================================================================

def test_cli_ingest_command(sample_jsonl_path, clean_db):
    """Test CLI ingest via direct function call."""
    from src.api.cli import _load_jsonl, _parse_timestamp
    from src.version_chain.engine import create_version, register_reference

    records = _load_jsonl(str(sample_jsonl_path))
    success_count = 0
    for record in records:
        action = record.get("action")
        if action == "create_version":
            create_version(
                session_id=record["session_id"],
                field=record["field"],
                opinion_text=record["opinion_text"],
                author_dept=record["author_dept"],
                timestamp=_parse_timestamp(record["timestamp"]),
                version_id=record.get("version_id"),
                parent_version_id=record.get("parent_version_id"),
                priority_weight=record.get("priority_weight", 0),
            )
            success_count += 1
        elif action == "register_reference":
            register_reference(
                version_id=record["version_id"],
                dept=record["reference"]["dept"],
                decision=record["reference"]["decision"],
                ref_timestamp=_parse_timestamp(record["reference"]["ref_timestamp"]),
            )
            success_count += 1

    assert success_count == 25, f"Expected 25, got {success_count}"
    print("[PASS] test_cli_ingest_command")


def test_cli_conflict_check_command(sample_jsonl_path, clean_db):
    """Test CLI conflict-check via direct function call."""
    from src.api.cli import _load_jsonl, _parse_timestamp
    from src.version_chain.engine import create_version, register_reference
    from src.conflict_detector.detector import get_dangling_events, generate_dangling_report

    records = _load_jsonl(str(sample_jsonl_path))
    for record in records:
        action = record.get("action")
        if action == "create_version":
            create_version(
                session_id=record["session_id"],
                field=record["field"],
                opinion_text=record["opinion_text"],
                author_dept=record["author_dept"],
                timestamp=_parse_timestamp(record["timestamp"]),
                version_id=record.get("version_id"),
                parent_version_id=record.get("parent_version_id"),
                priority_weight=record.get("priority_weight", 0),
            )
        elif action == "register_reference":
            register_reference(
                version_id=record["version_id"],
                dept=record["reference"]["dept"],
                decision=record["reference"]["decision"],
                ref_timestamp=_parse_timestamp(record["reference"]["ref_timestamp"]),
            )

    session_id = "<EXAMPLE_SESSION_A>"
    events = get_dangling_events(session_id)
    report = generate_dangling_report(events)
    assert report["total_events"] >= 1

    print(f"[PASS] test_cli_conflict_check_command: {report['total_events']} events")


def test_cli_report_command(sample_jsonl_path, clean_db):
    """Test CLI report generation via direct function call."""
    from src.api.cli import _load_jsonl, _parse_timestamp
    from src.version_chain.engine import create_version, register_reference
    from src.audit_reporter.reporter import AuditReporter

    records = _load_jsonl(str(sample_jsonl_path))
    for record in records:
        action = record.get("action")
        if action == "create_version":
            create_version(
                session_id=record["session_id"],
                field=record["field"],
                opinion_text=record["opinion_text"],
                author_dept=record["author_dept"],
                timestamp=_parse_timestamp(record["timestamp"]),
                version_id=record.get("version_id"),
                parent_version_id=record.get("parent_version_id"),
                priority_weight=record.get("priority_weight", 0),
            )
        elif action == "register_reference":
            register_reference(
                version_id=record["version_id"],
                dept=record["reference"]["dept"],
                decision=record["reference"]["decision"],
                ref_timestamp=_parse_timestamp(record["reference"]["ref_timestamp"]),
            )

    session_id = "<EXAMPLE_SESSION_A>"
    reporter = AuditReporter(session_id=session_id)

    json_report = reporter.generate_version_chain_report()
    assert "session_id" in json_report
    assert "fields" in json_report

    html_report = reporter.generate_html_report()
    assert len(html_report) > 1000

    print("[PASS] test_cli_report_command")


def test_cli_config_commands(clean_db):
    """Test CLI config commands via direct function call."""
    from src.priority_arbiter.config_loader import get_default_loader
    from scripts.validate_config import run_validation

    config_path = PROJECT_ROOT / "config.yaml"

    loader = get_default_loader()
    assert loader is not None

    result = run_validation(str(config_path), verbose=False)
    assert result is True

    print("[PASS] test_cli_config_commands")


# =============================================================================
# Test 6: FHIR Adapter
# =============================================================================

def test_fhir_provenance_endpoints(client, sample_jsonl_path, clean_db):
    """Test FHIR Provenance endpoints."""
    ingest_jsonl(sample_jsonl_path)

    session_id = "<EXAMPLE_SESSION_A>"

    response = client.get(f"/fhir/provenance/{session_id}")
    assert response.status_code == 200
    data = response.json()
    assert "bundle" in data
    assert "provenance_count" in data
    assert data["is_valid"] is True

    response = client.post("/fhir/validate", json={
        "resourceType": "Provenance",
        "id": "test",
        "target": [{"reference": "Observation/123"}],
        "agent": [{"role": [{"coding": [{"code": "author"}]}]}],
        "entity": [{"what": {"reference": "Patient/456"}}],
    })
    assert response.status_code == 200
    assert response.json()["is_valid"] is True

    print("[PASS] test_fhir_provenance_endpoints")


# =============================================================================
# Test 7: Synthetic Data Script
# =============================================================================

def test_synthetic_data_generation(clean_db):
    """Test synthetic data generation script."""
    from scripts.generate_synthetic_data import generate_to_jsonl

    with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as f:
        temp_path = f.name

    try:
        generate_to_jsonl(temp_path, ["all"])

        with open(temp_path, "r", encoding="utf-8") as f:
            lines = f.readlines()
        assert len(lines) > 0, "Synthetic data file should not be empty"

        for line in lines:
            record = json.loads(line)
            # Records can be session headers (with session_title) or version records (with field)
            # At minimum, each record should have some identifying field
            has_identifying_field = (
                "session_id" in record or "version_id" in record or "field" in record
            )
            assert has_identifying_field, f"Record missing identifying fields: {list(record.keys())}"

        print(f"[PASS] test_synthetic_data_generation: {len(lines)} records")

    finally:
        Path(temp_path).unlink(missing_ok=True)


# =============================================================================
# Main
# =============================================================================

if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v", "--tb=short"]))
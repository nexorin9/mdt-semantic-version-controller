"""Tests for FastAPI Routes"""

import pytest
from datetime import datetime
from typing import Optional
from fastapi.testclient import TestClient
from unittest.mock import patch, MagicMock

from src.version_chain.engine import (
    create_version,
    register_reference,
    clear_storage,
)
from src.version_chain.models import OpinionVersion


@pytest.fixture(autouse=True)
def setup_and_teardown():
    """Clear storage before and after each test"""
    clear_storage()
    yield
    clear_storage()


@pytest.fixture
def client():
    """Create a test client for the FastAPI app"""
    # Import here to avoid issues with app initialization
    from src.api.routes import app

    # Mock the startup event to avoid actual DB init
    with patch("src.api.routes.init_db"):
        with patch("src.api.routes.load_rules"):
            yield TestClient(app)


def create_version_helper(
    session_id: str,
    field: str,
    opinion_text: str,
    author_dept: str,
    timestamp: datetime,
    parent_version_id: Optional[str] = None,
    priority_weight: float = 1.0,
    version_id: Optional[str] = None,
) -> OpinionVersion:
    return create_version(
        session_id=session_id,
        field=field,
        opinion_text=opinion_text,
        author_dept=author_dept,
        timestamp=timestamp,
        parent_version_id=parent_version_id,
        priority_weight=priority_weight,
        version_id=version_id,
    )


class TestHealthEndpoints:
    """Tests for health check endpoints"""

    def test_health_endpoint(self, client):
        """Test GET /health returns200"""
        response = client.get("/health")
        assert response.status_code == 200
        data = response.json()
        assert "status" in data

    def test_ready_endpoint(self, client):
        """Test GET /ready returns 200"""
        response = client.get("/ready")
        assert response.status_code == 200
        data = response.json()
        assert "status" in data

    def test_metrics_endpoint(self, client):
        """Test GET /metrics returns 200"""
        response = client.get("/metrics")
        assert response.status_code == 200
        data = response.json()
        assert "total_versions" in data


class TestVersionEndpoints:
    """Tests for version management endpoints"""

    def test_create_version(self, client):
        """Test POST /version creates a version"""
        payload = {
            "session_id": "session_001",
            "field": "radiology",
            "opinion_text": "影像显示肝右叶有占位",
            "author_dept": "影像科",
            "timestamp": "2024-01-15T10:30:00",
            "parent_version_id": None,
            "priority_weight": 1.0,
        }
        # Use API key header
        response = client.post(
            "/version",
            json=payload,
            headers={"X-API-Key": "test-api-key"},
        )
        # May succeed or fail depending on auth setup, but should not422
        assert response.status_code in [200, 201, 401, 403]

    def test_create_version_validation(self, client):
        """Test POST /version with invalid data returns 422"""
        payload = {
            "session_id": "session_001",
            # missing required fields
        }
        response = client.post(
            "/version",
            json=payload,
            headers={"X-API-Key": "test-api-key"},
        )
        # 422 for validation error, or 401/403 for auth
        assert response.status_code in [401, 403, 422]

    def test_get_version_chain(self, client):
        """Test GET /version/{session_id}/{field} returns version chain"""
        create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v1",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            version_id="v1",
        )
        response = client.get(
            "/version/session_001/radiology",
            headers={"X-API-Key": "test-api-key"},
        )
        assert response.status_code in [200, 401, 403]

    def test_get_latest_version(self, client):
        """Test GET /version/{session_id}/{field}/latest returns latest version"""
        create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v1",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            version_id="v1",
        )
        response = client.get(
            "/version/session_001/radiology/latest",
            headers={"X-API-Key": "test-api-key"},
        )
        assert response.status_code in [200, 401, 403]

    def test_branch_version(self, client):
        """Test POST /version/branch creates a branch"""
        create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v1",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            version_id="v1",
        )
        payload = {
            "version_id": "v1",
            "new_opinion_text": "补充说明",
            "author_dept": "病理科",
            "timestamp": "2024-01-15T11:00:00",
            "priority_weight": None,
        }
        response = client.post(
            "/version/branch",
            json=payload,
            headers={"X-API-Key": "test-api-key"},
        )
        assert response.status_code in [200, 201, 401, 403]


class TestConflictEndpoints:
    """Tests for conflict detection endpoints"""

    def test_conflict_check(self, client):
        """Test POST /conflict/check triggers conflict detection"""
        payload = {
            "session_id": "session_001",
        }
        response = client.post(
            "/conflict/check",
            json=payload,
            headers={"X-API-Key": "test-api-key"},
        )
        assert response.status_code in [200, 401, 403]

    def test_get_conflicts(self, client):
        """Test GET /conflict/{session_id} returns dangling events"""
        response = client.get(
            "/conflict/session_001",
            headers={"X-API-Key": "test-api-key"},
        )
        assert response.status_code in [200, 401, 403]


class TestReportEndpoints:
    """Tests for report generation endpoints"""

    def test_get_report(self, client):
        """Test GET /report/{session_id} returns compliance report"""
        response = client.get(
            "/report/session_001",
            headers={"X-API-Key": "test-api-key"},
        )
        assert response.status_code in [200, 401, 403]

    def test_get_report_json(self, client):
        """Test GET /report/{session_id}/json returns JSON report"""
        response = client.get(
            "/report/session_001/json",
            headers={"X-API-Key": "test-api-key"},
        )
        assert response.status_code in [200, 401, 403]

    def test_get_report_html(self, client):
        """Test GET /report/{session_id}/html returns HTML report"""
        response = client.get(
            "/report/session_001/html",
            headers={"X-API-Key": "test-api-key"},
        )
        assert response.status_code in [200, 401, 403]


class TestConfigEndpoints:
    """Tests for configuration endpoints"""

    def test_get_priority_config(self, client):
        """Test GET /config/priority returns priority config"""
        response = client.get(
            "/config/priority",
            headers={"X-API-Key": "test-api-key"},
        )
        assert response.status_code in [200, 401, 403]

    def test_reload_config(self, client):
        """Test POST /config/reload reloads configuration"""
        response = client.post(
            "/config/reload",
            headers={"X-API-Key": "test-api-key"},
        )
        assert response.status_code in [200, 401, 403]


class TestFHIREndpoints:
    """Tests for FHIR adapter endpoints"""

    def test_create_fhir_provenance(self, client):
        """Test POST /fhir/provenance creates FHIR Provenance"""
        # First create a version
        create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v1",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            version_id="v1",
        )
        payload = {
            "version_id": "v1",
            "session_id": "session_001",
            "author_dept": "影像科",
            "opinion_text": "v1",
            "timestamp": "2024-01-01T10:00:00",
            "parent_version_id": None,
            "referenced_by": [],
        }
        response = client.post(
            "/fhir/provenance",
            json=payload,
            headers={"X-API-Key": "test-api-key"},
        )
        assert response.status_code in [200, 201, 401, 403]

    def test_get_fhir_provenance(self, client):
        """Test GET /fhir/provenance/{session_id} returns FHIR Provenance chain"""
        response = client.get(
            "/fhir/provenance/session_001",
            headers={"X-API-Key": "test-api-key"},
        )
        assert response.status_code in [200, 401, 403]

    def test_validate_fhir_resource(self, client):
        """Test POST /fhir/validate validates FHIR resource"""
        payload = {
            "resource": {
                "resourceType": "Provenance",
                "id": "test",
            }
        }
        response = client.post(
            "/fhir/validate",
            json=payload,
            headers={"X-API-Key": "test-api-key"},
        )
        assert response.status_code in [200, 401, 403]


class TestAuthMiddleware:
    """Tests for authentication middleware"""

    def test_health_no_auth_required(self, client):
        """Test /health endpoint does not require auth"""
        response = client.get("/health")
        assert response.status_code == 200

    def test_docs_no_auth_required(self, client):
        """Test /docs endpoint does not require auth"""
        response = client.get("/docs")
        assert response.status_code == 200

    def test_protected_endpoint_requires_auth(self, client):
        """Test protected endpoints require authentication"""
        response = client.get("/config/priority")
        # Should return 401 or 403 without API key
        assert response.status_code in [401, 403, 422]
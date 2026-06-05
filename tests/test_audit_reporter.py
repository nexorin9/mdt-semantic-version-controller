"""Tests for Audit Reporter"""

import pytest
import tempfile
import os
from datetime import datetime
from typing import Optional

from src.version_chain.engine import (
    create_version,
    register_reference,
    clear_storage,
)
from src.version_chain.models import OpinionVersion, ReferencedDecision
from src.conflict_detector.detector import DanglingEvent
from src.audit_reporter.reporter import AuditReporter
from src.audit_reporter.hmac_anchor import (
    compute_hmac,
    verify_hmac,
    anchor_report,
    verify_report,
    generate_anchor_certificate,
)
from src.audit_reporter.compliance import (
    format_timestamp_authorized,
    format_version_chain_section,
    format_conflict_section,
    format_attribution_factors,
    generate_compliance_header,
    validate_compliance,
)


@pytest.fixture(autouse=True)
def setup_and_teardown():
    """Clear storage before and after each test"""
    clear_storage()
    yield
    clear_storage()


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


class TestAuditReporter:
    """Tests for audit reporter"""

    def test_audit_reporter_init(self):
        """Test AuditReporter initialization"""
        reporter = AuditReporter("session_001")
        assert reporter is not None
        assert reporter.session_id == "session_001"

    def test_generate_version_chain_report(self):
        """Test generating version chain report"""
        create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v1",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            version_id="v1",
        )
        create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v2",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 11, 0),
            parent_version_id="v1",
        )
        reporter = AuditReporter("session_001")
        report = reporter.generate_version_chain_report()
        assert report is not None

    def test_generate_conflict_report(self):
        """Test generating conflict report"""
        v1 = create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v1",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            version_id="v1",
        )
        register_reference("v1", "外科", "decision1", datetime(2024, 1, 1, 10, 30))
        create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v2",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 11, 0),
            parent_version_id="v1",
        )
        reporter = AuditReporter("session_001")
        report = reporter.generate_conflict_report()
        assert report is not None

    def test_generate_html_report(self):
        """Test generating HTML report"""
        create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v1",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            version_id="v1",
        )
        reporter = AuditReporter("session_001")
        html = reporter.generate_html_report()
        assert html is not None
        assert len(html) > 0

    def test_generate_compliance_package(self):
        """Test generating compliance package"""
        create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v1",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            version_id="v1",
        )
        reporter = AuditReporter("session_001")
        pkg = reporter.generate_compliance_package()
        assert pkg is not None

    def test_export_to_json(self):
        """Test exporting report to JSON"""
        create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v1",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            version_id="v1",
        )
        reporter = AuditReporter("session_001")
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            tmp_path = f.name
        try:
            reporter.export_to_json(tmp_path)
            assert os.path.exists(tmp_path)
            with open(tmp_path, "r", encoding="utf-8") as f2:
                content = f2.read()
                assert len(content) > 0
        finally:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)

    def test_export_to_html(self):
        """Test exporting report to HTML"""
        create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v1",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            version_id="v1",
        )
        reporter = AuditReporter("session_001")
        with tempfile.NamedTemporaryFile(suffix=".html", delete=False) as f:
            tmp_path = f.name
        try:
            reporter.export_to_html(tmp_path)
            assert os.path.exists(tmp_path)
        finally:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)


class TestHMACAnchor:
    """Tests for HMAC anchoring"""

    def test_compute_hmac(self):
        """Test computing HMAC"""
        content = "test report content"
        secret_key = "test-secret-key"
        hmac = compute_hmac(content, secret_key)
        assert hmac is not None
        assert len(hmac) > 0

    def test_verify_hmac_valid(self):
        """Test verifying valid HMAC"""
        content = "test report content"
        secret_key = "test-secret-key"
        hmac = compute_hmac(content, secret_key)
        assert verify_hmac(content, hmac, secret_key) is True

    def test_verify_hmac_invalid(self):
        """Test verifying invalid HMAC"""
        content = "test report content"
        secret_key = "test-secret-key"
        hmac = compute_hmac(content, secret_key)
        # Tamper with content
        assert verify_hmac(content + "tampered", hmac, secret_key) is False

    def test_anchor_and_verify_report(self):
        """Test anchoring and verifying a report"""
        content = "test report content"
        secret_key = "test-secret-key"
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            tmp_path = f.name
        try:
            with open(tmp_path, "w", encoding="utf-8") as f2:
                f2.write(content)
            anchor_report(tmp_path, secret_key)
            result = verify_report(tmp_path, secret_key)
            assert result["is_valid"] is True
            # Tamper and verify
            with open(tmp_path, "a", encoding="utf-8") as f3:
                f3.write("tampered")
            result2 = verify_report(tmp_path, secret_key)
            assert result2["is_valid"] is False
        finally:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
            anchor_path = tmp_path + ".anchor"
            if os.path.exists(anchor_path):
                os.unlink(anchor_path)

    def test_generate_anchor_certificate(self):
        """Test generating anchor certificate"""
        create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v1",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            version_id="v1",
        )
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            tmp_path = f.name
        try:
            with open(tmp_path, "w", encoding="utf-8") as f2:
                f2.write('{"test": "content"}')
            cert = generate_anchor_certificate("session_001", tmp_path)
            assert cert is not None
            assert "session_id" in cert
        finally:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)


class TestCompliance:
    """Tests for compliance formatting"""

    def test_format_timestamp_authorized(self):
        """Test formatting authorized timestamp"""
        ts = datetime(2024, 1, 1, 10, 0, 0)
        formatted = format_timestamp_authorized(ts, "device")
        assert formatted is not None
        assert len(formatted) > 0

    def test_format_version_chain_section(self):
        """Test formatting version chain section"""
        v1 = OpinionVersion(
            version_id="v1",
            field="radiology",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            opinion_text="v1",
            parent_version_id=None,
            priority_weight=1.0,
        )
        section = format_version_chain_section([v1])
        assert section is not None
        assert len(section) > 0

    def test_format_conflict_section(self):
        """Test formatting conflict section"""
        v1 = OpinionVersion(
            version_id="v1",
            field="radiology",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            opinion_text="v1",
            parent_version_id=None,
            priority_weight=1.0,
        )
        v2 = OpinionVersion(
            version_id="v2",
            field="radiology",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 11, 0),
            opinion_text="v2",
            parent_version_id="v1",
            priority_weight=1.0,
        )
        ref = ReferencedDecision(
            dept="外科",
            decision="decision1",
            ref_version_id="v1",
            ref_timestamp=datetime(2024, 1, 1, 10, 30),
        )
        event = DanglingEvent(
            old_version=v1,
            new_version=v2,
            referencing_decision=ref,
            time_delta_seconds=3600.0,
            is_intraoperative=False,
            session_id="session_001",
            field="radiology",
        )
        section = format_conflict_section([event])
        assert section is not None

    def test_format_attribution_factors(self):
        """Test formatting attribution factors"""
        factors = ["外科引用窗口过短", "设备时钟偏差"]
        formatted = format_attribution_factors(factors)
        assert formatted is not None
        assert len(formatted) > 0

    def test_generate_compliance_header(self):
        """Test generating compliance header"""
        header = generate_compliance_header("session_001")
        assert header is not None
        assert "session_id" in header or len(header) > 0

    def test_validate_compliance(self):
        """Test validating compliance"""
        report = {
            "session_id": "session_001",
            "report_type": "compliance",
            "generated_at": datetime.now().isoformat(),
        }
        result = validate_compliance(report)
        assert isinstance(result, dict)
        assert "valid" in result or "errors" in result
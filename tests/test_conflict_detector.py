"""Tests for Conflict Detector"""

import pytest
from datetime import datetime
from typing import Optional

from src.version_chain.engine import (
    create_version,
    register_reference,
    clear_storage,
    get_session,
)
from src.version_chain.models import OpinionVersion, ReferencedDecision
from src.version_chain.dag_builder import build_dag
from src.conflict_detector.detector import (
    detect_dangling_reference,
    get_dangling_events,
    compute_time_delta,
    is_intraoperative_scenario,
    generate_dangling_report,
    DanglingEvent,
)
from src.conflict_detector.tracker import (
    track_reference,
    get_references,
    get_reference_chain,
    is_version_still_active,
    get_active_referrers,
)
from src.conflict_detector.notifier import (
    build_alert_message,
    generate_attribution_factors,
    build_recommended_actions,
    format_alert_json,
)
from src.conflict_detector.event_bus import (
    EventBus,
    AlertRateLimiter,
    WebhookHandler,
    FileHandler,
    LogHandler,
    route_alert,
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


class TestDanglingEventDetector:
    """Tests for dangling reference detection"""

    def test_detect_dangling_reference_false(self):
        """Test that unreferenced version is not dangling"""
        v1 = create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v1",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            version_id="v1",
        )
        assert detect_dangling_reference("v1") is False

    def test_detect_dangling_reference_true(self):
        """Test that referenced version with child is dangling"""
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
        assert detect_dangling_reference("v1") is True

    def test_get_dangling_events(self):
        """Test getting all dangling events for a session"""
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
        events = get_dangling_events("session_001")
        assert len(events) >= 1
        assert events[0].old_version.version_id == "v1"

    def test_get_dangling_events_empty_session(self):
        """Test dangling events for non-existent session"""
        events = get_dangling_events("nonexistent_session")
        assert events == []

    def test_compute_time_delta(self):
        """Test computing time delta between versions"""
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
        delta = compute_time_delta(v1, v2)
        assert delta == 3600.0  # 1 hour in seconds

    def test_is_intraoperative_scenario_false(self):
        """Test non-intraoperative scenario detection"""
        create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v1",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            version_id="v1",
        )
        # Only one version, not intraoperative
        assert is_intraoperative_scenario("session_001") is False

    def test_generate_dangling_report(self):
        """Test generating dangling report"""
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
        events = get_dangling_events("session_001")
        report = generate_dangling_report(events)
        assert report["total_events"] >= 1
        assert "events" in report


class TestReferenceTracker:
    """Tests for reference tracking"""

    def test_track_reference(self):
        """Test tracking a reference"""
        v1 = create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v1",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            version_id="v1",
        )
        ref = track_reference(
            version_id="v1",
            dept="外科",
            decision="同意影像报告",
            ref_timestamp=datetime(2024, 1, 1, 10, 30),
        )
        assert ref.dept == "外科"
        assert ref.ref_version_id == "v1"

    def test_get_references(self):
        """Test getting references for a version"""
        v1 = create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v1",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            version_id="v1",
        )
        track_reference("v1", "外科", "decision1", datetime(2024, 1, 1, 10, 30))
        track_reference("v1", "病理科", "decision2", datetime(2024, 1, 1, 11, 0))
        refs = get_references("v1")
        assert len(refs) == 2

    def test_get_reference_chain(self):
        """Test getting reference chain"""
        v1 = create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v1",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            version_id="v1",
        )
        track_reference("v1", "外科", "decision1", datetime(2024, 1, 1, 10, 30))
        chain = get_reference_chain("v1")
        assert chain is not None
        assert hasattr(chain, "root_version_id")
        assert hasattr(chain, "chain")

    def test_is_version_still_active(self):
        """Test checking if version is still active"""
        v1 = create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v1",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            version_id="v1",
        )
        track_reference("v1", "外科", "decision1", datetime(2024, 1, 1, 10, 30))
        # v1 is referenced but has no child, so it should be active
        assert is_version_still_active("v1") is True
        # Create child version
        create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v2",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 11, 0),
            parent_version_id="v1",
        )
        # Now v1 is dangling (referenced but has a child)
        assert is_version_still_active("v1") is False

    def test_get_active_referrers(self):
        """Test getting active referrers"""
        v1 = create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v1",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            version_id="v1",
        )
        track_reference("v1", "外科", "decision1", datetime(2024, 1, 1, 10, 30))
        # v1 is referenced and has no child, so it should be active
        active = get_active_referrers("session_001")
        assert len(active) >= 1


class TestAlertNotifier:
    """Tests for alert notification"""

    def test_build_alert_message(self):
        """Test building alert message"""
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
        msg = build_alert_message(event)
        assert "v1" in msg or "old_version" in msg

    def test_generate_attribution_factors(self):
        """Test generating attribution factors"""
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
        factors = generate_attribution_factors(event)
        assert isinstance(factors, list)

    def test_build_recommended_actions(self):
        """Test building recommended actions"""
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
        actions = build_recommended_actions(event)
        assert isinstance(actions, list)

    def test_format_alert_json(self):
        """Test formatting alert as JSON"""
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
        alert_json = format_alert_json(event)
        assert alert_json is not None
        assert isinstance(alert_json, dict)
        assert "alert_code" in alert_json or "old_version_id" in alert_json


class TestEventBus:
    """Tests for event bus and alert routing"""

    def test_event_bus_register_and_emit(self):
        """Test registering handlers and emitting events"""
        from src.conflict_detector.event_bus import AlertHandler

        class TestHandler(AlertHandler):
            def __init__(self):
                self.received = []

            def handle(self, dangling_event, alert_json):
                self.received.append((dangling_event, alert_json))
                return True

            def get_handler_type(self) -> str:
                return "test"

        bus = EventBus()
        handler = TestHandler()
        bus.register_handler(handler, "dangling")
        assert "dangling" in bus._event_types

    def test_alert_rate_limiter_can_send(self):
        """Test rate limiter can send"""
        limiter = AlertRateLimiter(window_seconds=60)
        assert limiter.can_send("session_001") is True

    def test_alert_rate_limiter_cooldown(self):
        """Test rate limiter cooldown"""
        limiter = AlertRateLimiter(window_seconds=60)
        limiter.can_send("session_001")  # First send
        remaining = limiter.get_remaining_cooldown("session_001")
        assert remaining > 0

    def test_route_alert_no_handlers(self):
        """Test routing alert when no handlers registered"""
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
        # Should not raise, with empty config
        result = route_alert(event, config={})
        assert isinstance(result, bool)
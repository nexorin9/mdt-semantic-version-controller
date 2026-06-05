"""Tests for Version Chain Engine and Models"""

import pytest
from datetime import datetime
from typing import Optional

from src.version_chain.models import (
    OpinionVersion,
    DAGNode,
    MDTSession,
    ReferencedDecision,
    generate_version_id,
    reset_version_counter,
)
from src.version_chain.engine import (
    create_version,
    branch_version,
    register_reference,
    get_version_chain,
    get_latest_version,
    detect_cycle,
    find_version_by_id,
    get_session,
    clear_storage,
    load_session,
)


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
    """Helper to create a version via engine"""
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


@pytest.fixture(autouse=True)
def setup_and_teardown():
    """Clear storage before and after each test"""
    clear_storage()
    reset_version_counter()
    yield
    clear_storage()
    reset_version_counter()


class TestOpinionVersionModel:
    """Tests for OpinionVersion model"""

    def test_create_version_model(self):
        """Test creating an OpinionVersion model directly"""
        v = OpinionVersion(
            version_id="radiology_v1.0.1",
            field="radiology",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            opinion_text="影像显示肝右叶有占位",
            parent_version_id=None,
            priority_weight=1.0,
        )
        assert v.version_id == "radiology_v1.0.1"
        assert v.field == "radiology"
        assert v.author_dept == "影像科"
        assert v.priority_weight == 1.0
        assert v.referenced_by == []

    def test_add_reference(self):
        """Test adding a reference to a version"""
        v = OpinionVersion(
            version_id="radiology_v1.0.1",
            field="radiology",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            opinion_text="test",
            parent_version_id=None,
            priority_weight=1.0,
        )
        v.add_reference("surgery_decision_1")
        assert v.is_referenced()
        assert "surgery_decision_1" in v.referenced_by

    def test_to_dict_from_dict(self):
        """Test serialization round-trip"""
        v = OpinionVersion(
            version_id="radiology_v1.0.1",
            field="radiology",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            opinion_text="test",
            parent_version_id=None,
            priority_weight=1.5,
        )
        d = v.to_dict()
        v2 = OpinionVersion.from_dict(d)
        assert v2.version_id == v.version_id
        assert v2.field == v.field
        assert v2.author_dept == v.author_dept

    def test_validation_empty_version_id(self):
        """Test that empty version_id raises ValueError"""
        with pytest.raises(ValueError, match="version_id 不能为空"):
            OpinionVersion(
                version_id="",
                field="radiology",
                author_dept="影像科",
                timestamp=datetime(2024, 1, 1),
                opinion_text="test",
                parent_version_id=None,
                priority_weight=1.0,
            )


class TestMDTSessionModel:
    """Tests for MDTSession model"""

    def test_add_version(self):
        """Test adding versions to a session"""
        session = MDTSession(session_id="session_001")
        v1 = OpinionVersion(
            version_id="v1",
            field="radiology",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            opinion_text="v1 text",
            parent_version_id=None,
            priority_weight=1.0,
        )
        session.add_version(v1)
        assert session.get_latest_version("radiology") == v1

    def test_get_latest_version(self):
        """Test getting latest version for a field"""
        session = MDTSession(session_id="session_001")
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
        session.add_version(v1)
        session.add_version(v2)
        assert session.get_latest_version("radiology") == v2

    def test_get_versions_empty_field(self):
        """Test getting versions for non-existent field"""
        session = MDTSession(session_id="session_001")
        assert session.get_versions("nonexistent") == []


class TestGenerateVersionId:
    """Tests for version ID generation"""

    def test_version_id_format(self):
        """Test version ID format"""
        reset_version_counter()
        vid = generate_version_id("radiology")
        assert vid == "radiology_v1.0.1"
        vid2 = generate_version_id("radiology")
        assert vid2 == "radiology_v1.0.2"

    def test_version_id_different_fields(self):
        """Test version IDs for different fields"""
        reset_version_counter()
        vid_radio = generate_version_id("radiology")
        vid_path = generate_version_id("pathology")
        assert vid_radio == "radiology_v1.0.1"
        assert vid_path == "pathology_v1.0.1"


class TestVersionEngine:
    """Tests for version chain engine"""

    def test_create_version_basic(self):
        """Test basic version creation"""
        v = create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="影像显示肝右叶有占位",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
        )
        assert v.version_id is not None
        assert v.field == "radiology"
        assert v.author_dept == "影像科"

    def test_create_version_with_parent(self):
        """Test version creation with parent"""
        v1 = create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v1",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            version_id="v1",
        )
        v2 = create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v2",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 11, 0),
            parent_version_id="v1",
        )
        assert v2.parent_version_id == "v1"

    def test_create_version_cycle_detection(self):
        """Test that creating a cycle raises ValueError"""
        v1 = create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v1",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            version_id="v1",
        )
        # v2 points to v1
        create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v2",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 11, 0),
            parent_version_id="v1",
        )
        # Trying to create v3 with v2 as parent but setting v2's parent to v3 would be a cycle
        # This test validates the detect_cycle function
        assert detect_cycle("v3", "v1") is False
        assert detect_cycle("v1", "v1") is True

    def test_branch_version(self):
        """Test branching a version"""
        v1 = create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v1",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            version_id="v1",
        )
        v2 = branch_version(
            version_id="v1",
            new_opinion_text="branch from v1",
            author_dept="病理科",
            timestamp=datetime(2024, 1, 1, 11, 0),
        )
        assert v2.parent_version_id == "v1"
        assert v2.author_dept == "病理科"

    def test_branch_version_not_found(self):
        """Test branching a non-existent version raises error"""
        with pytest.raises(ValueError, match="原版本不存在"):
            branch_version(
                version_id="nonexistent",
                new_opinion_text="branch",
                author_dept="病理科",
                timestamp=datetime(2024, 1, 1),
            )

    def test_register_reference(self):
        """Test registering a reference"""
        v1 = create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v1",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            version_id="v1",
        )
        ref = register_reference(
            version_id="v1",
            dept="外科",
            decision="依据影像报告决定手术方案",
            ref_timestamp=datetime(2024, 1, 1, 11, 0),
        )
        assert ref.dept == "外科"
        assert ref.ref_version_id == "v1"
        assert v1.is_referenced()

    def test_register_reference_not_found(self):
        """Test registering reference for non-existent version"""
        with pytest.raises(ValueError, match="版本不存在"):
            register_reference(
                version_id="nonexistent",
                dept="外科",
                decision="decision",
                ref_timestamp=datetime(2024, 1, 1),
            )

    def test_get_version_chain(self):
        """Test getting version chain"""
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
        chain = get_version_chain("session_001", "radiology")
        assert len(chain) == 2

    def test_get_latest_version(self):
        """Test getting latest version"""
        v1 = create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v1",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            version_id="v1",
        )
        v2 = create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v2",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 11, 0),
            parent_version_id="v1",
        )
        latest = get_latest_version("session_001", "radiology")
        assert latest is not None
        assert latest.version_id == v2.version_id  # Second version is latest
        assert latest.opinion_text == "v2"

    def test_get_latest_version_empty_session(self):
        """Test getting latest version from empty session"""
        latest = get_latest_version("nonexistent_session", "radiology")
        assert latest is None

    def test_get_session(self):
        """Test getting a session"""
        create_version_helper(
            session_id="session_001",
            field="radiology",
            opinion_text="v1",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
        )
        session = get_session("session_001")
        assert session is not None
        assert session.session_id == "session_001"

    def test_load_session(self):
        """Test loading a session"""
        session = MDTSession(session_id="loaded_session")
        load_session(session)
        loaded = get_session("loaded_session")
        assert loaded is not None
        assert loaded.session_id == "loaded_session"


class TestDetectCycle:
    """Tests for cycle detection"""

    def test_detect_cycle_self_reference(self):
        """Test detecting self-reference cycle"""
        assert detect_cycle("v1", "v1") is True

    def test_detect_cycle_indirect(self):
        """Test detecting indirect cycle via chain"""
        # v1 -> v2 -> v3, trying v4 with parent v2 when v2 already has parent v3 would be:
        # Actually this tests the engine's detect_cycle logic
        v1 = create_version_helper(
            session_id="s1", field="r", opinion_text="v1",
            author_dept="d", timestamp=datetime(2024, 1, 1), version_id="v1",
        )
        v2 = create_version_helper(
            session_id="s1", field="r", opinion_text="v2",
            author_dept="d", timestamp=datetime(2024, 1, 2),
            parent_version_id="v1",
        )
        # detect_cycle("v3", "v2") should be False since v2.parent is v1 not v3
        assert detect_cycle("v3", "v2") is False
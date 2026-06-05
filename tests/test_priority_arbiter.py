"""Tests for Priority Arbiter"""

import pytest
from datetime import datetime
from typing import Optional

from src.version_chain.engine import (
    create_version,
    clear_storage,
)
from src.version_chain.models import OpinionVersion
from src.priority_arbiter.rules_engine import (
    PriorityRule,
    OverrideCondition,
    load_rules,
    get_rules,
    compute_priority,
    get_dept_weight,
    get_override_weight,
    get_exception_weight,
    clear_rules,
)
from src.priority_arbiter.arbitrator import (
    Arbitrator,
    arbitrate,
    suggest_final_opinion,
    explain_conflict,
)
from src.priority_arbiter.config_loader import (
    ConfigLoader,
)


@pytest.fixture(autouse=True)
def setup_and_teardown():
    """Clear storage and rules before and after each test"""
    clear_storage()
    clear_rules()
    yield
    clear_storage()
    clear_rules()


class TestPriorityRuleEngine:
    """Tests for priority rule engine"""

    def test_priority_rule_to_dict(self):
        """Test PriorityRule serialization"""
        rule = PriorityRule(
            dept="影像科",
            base_weight=70.0,
            override_conditions=[
                OverrideCondition(
                    condition_type="frozen_pathology",
                    weight_delta=10.0,
                    description="术中冰冻病理权重增量",
                )
            ],
            exceptions=["emergency"],
        )
        d = rule.to_dict()
        assert d["dept"] == "影像科"
        assert d["base_weight"] == 70.0
        assert len(d["override_conditions"]) == 1

    def test_priority_rule_from_dict(self):
        """Test PriorityRule deserialization"""
        d = {
            "dept": "影像科",
            "base_weight": 70.0,
            "override_conditions": [
                {
                    "condition_type": "frozen_pathology",
                    "weight_delta": 10.0,
                    "description": "术中冰冻",
                }
            ],
            "exceptions": [],
        }
        rule = PriorityRule.from_dict(d)
        assert rule.dept == "影像科"
        assert rule.base_weight == 70.0
        assert len(rule.override_conditions) == 1

    def test_compute_priority_default(self):
        """Test computing priority for unknown dept returns default"""
        priority = compute_priority("未知科室", "default")
        assert priority == 50.0

    def test_compute_priority_known_dept(self):
        """Test computing priority for known dept"""
        # Manually add a rule for testing
        from src.priority_arbiter import rules_engine
        rules_engine._rules_store["影像科"] = PriorityRule(
            dept="影像科",
            base_weight=70.0,
            override_conditions=[],
            exceptions=[],
        )
        priority = compute_priority("影像科", "default")
        assert priority == 70.0

    def test_get_dept_weight(self):
        """Test getting department base weight"""
        from src.priority_arbiter import rules_engine
        rules_engine._rules_store["影像科"] = PriorityRule(
            dept="影像科",
            base_weight=70.0,
            override_conditions=[],
            exceptions=[],
        )
        weight = get_dept_weight("影像科")
        assert weight == 70.0

    def test_get_dept_weight_unknown(self):
        """Test getting weight for unknown dept"""
        weight = get_dept_weight("未知科室")
        assert weight == 50.0

    def test_get_override_weight(self):
        """Test getting override weight"""
        from src.priority_arbiter import rules_engine
        rules_engine._rules_store["影像科"] = PriorityRule(
            dept="影像科",
            base_weight=70.0,
            override_conditions=[
                OverrideCondition(
                    condition_type="frozen_pathology",
                    weight_delta=10.0,
                    description="术中冰冻",
                )
            ],
            exceptions=[],
        )
        delta = get_override_weight("影像科", "frozen_pathology")
        assert delta == 10.0
        delta_none = get_override_weight("影像科", "unknown_type")
        assert delta_none == 0.0

    def test_get_exception_weight(self):
        """Test getting exception weight adjustment"""
        from src.priority_arbiter import rules_engine
        rules_engine._rules_store["影像科"] = PriorityRule(
            dept="影像科",
            base_weight=70.0,
            override_conditions=[],
            exceptions=["emergency"],
        )
        # Context with emergency flag
        adj = get_exception_weight("影像科", {"emergency": True})
        assert adj == -10.0
        # Context without emergency flag
        adj_no = get_exception_weight("影像科", {"other": True})
        assert adj_no == 0.0

    def test_clear_rules(self):
        """Test clearing rules"""
        from src.priority_arbiter import rules_engine
        rules_engine._rules_store["影像科"] = PriorityRule(
            dept="影像科",
            base_weight=70.0,
            override_conditions=[],
            exceptions=[],
        )
        clear_rules()
        assert get_rules() == {}


class TestArbitrator:
    """Tests for priority arbitrator"""

    def test_rank_versions_method(self):
        """Test ranking versions by priority using Arbitrator class"""
        v1 = OpinionVersion(
            version_id="v1",
            field="radiology",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            opinion_text="v1",
            parent_version_id=None,
            priority_weight=60.0,
        )
        v2 = OpinionVersion(
            version_id="v2",
            field="radiology",
            author_dept="病理科",
            timestamp=datetime(2024, 1, 1, 11, 0),
            opinion_text="v2",
            parent_version_id=None,
            priority_weight=80.0,
        )
        versions = [v1, v2]
        from src.priority_arbiter import rules_engine
        rules_engine._rules_store["影像科"] = PriorityRule(
            dept="影像科", base_weight=60.0, override_conditions=[], exceptions=[]
        )
        rules_engine._rules_store["病理科"] = PriorityRule(
            dept="病理科", base_weight=80.0, override_conditions=[], exceptions=[]
        )
        arbitrator = Arbitrator(rules=get_rules())
        ranked = arbitrator.rank_versions(versions, get_rules())
        assert ranked[0].version_id == "v2"  # Higher weight first
        assert ranked[1].version_id == "v1"

    def test_generate_arbitration_report_method(self):
        """Test generating arbitration report using Arbitrator class method"""
        from src.priority_arbiter import rules_engine
        rules_engine._rules_store["影像科"] = PriorityRule(
            dept="影像科", base_weight=60.0, override_conditions=[], exceptions=[]
        )
        rules_engine._rules_store["病理科"] = PriorityRule(
            dept="病理科", base_weight=80.0, override_conditions=[], exceptions=[]
        )
        v1 = OpinionVersion(
            version_id="v1",
            field="radiology",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            opinion_text="v1",
            parent_version_id=None,
            priority_weight=60.0,
        )
        v2 = OpinionVersion(
            version_id="v2",
            field="radiology",
            author_dept="病理科",
            timestamp=datetime(2024, 1, 1, 11, 0),
            opinion_text="v2",
            parent_version_id=None,
            priority_weight=80.0,
        )
        arbitrator = Arbitrator(rules=get_rules())
        report = arbitrator.generate_arbitration_report(v2, [v1], reasons=["病理科权重更高"])
        assert "winning_version" in report or "v2" in str(report)

    def test_explain_priority_conflict(self):
        """Test explaining priority conflict"""
        v1 = OpinionVersion(
            version_id="v1",
            field="radiology",
            author_dept="影像科",
            timestamp=datetime(2024, 1, 1, 10, 0),
            opinion_text="v1",
            parent_version_id=None,
            priority_weight=60.0,
        )
        v2 = OpinionVersion(
            version_id="v2",
            field="radiology",
            author_dept="病理科",
            timestamp=datetime(2024, 1, 1, 11, 0),
            opinion_text="v2",
            parent_version_id=None,
            priority_weight=80.0,
        )
        explanation = explain_conflict(v1, v2)
        assert explanation is not None
        assert hasattr(explanation, "version_a_id") or hasattr(explanation, "explanation")


class TestConfigLoader:
    """Tests for configuration loader"""

    def test_config_loader_init(self):
        """Test ConfigLoader initialization"""
        loader = ConfigLoader()
        assert loader is not None

    def test_validate_config_missing_fields(self):
        """Test validating config with missing required fields"""
        incomplete_config = {
            "priority_rules": {},  # missing other required fields
        }
        loader = ConfigLoader()
        errors = loader.validate_config(incomplete_config)
        assert len(errors) > 0

    def test_load_priority_rules_method(self):
        """Test loading priority rules using ConfigLoader method"""
        config = {
            "priority_rules": {
                "影像科": {
                    "base_weight": 70.0,
                    "override_conditions": [],
                    "exceptions": [],
                }
            }
        }
        loader = ConfigLoader()
        rules = loader.load_priority_rules(config)
        assert "影像科" in rules
        assert rules["影像科"].base_weight == 70.0

    def test_load_dept_mapping_method(self):
        """Test loading department mapping using ConfigLoader method"""
        config = {
            "dept_mapping": {
                "影像科": "DEPT_RADIO",
                "病理科": "DEPT_PATH",
            }
        }
        loader = ConfigLoader()
        mapping = loader.load_dept_mapping(config)
        assert mapping["影像科"].dept_id == "DEPT_RADIO"

    def test_load_alert_thresholds_method(self):
        """Test loading alert thresholds using ConfigLoader method"""
        config = {
            "alert_thresholds": {
                "dangling_reference_window_seconds": 1800,
                "session_alert_frequency_per_minute": 1,
            }
        }
        loader = ConfigLoader()
        thresholds = loader.load_alert_thresholds(config)
        assert thresholds.dangling_reference_window_seconds == 1800
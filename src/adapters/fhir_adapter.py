"""FHIR R4 Adapter for MDT Semantic Version Controller

提供 FHIR R4 兼容接口，用于对接已有 FHIR 环境。
主要映射：
- OpinionVersion → FHIR Provenance.entity.what
- MDTSession → FHIR Bundle
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, Any
import uuid

from ..version_chain.models import OpinionVersion, MDTSession, ReferencedDecision


# =============================================================================
# FHIR R4 Resource Data Classes
# =============================================================================

@dataclass
class ProvenanceAgent:
    """FHIR Provenance Agent（参与者）"""
    role: str  # 角色，如 "author"（作者）、"reviewer"（审核者）
    dept: str   # 科室

    def to_fhir(self) -> dict:
        """转换为 FHIR Provenance.agent"""
        return {
            "role": [{
                "coding": [{
                    "system": "http://terminology.hl7.org/CodeSystem/v3-ParticipationType",
                    "code": self.role,
                    "display": self._get_role_display()
                }]
            }],
            "who": {
                "display": self.dept
            }
        }

    def _get_role_display(self) -> str:
        """获取角色显示名称"""
        displays = {
            "author": "作者",
            "reviewer": "审核者",
            "informant": "信息提供方"
        }
        return displays.get(self.role, self.role)


@dataclass
class ProvenanceEntity:
    """FHIR Provenance Entity（实体）"""
    version_id: str
    field: str
    opinion_text: str
    parent_version_id: Optional[str] = None

    def to_fhir(self) -> dict:
        """转换为 FHIR Provenance.entity"""
        entity = {
            "role": "source",
            "what": {
                "reference": f"OpinionVersion/{self.version_id}",
                "display": f"{self.field}: {self.opinion_text[:50]}..."
            }
        }
        if self.parent_version_id:
            entity["target"] = [{
                "reference": f"OpinionVersion/{self.parent_version_id}"
            }]
        return entity


@dataclass
class ProvenanceResource:
    """FHIR Provenance 资源完整结构"""
    version_id: str
    session_id: str
    field: str
    timestamp: datetime
    agents: list[ProvenanceAgent]
    entities: list[ProvenanceEntity]
    referenced_by: list[str] = field(default_factory=list)

    def to_fhir(self) -> dict:
        """转换为 FHIR R4 Provenance 资源"""
        # 生成符合 FHIR R4 规范的 ID
        fhir_id = f"provenance-{self.version_id}"

        provenance = {
            "resourceType": "Provenance",
            "id": fhir_id,
            "meta": {
                "versionId": "1",
                "lastUpdated": self.timestamp.isoformat() + "Z"
            },
            "target": [{
                "reference": f"MDTSession/{self.session_id}",
                "display": f"MDT会诊会话 {self.session_id}"
            }],
            "occurredDateTime": self.timestamp.isoformat() + "Z",
            "recorded": datetime.utcnow().isoformat() + "Z",
            "agent": [agent.to_fhir() for agent in self.agents],
            "entity": [entity.to_fhir() for entity in self.entities]
        }

        # 添加签名（如果被引用）
        if self.referenced_by:
            provenance["signature"] = [{
                "type": [{
                    "system": "urn:iso-astm:E1762-2013",
                    "code": "1.2.840.10065.1.12",
                    "display": "Clinical Signature"
                }],
                "when": datetime.utcnow().isoformat() + "Z",
                "who": {
                    "reference": f"MDTSession/{self.session_id}",
                    "display": "引用决策"
                },
                "data": ",".join(self.referenced_by).encode("utf-8").hex()
            }]

        return provenance


@dataclass
class FHIRBundleEntry:
    """FHIR Bundle 条目"""
    resource: dict
    full_url: str
    resource_type: str

    def to_fhir(self) -> dict:
        """转换为 FHIR Bundle.entry"""
        return {
            "fullUrl": self.full_url,
            "resource": self.resource,
            "request": {
                "method": "POST",
                "url": self.resource_type
            }
        }


@dataclass
class FHIRBundleResource:
    """FHIR Bundle 资源（包含多个 Provenance）"""
    session_id: str
    provenances: list[ProvenanceResource]
    timestamp: datetime

    def to_fhir(self) -> dict:
        """转换为 FHIR R4 Bundle 资源"""
        entries = []

        # 添加 Provenance 条目
        for prov in self.provenances:
            fhir_prov = prov.to_fhir()
            entries.append({
                "fullUrl": f"urn:uuid:{str(uuid.uuid4())}",
                "resource": fhir_prov,
                "request": {
                    "method": "POST",
                    "url": "Provenance"
                }
            })

        # 添加 MDTSession Composition 条目（作为 summary）
        session_entry = {
            "fullUrl": f"urn:uuid:{str(uuid.uuid4())}",
            "resource": {
                "resourceType": "Composition",
                "id": f"composition-{self.session_id}",
                "status": "final",
                "type": {
                    "coding": [{
                        "system": "http://loinc.org",
                        "code": "34742-0",
                        "display": "Clinical multidisciplinary note"
                    }]
                },
                "subject": {
                    "display": f"MDT会诊会话 {self.session_id}"
                },
                "date": self.timestamp.isoformat() + "Z",
                "author": [{
                    "display": "MDT语义版本控制器"
                }],
                "title": f"MDT会诊会话 {self.session_id} 版本链报告",
                "section": [{
                    "title": "版本链",
                    "code": {
                        "coding": [{
                            "system": "http://loinc.org",
                            "code": "29545-1",
                            "display": "Physical findings"
                        }]
                    },
                    "text": {
                        "status": "generated",
                        "div": f"<div>MDT会诊会话 {self.session_id} 包含 {len(self.provenances)} 个版本记录</div>"
                    }
                }]
            },
            "request": {
                "method": "POST",
                "url": "Composition"
            }
        }
        entries.append(session_entry)

        return {
            "resourceType": "Bundle",
            "id": f"bundle-{self.session_id}",
            "meta": {
                "lastUpdated": datetime.utcnow().isoformat() + "Z"
            },
            "type": "collection",
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "entry": entries
        }


# =============================================================================
# Request/Response Models
# =============================================================================

@dataclass
class FHIRProvenanceCreateRequest:
    """创建 FHIR Provenance 的请求"""
    version_id: str
    session_id: str
    author_dept: str
    opinion_text: str
    timestamp: datetime
    parent_version_id: Optional[str] = None
    referenced_by: list[str] = field(default_factory=list)


@dataclass
class FHIRProvenanceResponse:
    """FHIR Provenance 响应"""
    provenance: dict
    version_id: str
    session_id: str


# =============================================================================
# Conversion Functions
# =============================================================================

def to_fhir_provenance(version: OpinionVersion, session_id: str) -> ProvenanceResource:
    """将 OpinionVersion 转换为 FHIR Provenance 资源

    Args:
        version: 意见版本对象
        session_id: MDT会话ID

    Returns:
        ProvenanceResource 对象

    Example:
        >>> from version_chain.models import OpinionVersion
        >>> from datetime import datetime
        >>> v = OpinionVersion(
        ...     version_id="radiology_v1.0.1",
        ...     field="radiology",
        ...     author_dept="影像科",
        ...     timestamp=datetime(2024, 1, 15, 10, 30, 0),
        ...     opinion_text="影像显示肝右叶有占位",
        ...     parent_version_id=None,
        ...     priority_weight=70.0
        ... )
        >>> prov = to_fhir_provenance(v, "SESSION_001")
        >>> fhir_dict = prov.to_fhir()
    """
    # 创建 Agent（作者）
    author_agent = ProvenanceAgent(role="author", dept=version.author_dept)

    # 创建 Entity
    entity = ProvenanceEntity(
        version_id=version.version_id,
        field=version.field,
        opinion_text=version.opinion_text,
        parent_version_id=version.parent_version_id
    )

    return ProvenanceResource(
        version_id=version.version_id,
        session_id=session_id,
        field=version.field,
        timestamp=version.timestamp,
        agents=[author_agent],
        entities=[entity],
        referenced_by=version.referenced_by
    )


def to_fhir_bundle(session: MDTSession) -> FHIRBundleResource:
    """将 MDTSession 转换为 FHIR Bundle 资源

    Args:
        session: MDT会话对象

    Returns:
        FHIRBundleResource 对象

    Example:
        >>> session = MDTSession(session_id="SESSION_001")
        >>> session.add_version(version)
        >>> bundle = to_fhir_bundle(session)
        >>> fhir_dict = bundle.to_fhir()
    """
    provenances = []

    # 遍历所有字段和版本
    for field_name in session.fields():
        versions = session.get_versions(field_name)
        for version in versions:
            prov = to_fhir_provenance(version, session.session_id)
            provenances.append(prov)

    # 使用最新版本的时间戳
    latest_timestamp = datetime.utcnow()
    all_versions = session.get_all_versions()
    if all_versions:
        latest_timestamp = max(v.timestamp for v in all_versions)

    return FHIRBundleResource(
        session_id=session.session_id,
        provenances=provenances,
        timestamp=latest_timestamp
    )


def validate_fhir_resource(resource: dict) -> tuple[bool, list[str]]:
    """验证 FHIR R4 资源格式

    Args:
        resource: FHIR 资源字典

    Returns:
        (是否有效, 错误列表)
    """
    errors = []

    # 检查 resourceType
    if "resourceType" not in resource:
        errors.append("缺少 resourceType 字段")
        return False, errors

    resource_type = resource["resourceType"]

    # Provenance 验证
    if resource_type == "Provenance":
        required_fields = ["id", "target", "agent", "entity"]
        for field in required_fields:
            if field not in resource:
                errors.append(f"Provenance 缺少必需字段: {field}")

        # 验证 target
        if "target" in resource:
            if not isinstance(resource["target"], list) or len(resource["target"]) == 0:
                errors.append("Provenance.target 须为非空数组")

        # 验证 agent
        if "agent" in resource:
            if not isinstance(resource["agent"], list) or len(resource["agent"]) == 0:
                errors.append("Provenance.agent 须为非空数组")

        # 验证 entity
        if "entity" in resource:
            if not isinstance(resource["entity"], list) or len(resource["entity"]) == 0:
                errors.append("Provenance.entity 须为非空数组")

    # Bundle 验证
    elif resource_type == "Bundle":
        if "type" not in resource:
            errors.append("Bundle 缺少 type 字段")
        if "entry" in resource:
            if not isinstance(resource["entry"], list):
                errors.append("Bundle.entry 须为数组")

    return len(errors) == 0, errors


# =============================================================================
# FHIR-Specific Utility Functions
# =============================================================================

def get_provenance_by_session_id(session_id: str, versions: list[OpinionVersion]) -> list[ProvenanceResource]:
    """获取某会话的所有 Provenance 资源

    Args:
        session_id: MDT会话ID
        versions: 该会话的所有版本列表

    Returns:
        ProvenanceResource 列表
    """
    provenances = []
    for version in versions:
        prov = to_fhir_provenance(version, session_id)
        provenances.append(prov)
    return provenances


def create_fhir_provenance_from_reference(
    reference: ReferencedDecision,
    version: OpinionVersion,
    session_id: str
) -> ProvenanceResource:
    """从引用决策创建 FHIR Provenance

    当临床决策引用某版本时，生成对应的 Provenance 记录。

    Args:
        reference: 被引用的决策
        version: 被引用的版本
        session_id: MDT会话ID

    Returns:
        ProvenanceResource 对象
    """
    # 审核者 Agent
    reviewer_agent = ProvenanceAgent(role="reviewer", dept=reference.dept)

    # 创建 Entity（被引用的版本）
    entity = ProvenanceEntity(
        version_id=version.version_id,
        field=version.field,
        opinion_text=version.opinion_text,
        parent_version_id=version.parent_version_id
    )

    return ProvenanceResource(
        version_id=version.version_id,
        session_id=session_id,
        field=version.field,
        timestamp=reference.ref_timestamp,
        agents=[reviewer_agent],
        entities=[entity],
        referenced_by=[reference.decision]
    )
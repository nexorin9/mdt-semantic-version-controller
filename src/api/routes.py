"""FastAPI Routes for MDT Semantic Version Controller

版本提交和冲突检测端点。
"""

import os
from datetime import datetime
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from ..version_chain.engine import (
    branch_version as engine_branch_version,
    create_version as engine_create_version,
    get_latest_version as engine_get_latest_version,
    get_session as engine_get_session,
    get_version_chain as engine_get_version_chain,
    register_reference as engine_register_reference,
)
from ..version_chain.models import OpinionVersion
from ..version_chain.storage import init_db, save_version
from ..version_chain.dag_builder import build_dag, topological_sort
from ..conflict_detector.detector import get_dangling_events, generate_dangling_report
from ..priority_arbiter.rules_engine import compute_priority, load_rules, get_rules as get_priority_rules
from ..audit_reporter.reporter import AuditReporter
from ..audit_reporter.hmac_anchor import compute_hmac, anchor_report, verify_report
from ..priority_arbiter.config_loader import get_default_loader, reload_config as reload_config_loader
from .auth import require_api_key, require_any_auth, no_auth_required
from ..adapters.fhir_adapter import (
    to_fhir_provenance,
    to_fhir_bundle,
    validate_fhir_resource,
    get_provenance_by_session_id,
)


# =============================================================================
# Pydantic Request/Response Models
# =============================================================================

class CreateVersionRequest(BaseModel):
    """提交新版本意见的请求"""
    session_id: str = Field(..., description="会话ID")
    field: str = Field(..., description="字段名，如 radiology、pathology、surgery")
    opinion_text: str = Field(..., description="意见文本内容")
    author_dept: str = Field(..., description="提交科室，如影像科、病理科、外科")
    timestamp: datetime = Field(..., description="版本提交时间")
    parent_version_id: Optional[str] = Field(None, description="父版本ID（若有）")
    priority_weight: Optional[float] = Field(None, description="优先级权重（若不提供则自动计算）")

    class Config:
        json_schema_extra = {
            "example": {
                "session_id": "<EXAMPLE_SESSION_ID>",
                "field": "radiology",
                "opinion_text": "影像显示肝右叶有占位，建议进一步检查",
                "author_dept": "影像科",
                "timestamp": "2024-01-15T10:30:00",
                "parent_version_id": None,
                "priority_weight": None
            }
        }


class BranchVersionRequest(BaseModel):
    """对现有版本创建分支的请求"""
    version_id: str = Field(..., description="现有版本ID")
    new_opinion_text: str = Field(..., description="新意见文本")
    author_dept: str = Field(..., description="新版本提交科室")
    timestamp: datetime = Field(..., description="新版本提交时间")
    priority_weight: Optional[float] = Field(None, description="优先级权重（若不提供则继承原版本）")

    class Config:
        json_schema_extra = {
            "example": {
                "version_id": "radiology_v1.0.1",
                "new_opinion_text": "补充说明：CT显示肿块直径约3cm",
                "author_dept": "影像科",
                "timestamp": "2024-01-15T11:00:00",
                "priority_weight": None
            }
        }


class RegisterReferenceRequest(BaseModel):
    """登记决策引用的请求"""
    version_id: str = Field(..., description="被引用的版本ID")
    dept: str = Field(..., description="决策科室")
    decision: str = Field(..., description="决策内容")
    ref_timestamp: datetime = Field(..., description="引用时间")

    class Config:
        json_schema_extra = {
            "example": {
                "version_id": "radiology_v1.0.1",
                "dept": "外科",
                "decision": "依据影像报告决定手术方案",
                "ref_timestamp": "2024-01-15T11:30:00"
            }
        }


class VersionResponse(BaseModel):
    """版本响应"""
    version_id: str
    field: str
    author_dept: str
    timestamp: datetime
    opinion_text: str
    parent_version_id: Optional[str]
    priority_weight: float
    referenced_by: list[str]


class DAGNodeResponse(BaseModel):
    """DAG节点响应"""
    node_id: str
    version_id: str
    children: list[str]
    parents: list[str]
    is_dangling: bool


class DAGResponse(BaseModel):
    """版本DAG响应"""
    session_id: str
    field: str
    versions: list[VersionResponse]
    dag: dict[str, DAGNodeResponse]
    topological_order: list[str]


class ConflictCheckRequest(BaseModel):
    """触发版本冲突检测的请求"""
    session_id: str = Field(..., description="会话ID")

    class Config:
        json_schema_extra = {
            "example": {
                "session_id": "<EXAMPLE_SESSION_ID>"
            }
        }


class DanglingEventResponse(BaseModel):
    """悬空引用事件响应"""
    old_version_id: str
    new_version_id: str
    field: str
    session_id: str
    time_delta_seconds: float
    is_intraoperative: bool
    referencing_decision: dict
    old_version_timestamp: str
    new_version_timestamp: str
    old_version_author: str
    new_version_author: str


class ConflictReportResponse(BaseModel):
    """冲突报告响应"""
    total_events: int
    intraoperative_events: int
    average_time_delta_seconds: float
    events: list[DanglingEventResponse]
    summary: str


class HealthResponse(BaseModel):
    """健康检查响应"""
    status: str
    timestamp: str


class ReadyResponse(BaseModel):
    """就绪检查响应"""
    status: str
    database: str
    timestamp: str


class MetricsResponse(BaseModel):
    """指标响应"""
    total_versions: int
    total_sessions: int
    dangling_events_count: int
    timestamp: str


class ErrorResponse(BaseModel):
    """错误响应"""
    detail: str
    timestamp: str


class ReportResponse(BaseModel):
    """合规举证报告响应（JSON+HTML）"""
    session_id: str
    report_type: str
    generated_at: str
    version_chain_report: dict
    conflict_report: dict
    html_report_length: int
    audit_log: dict


class ReportJsonResponse(BaseModel):
    """JSON格式报告响应"""
    session_id: str
    report_type: str
    generated_at: str
    version_chain_report: dict
    conflict_report: dict
    audit_log: dict


class ReportHtmlResponse(BaseModel):
    """HTML格式报告响应"""
    session_id: str
    html_content: str
    generated_at: str


class AnchorResponse(BaseModel):
    """锚定响应"""
    session_id: str
    anchor_certificate: dict
    is_valid: bool
    anchored_at: str


class PriorityConfigResponse(BaseModel):
    """优先级配置响应"""
    priority_rules: dict
    dept_mapping: dict
    alert_thresholds: dict
    authoritative_timestamp_preference: dict
    report_format: dict


class ConfigReloadResponse(BaseModel):
    """配置热重载响应"""
    status: str
    message: str
    config_path: str
    reloaded_at: str


# =============================================================================
# FHIR R4 Request/Response Models
# =============================================================================

class FHIRProvenanceCreateRequest(BaseModel):
    """创建 FHIR Provenance 资源的请求"""
    version_id: str = Field(..., description="版本ID")
    session_id: str = Field(..., description="会话ID")
    author_dept: str = Field(..., description="作者科室")
    opinion_text: str = Field(..., description="意见文本")
    timestamp: datetime = Field(..., description="时间戳")
    parent_version_id: Optional[str] = Field(None, description="父版本ID")
    referenced_by: list[str] = Field(default_factory=list, description="引用此版本的决策ID列表")

    class Config:
        json_schema_extra = {
            "example": {
                "version_id": "radiology_v1.0.1",
                "session_id": "<EXAMPLE_SESSION_ID>",
                "author_dept": "影像科",
                "opinion_text": "影像显示肝右叶有占位，建议进一步检查",
                "timestamp": "2024-01-15T10:30:00",
                "parent_version_id": None,
                "referenced_by": []
            }
        }


class FHIRProvenanceResponse(BaseModel):
    """FHIR Provenance 响应"""
    provenance: dict = Field(..., description="FHIR Provenance 资源")
    version_id: str = Field(..., description="版本ID")
    session_id: str = Field(..., description="会话ID")
    is_valid: bool = Field(..., description="FHIR 格式是否有效")


class FHIRBundleResponse(BaseModel):
    """FHIR Bundle 响应"""
    bundle: dict = Field(..., description="FHIR Bundle 资源")
    session_id: str = Field(..., description="会话ID")
    provenance_count: int = Field(..., description="包含的 Provenance 数量")
    is_valid: bool = Field(..., description="FHIR 格式是否有效")
    validation_errors: list[str] = Field(default_factory=list, description="验证错误列表")


class FHIRValidationResponse(BaseModel):
    """FHIR 资源验证响应"""
    is_valid: bool = Field(..., description="是否有效")
    resource_type: str = Field(..., description="资源类型")
    errors: list[str] = Field(default_factory=list, description="错误列表")


# =============================================================================
# FastAPI App Initialization
# =============================================================================

app = FastAPI(
    title="MDT语义版本控制器",
    version="1.0.0",
    description="""
MDT多学科会诊EMR语义版本控制器API。

提供字段级语义版本控制、并发冲突检测与责任锚定功能。

## 功能

- **版本提交**：提交新版本意见，支持父子版本链
- **版本分支**：对现有版本创建分支（不覆盖原版本）
- **版本查询**：查询某字段的完整版本DAG和最新版本
- **冲突检测**：检测悬空引用并生成告警报告
- **引用登记**：登记临床决策对意见版本的引用

## 字段说明

- `session_id`: MDT会诊会话唯一标识
- `field`: 字段名，支持 radiology（影像科）、pathology（病理科）、surgery（外科）等
- `version_id`: 版本ID，格式为 field_v{major}.{minor}.{patch}
    """,
    docs_url="/docs",
    redoc_url="/redoc",
)

# 全局配置路径
CONFIG_PATH = os.environ.get("CONFIG_PATH", "./config.yaml")


@app.on_event("startup")
async def startup_event():
    """应用启动时初始化数据库和配置"""
    # 初始化数据库
    init_db()

    # 加载优先级规则（如果配置文件存在）
    if os.path.exists(CONFIG_PATH):
        try:
            load_rules(CONFIG_PATH)
        except Exception as e:
            print(f"加载配置文件失败: {e}")


# =============================================================================
# Version Endpoints
# =============================================================================

@app.post(
    "/version",
    response_model=VersionResponse,
    tags=["版本管理"],
    summary="提交新版本意见",
    description="提交新版本意见到指定会话的指定字段",
    dependencies=[Depends(require_api_key)],
)
async def create_version(request: CreateVersionRequest):
    """提交新版本意见

    Args:
        request: CreateVersionRequest，包含 session_id, field, opinion_text, author_dept, timestamp, parent_version_id, priority_weight

    Returns:
        VersionResponse: 创建的版本信息

    Raises:
        HTTPException: 如果检测到循环依赖或其他错误
    """
    try:
        # 计算优先级权重（如果未提供）
        if request.priority_weight is None:
            priority_weight = compute_priority(request.author_dept, "default")
        else:
            priority_weight = request.priority_weight

        # 创建版本
        version = engine_create_version(
            session_id=request.session_id,
            field=request.field,
            opinion_text=request.opinion_text,
            author_dept=request.author_dept,
            timestamp=request.timestamp,
            parent_version_id=request.parent_version_id,
            priority_weight=priority_weight,
        )

        # 持久化到数据库
        save_version(version, request.session_id)

        return VersionResponse(
            version_id=version.version_id,
            field=version.field,
            author_dept=version.author_dept,
            timestamp=version.timestamp,
            opinion_text=version.opinion_text,
            parent_version_id=version.parent_version_id,
            priority_weight=version.priority_weight,
            referenced_by=version.referenced_by,
        )

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"创建版本失败: {str(e)}")


@app.post(
    "/version/branch",
    response_model=VersionResponse,
    tags=["版本管理"],
    summary="对现有版本创建分支",
    description="在现有版本上创建分支（不覆盖原版本）",
    dependencies=[Depends(require_api_key)],
)
async def branch_version(request: BranchVersionRequest):
    """对现有版本创建分支

    Args:
        request: BranchVersionRequest，包含 version_id, new_opinion_text, author_dept, timestamp, priority_weight

    Returns:
        VersionResponse: 创建的新版本信息

    Raises:
        HTTPException: 如果原版本不存在或其他错误
    """
    try:
        # 创建分支
        new_version = engine_branch_version(
            version_id=request.version_id,
            new_opinion_text=request.new_opinion_text,
            author_dept=request.author_dept,
            timestamp=request.timestamp,
            priority_weight=request.priority_weight,
        )

        # 找到新版本所属的会话并持久化
        session = engine_get_session(new_version.session_id if hasattr(new_version, 'session_id') else None)
        if session:
            # 从版本中推断session_id（通过查找版本所在会话）
            for sess_id, sess in engine_get_session(new_version.version_id.split('_')[0]).items() if hasattr(engine_get_session, '__call__') else []:
                for field, versions in sess.versions.items():
                    for v in versions:
                        if v.version_id == new_version.version_id:
                            save_version(new_version, sess_id)
                            break

        return VersionResponse(
            version_id=new_version.version_id,
            field=new_version.field,
            author_dept=new_version.author_dept,
            timestamp=new_version.timestamp,
            opinion_text=new_version.opinion_text,
            parent_version_id=new_version.parent_version_id,
            priority_weight=new_version.priority_weight,
            referenced_by=new_version.referenced_by,
        )

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"创建分支版本失败: {str(e)}")


@app.get(
    "/version/{session_id}/{field}",
    response_model=DAGResponse,
    tags=["版本管理"],
    summary="获取某字段的完整版本DAG",
    description="获取指定会话指定字段的完整版本链DAG",
    dependencies=[Depends(require_any_auth)],
)
async def get_version_dag(session_id: str, field: str):
    """获取某字段的完整版本DAG

    Args:
        session_id: 会话ID
        field: 字段名

    Returns:
        DAGResponse: 版本DAG信息，包含所有版本和拓扑排序

    Raises:
        HTTPException: 如果会话不存在或其他错误
    """
    try:
        # 获取版本链
        versions = engine_get_version_chain(session_id, field)

        if not versions:
            raise HTTPException(status_code=404, detail=f"会话 {session_id} 中字段 {field} 不存在版本")

        # 构建DAG
        dag = build_dag(versions)

        # 拓扑排序
        try:
            topo_order = topological_sort(dag)
        except ValueError:
            # 如果有环，使用版本ID列表作为后备顺序
            topo_order = [v.version_id for v in versions]

        return DAGResponse(
            session_id=session_id,
            field=field,
            versions=[
                VersionResponse(
                    version_id=v.version_id,
                    field=v.field,
                    author_dept=v.author_dept,
                    timestamp=v.timestamp,
                    opinion_text=v.opinion_text,
                    parent_version_id=v.parent_version_id,
                    priority_weight=v.priority_weight,
                    referenced_by=v.referenced_by,
                )
                for v in versions
            ],
            dag={
                node_id: DAGNodeResponse(
                    node_id=node.node_id,
                    version_id=node.version_id,
                    children=node.children,
                    parents=node.parents,
                    is_dangling=node.is_dangling,
                )
                for node_id, node in dag.items()
            },
            topological_order=topo_order,
        )

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取版本DAG失败: {str(e)}")


@app.get(
    "/version/{session_id}/{field}/latest",
    response_model=Optional[VersionResponse],
    tags=["版本管理"],
    summary="获取某字段的最新版本",
    description="获取指定会话指定字段的最新版本",
    dependencies=[Depends(require_any_auth)],
)
async def get_latest_version(session_id: str, field: str):
    """获取某字段的最新版本

    Args:
        session_id: 会话ID
        field: 字段名

    Returns:
        Optional[VersionResponse]: 最新版本信息，若不存在则返回 None

    Raises:
        HTTPException: 如果获取失败
    """
    try:
        version = engine_get_latest_version(session_id, field)

        if version is None:
            return None

        return VersionResponse(
            version_id=version.version_id,
            field=version.field,
            author_dept=version.author_dept,
            timestamp=version.timestamp,
            opinion_text=version.opinion_text,
            parent_version_id=version.parent_version_id,
            priority_weight=version.priority_weight,
            referenced_by=version.referenced_by,
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取最新版本失败: {str(e)}")


# =============================================================================
# Conflict Endpoints
# =============================================================================

@app.post(
    "/conflict/check",
    response_model=ConflictReportResponse,
    tags=["冲突检测"],
    summary="触发版本冲突检测",
    description="对指定会话触发版本冲突检测，生成悬空引用报告",
    dependencies=[Depends(require_api_key)],
)
async def check_conflict(request: ConflictCheckRequest):
    """触发版本冲突检测

    Args:
        request: ConflictCheckRequest，包含 session_id

    Returns:
        ConflictReportResponse: 冲突检测报告

    Raises:
        HTTPException: 如果检测失败
    """
    try:
        # 获取悬空事件
        dangling_events = get_dangling_events(request.session_id)

        # 生成报告
        report = generate_dangling_report(dangling_events)

        return ConflictReportResponse(
            total_events=report["total_events"],
            intraoperative_events=report.get("intraoperative_events", 0),
            average_time_delta_seconds=report.get("average_time_delta_seconds", 0.0),
            events=[
                DanglingEventResponse(
                    old_version_id=e["old_version_id"],
                    new_version_id=e["new_version_id"],
                    field=e["field"],
                    session_id=e["session_id"],
                    time_delta_seconds=e["time_delta_seconds"],
                    is_intraoperative=e["is_intraoperative"],
                    referencing_decision=e["referencing_decision"],
                    old_version_timestamp=e["old_version_timestamp"],
                    new_version_timestamp=e["new_version_timestamp"],
                    old_version_author=e["old_version_author"],
                    new_version_author=e["new_version_author"],
                )
                for e in report.get("events", [])
            ],
            summary=report["summary"],
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"冲突检测失败: {str(e)}")


@app.get(
    "/conflict/{session_id}",
    response_model=ConflictReportResponse,
    tags=["冲突检测"],
    summary="获取某会诊的悬空引用清单",
    description="获取指定会话的所有悬空引用事件清单",
    dependencies=[Depends(require_any_auth)],
)
async def get_conflicts(session_id: str):
    """获取某会诊的悬空引用清单

    Args:
        session_id: 会话ID

    Returns:
        ConflictReportResponse: 悬空引用清单

    Raises:
        HTTPException: 如果获取失败
    """
    try:
        # 获取悬空事件
        dangling_events = get_dangling_events(session_id)

        # 生成报告
        report = generate_dangling_report(dangling_events)

        return ConflictReportResponse(
            total_events=report["total_events"],
            intraoperative_events=report.get("intraoperative_events", 0),
            average_time_delta_seconds=report.get("average_time_delta_seconds", 0.0),
            events=[
                DanglingEventResponse(
                    old_version_id=e["old_version_id"],
                    new_version_id=e["new_version_id"],
                    field=e["field"],
                    session_id=e["session_id"],
                    time_delta_seconds=e["time_delta_seconds"],
                    is_intraoperative=e["is_intraoperative"],
                    referencing_decision=e["referencing_decision"],
                    old_version_timestamp=e["old_version_timestamp"],
                    new_version_timestamp=e["new_version_timestamp"],
                    old_version_author=e["old_version_author"],
                    new_version_author=e["new_version_author"],
                )
                for e in report.get("events", [])
            ],
            summary=report["summary"],
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取悬空引用清单失败: {str(e)}")


# =============================================================================
# Reference Endpoints
# =============================================================================

@app.post(
    "/reference",
    tags=["引用管理"],
    summary="登记决策引用",
    description="登记某临床决策引用了某版本",
    dependencies=[Depends(require_api_key)],
)
async def register_reference(request: RegisterReferenceRequest):
    """登记决策引用

    Args:
        request: RegisterReferenceRequest，包含 version_id, dept, decision, ref_timestamp

    Returns:
        dict: 包含状态和引用信息

    Raises:
        HTTPException: 如果版本不存在或其他错误
    """
    try:
        reference = engine_register_reference(
            version_id=request.version_id,
            dept=request.dept,
            decision=request.decision,
            ref_timestamp=request.ref_timestamp,
        )

        return {
            "status": "success",
            "message": f"已登记 {request.dept} 对版本 {request.version_id} 的引用",
            "reference": {
                "dept": reference.dept,
                "decision": reference.decision,
                "ref_version_id": reference.ref_version_id,
                "ref_timestamp": reference.ref_timestamp.isoformat(),
            }
        }

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"登记引用失败: {str(e)}")


# =============================================================================
# Health & Metrics Endpoints
# =============================================================================

@app.get(
    "/health",
    response_model=HealthResponse,
    tags=["系统"],
    summary="健康检查",
    description="返回服务健康状态",
)
async def health_check():
    """健康检查

    Returns:
        HealthResponse: 健康状态
    """
    return HealthResponse(
        status="ok",
        timestamp=datetime.now().isoformat(),
    )


@app.get(
    "/ready",
    response_model=ReadyResponse,
    tags=["系统"],
    summary="就绪检查",
    description="检查服务是否就绪（数据库连接等）",
)
async def readiness_check():
    """就绪检查

    Returns:
        ReadyResponse: 就绪状态
    """
    try:
        # 检查数据库连接
        from ..version_chain.storage import _get_conn
        with _get_conn() as conn:
            cur = conn.cursor()
            cur.execute("SELECT 1")
            db_status = "connected"
    except Exception as e:
        db_status = f"error: {str(e)}"

    return ReadyResponse(
        status="ready" if db_status == "connected" else "not_ready",
        database=db_status,
        timestamp=datetime.now().isoformat(),
    )


@app.get(
    "/metrics",
    response_model=MetricsResponse,
    tags=["系统"],
    summary="基本指标",
    description="返回服务基本指标",
)
async def get_metrics():
    """获取基本指标

    Returns:
        MetricsResponse: 服务指标
    """
    try:
        from ..version_chain.engine import get_all_sessions
        from ..conflict_detector.detector import get_dangling_events

        sessions = get_all_sessions()
        total_versions = sum(
            len(versions)
            for session in sessions.values()
            for versions in session.versions.values()
        )
        total_sessions = len(sessions)

        # 统计悬空事件数
        dangling_count = 0
        for session_id in sessions.keys():
            dangling_count += len(get_dangling_events(session_id))

        return MetricsResponse(
            total_versions=total_versions,
            total_sessions=total_sessions,
            dangling_events_count=dangling_count,
            timestamp=datetime.now().isoformat(),
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取指标失败: {str(e)}")


# =============================================================================
# Report Endpoints
# =============================================================================

@app.get(
    "/report/{session_id}",
    response_model=ReportResponse,
    tags=["报告管理"],
    summary="生成某会话的合规举证报告（JSON+HTML）",
    description="生成完整的合规举证包，包含版本链报告、冲突报告和HTML报告",
    dependencies=[Depends(require_any_auth)],
)
async def get_full_report(session_id: str):
    """生成某会话的合规举证报告（JSON+HTML）

    Args:
        session_id: 会话ID

    Returns:
        ReportResponse:完整合规举证报告
    """
    try:
        reporter = AuditReporter(session_id)
        package = reporter.generate_compliance_package()

        return ReportResponse(
            session_id=package["session_id"],
            report_type=package["report_type"],
            generated_at=package["generated_at"],
            version_chain_report=package["version_chain_report"],
            conflict_report=package["conflict_report"],
            html_report_length=package["html_report_length"],
            audit_log=package["audit_log"],
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"生成报告失败: {str(e)}")


@app.get(
    "/report/{session_id}/json",
    response_model=ReportJsonResponse,
    tags=["报告管理"],
    summary="生成某会话的JSON格式报告",
    description="仅返回JSON格式的版本链报告和冲突报告",
    dependencies=[Depends(require_any_auth)],
)
async def get_json_report(session_id: str):
    """生成某会话的JSON格式报告

    Args:
        session_id: 会话ID

    Returns:
        ReportJsonResponse: JSON格式报告
    """
    try:
        reporter = AuditReporter(session_id)
        version_report = reporter.generate_version_chain_report()
        conflict_report = reporter.generate_conflict_report()

        return ReportJsonResponse(
            session_id=session_id,
            report_type="compliance_json",
            generated_at=datetime.now().isoformat(),
            version_chain_report=version_report,
            conflict_report=conflict_report,
            audit_log={
                "reporter": "AuditReporter",
                "reporter_version": "1.0.0",
                "session_id": session_id,
                "generated_at": datetime.now().isoformat(),
                "compliance_standard": "卫健委电子病历基本规范（2010版）",
            },
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"生成JSON报告失败: {str(e)}")


@app.get(
    "/report/{session_id}/html",
    response_model=ReportHtmlResponse,
    tags=["报告管理"],
    summary="生成某会话的HTML格式报告",
    description="返回HTML格式的可打印审计报告",
    dependencies=[Depends(require_any_auth)],
)
async def get_html_report(session_id: str):
    """生成某会话的HTML格式报告

    Args:
        session_id: 会话ID

    Returns:
        ReportHtmlResponse: HTML格式报告
    """
    try:
        reporter = AuditReporter(session_id)
        html_content = reporter.generate_html_report()

        return ReportHtmlResponse(
            session_id=session_id,
            html_content=html_content,
            generated_at=datetime.now().isoformat(),
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"生成HTML报告失败: {str(e)}")


@app.post(
    "/report/{session_id}/anchor",
    response_model=AnchorResponse,
    tags=["报告管理"],
    summary="对报告进行HMAC锚定",
    description="对指定会话的报告进行HMAC-SHA256锚定，防止篡改",
    dependencies=[Depends(require_api_key)],
)
async def anchor_report_endpoint(session_id: str):
    """对报告进行HMAC锚定

    Args:
        session_id: 会话ID

    Returns:
        AnchorResponse: 锚定结果
    """
    try:
        import tempfile
        import os as os_module

        reporter = AuditReporter(session_id)

        # 生成HTML报告到临时文件
        html_content = reporter.generate_html_report()
        secret_key = os.environ.get("HMAC_SECRET_KEY", "default-secret-key")

        #写入临时文件以便锚定
        with tempfile.NamedTemporaryFile(mode="w", suffix=".html", delete=False, encoding="utf-8") as f:
            f.write(html_content)
            temp_path = f.name

        try:
            anchor_path = anchor_report(temp_path, secret_key)
            verify_result = verify_report(temp_path, secret_key)

            # 生成锚定证书
            certificate = {
                "certificate_id": f"ANCHOR-{session_id}-{int(datetime.now().timestamp())}",
                "session_id": session_id,
                "report_path": temp_path,
                "anchor_path": anchor_path,
                "generated_at": datetime.now().isoformat(),
                "hmac": verify_result.get("hmac"),
                "algorithm": "HMAC-SHA256",
            }

            return AnchorResponse(
                session_id=session_id,
                anchor_certificate=certificate,
                is_valid=verify_result.get("is_valid", True),
                anchored_at=datetime.now().isoformat(),
            )

        finally:
            # 清理临时文件
            if os_module.path.exists(temp_path):
                os_module.remove(temp_path)
            anchor_temp = temp_path + ".anchor"
            if os_module.path.exists(anchor_temp):
                os_module.remove(anchor_temp)

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"锚定报告失败: {str(e)}")


# =============================================================================
# Config Endpoints
# =============================================================================

@app.get(
    "/config/priority",
    response_model=PriorityConfigResponse,
    tags=["配置管理"],
    summary="获取当前优先级规则配置",
    description="返回当前加载的优先级规则、科室映射、告警阈值等配置",
    dependencies=[Depends(require_any_auth)],
)
async def get_priority_config():
    """获取当前优先级规则配置

    Returns:
        PriorityConfigResponse: 当前配置
    """
    try:
        loader = get_default_loader()
        config = loader.get_config()

        if config is None:
            #尝试加载默认配置
            if os.path.exists(CONFIG_PATH):
                config = loader.load_yaml_config(CONFIG_PATH)
            else:
                raise HTTPException(status_code=404, detail="配置未加载且配置文件不存在")

        return PriorityConfigResponse(
            priority_rules={
                dept: {
                    "base_weight": rule.base_weight,
                    "override_conditions": [
                        {"condition_type": oc.condition_type, "weight_delta": oc.weight_delta, "description": oc.description}
                        for oc in rule.override_conditions
                    ],
                    "exceptions": rule.exceptions,
                }
                for dept, rule in config.priority_rules.items()
            },
            dept_mapping={
                dept: {"dept_id": m.dept_id, "dept_code": m.dept_code}
                for dept, m in config.dept_mapping.items()
            },
            alert_thresholds={
                "dangling_reference_window_seconds": config.alert_thresholds.dangling_reference_window_seconds,
                "intraoperative_window_seconds": config.alert_thresholds.intraoperative_window_seconds,
                "alert_rate_limit_per_minute": config.alert_thresholds.alert_rate_limit_per_minute,
                "clock_skew_tolerance_seconds": config.alert_thresholds.clock_skew_tolerance_seconds,
            },
            authoritative_timestamp_preference={
                "preferred_order": config.authoritative_timestamp_preference.preferred_order,
            },
            report_format={
                "compliance_standard": config.report_format.compliance_standard,
                "include_hmac": config.report_format.include_hmac,
                "include_audit_log": config.report_format.include_audit_log,
                "html_template": config.report_format.html_template,
            },
        )

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取配置失败: {str(e)}")


@app.post(
    "/config/reload",
    response_model=ConfigReloadResponse,
    tags=["配置管理"],
    summary="热重载配置文件",
    description="重新加载config.yaml配置文件，更新内存中的配置",
    dependencies=[Depends(require_api_key)],
)
async def reload_config_endpoint():
    """热重载配置文件

    Returns:
        ConfigReloadResponse: 重载结果
    """
    try:
        if not os.path.exists(CONFIG_PATH):
            raise HTTPException(status_code=404, detail=f"配置文件不存在: {CONFIG_PATH}")

        loader = get_default_loader()
        config = loader.load_yaml_config(CONFIG_PATH)

        return ConfigReloadResponse(
            status="success",
            message="配置热重载成功",
            config_path=CONFIG_PATH,
            reloaded_at=datetime.now().isoformat(),
        )

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"热重载配置失败: {str(e)}")


# =============================================================================
# FHIR R4 Endpoints
# =============================================================================

@app.post(
    "/fhir/provenance",
    response_model=FHIRProvenanceResponse,
    tags=["FHIR R4"],
    summary="创建 FHIR Provenance 资源（版本锚定）",
    description="将 MDT 意见版本转换为 FHIR R4 Provenance 资源，用于对接已有 FHIR 环境",
    dependencies=[Depends(require_api_key)],
)
async def create_fhir_provenance(request: FHIRProvenanceCreateRequest):
    """创建 FHIR Provenance 资源

    Args:
        request: FHIR Provenance 创建请求

    Returns:
        FHIRProvenanceResponse: 包含 FHIR Provenance 资源的响应
    """
    try:
        # 创建 OpinionVersion 对象
        version = OpinionVersion(
            version_id=request.version_id,
            field=request.version_id.split("_v")[0] if "_v" in request.version_id else "unknown",
            author_dept=request.author_dept,
            timestamp=request.timestamp,
            opinion_text=request.opinion_text,
            parent_version_id=request.parent_version_id,
            priority_weight=0.0,  # 默认权重
            referenced_by=request.referenced_by,
        )

        # 转换为 FHIR Provenance
        provenance_resource = to_fhir_provenance(version, request.session_id)
        fhir_dict = provenance_resource.to_fhir()

        # 验证 FHIR 格式
        is_valid, errors = validate_fhir_resource(fhir_dict)

        return FHIRProvenanceResponse(
            provenance=fhir_dict,
            version_id=request.version_id,
            session_id=request.session_id,
            is_valid=is_valid,
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"创建 FHIR Provenance 失败: {str(e)}")


@app.get(
    "/fhir/provenance/{session_id}",
    response_model=FHIRBundleResponse,
    tags=["FHIR R4"],
    summary="获取某会话的 FHIR Provenance 链",
    description="获取某 MDT 会话的所有版本对应的 FHIR Provenance 资源，并以 FHIR Bundle 形式返回",
    dependencies=[Depends(require_any_auth)],
)
async def get_fhir_provenance_chain(session_id: str):
    """获取某会话的 FHIR Provenance 链

    Args:
        session_id: MDT 会话ID

    Returns:
        FHIRBundleResponse: 包含 FHIR Bundle 的响应
    """
    try:
        # 从引擎获取会话
        session = engine_get_session(session_id)

        if session is None:
            raise HTTPException(status_code=404, detail=f"会话不存在: {session_id}")

        # 转换为 FHIR Bundle
        bundle_resource = to_fhir_bundle(session)
        fhir_bundle = bundle_resource.to_fhir()

        # 验证 FHIR Bundle 格式
        is_valid, errors = validate_fhir_resource(fhir_bundle)

        return FHIRBundleResponse(
            bundle=fhir_bundle,
            session_id=session_id,
            provenance_count=len(bundle_resource.provenances),
            is_valid=is_valid,
            validation_errors=errors,
        )

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"获取 FHIR Provenance 链失败: {str(e)}")


@app.post(
    "/fhir/validate",
    response_model=FHIRValidationResponse,
    tags=["FHIR R4"],
    summary="验证 FHIR 资源格式",
    description="验证给定的 FHIR 资源是否符合 R4 规范",
)
async def validate_fhir_endpoint(resource: dict):
    """验证 FHIR 资源格式

    Args:
        resource: FHIR 资源字典

    Returns:
        FHIRValidationResponse: 验证结果
    """
    is_valid, errors = validate_fhir_resource(resource)

    return FHIRValidationResponse(
        is_valid=is_valid,
        resource_type=resource.get("resourceType", "Unknown"),
        errors=errors,
    )
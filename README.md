# MDT语义版本控制器

为EMR中的MDT（多学科会诊）会诊意见提供字段级语义版本控制、并发冲突检测与责任锚定，解决会诊意见动态演进场景下的记录漂移与举证困难。

## 目标岗位

- 信息科（集成配置）
- 医务部/质控办（冲突告警复核、合规举证）
- 主诊医生/外科（版本引用确认）
- 病案室（归档前核验）

## 核心功能

- **版本链引擎**：字段级DAG版本图，支持版本创建、分支、引用登记
- **冲突检测器**：版本悬空检测 +引用追踪
- **优先级仲裁层**：配置化规则引擎（影像科 vs 病理科 vs外科）
- **审计报告生成器**：JSON + HTML + HMAC锚定
- **多接入层**：REST API + Typer CLI + FHIR适配层

## 最小数据契约

输入：MDT会诊操作日志JSONL

```
session_id/field/timestamp/version_id/parent_version_id/referenced_by/priority_weight
```

输出：冲突告警JSON + 合规举证报告JSON/HTML

## 技术栈

- Python 3.11
- FastAPI + uvicorn
- SQLAlchemy + SQLite
- Pydantic
- Typer CLI
- HMAC-SHA256

## 快速开始

### 安装

```bash
pip install -r requirements.txt
```

### 配置

```bash
cp .env.example .env
# 编辑 .env填入您的配置
```

### 摄入数据

```bash
mdtvc ingest --input data/sample_mdt_scenarios.jsonl
```

### 查询版本链

```bash
mdtvc version --session <session_id> --field radiology
```

### 检测冲突

```bash
mdtvc conflict-check --session <session_id>
```

### 生成报告

```bash
mdtvc report --session <session_id> --format html --output report.html
```

### API服务

```bash
mdtvc serve
#访问 http://localhost:8000/docs 查看API文档
```

## 部署

### Docker

```bash
docker-compose up -d
```

## 项目结构

```
mdt-semantic-version-controller/
├── src/
│   ├── version_chain/       # 版本链引擎
│   ├── conflict_detector/  # 冲突检测器
│   ├── priority_arbiter/   # 优先级仲裁
│   ├── audit_reporter/     # 审计报告生成
│   ├── api/                 # FastAPI路由
│   └── adapters/           # FHIR适配层
├── config.yaml              # 优先级规则配置
├── data/                   # 样例数据
├── scripts/                # 工具脚本
└── tests/                  # 测试套件
```

## API鉴权（扩展说明）

本系统提供 **API Key** 和 **JWT Bearer Token** 两种鉴权方式，已在 `src/api/auth.py` 中实现为桩（stub），可根据实际部署环境扩展。

### 鉴权配置

| 环境变量 | 说明 | 默认值 |
|----------|------|--------|
| `API_KEY` | API Key 密钥 | `mdtvc-api-key-stub` |
| `JWT_SECRET` | JWT 签名密钥 | `jwt-secret-stub` |

### 公开端点（无需鉴权）

- `GET /health` - 健康检查
- `GET /ready` - 就绪检查
- `GET /metrics` - 指标查询
- `GET /docs` - Swagger UI
- `GET /redoc` - ReDoc

### 受保护端点

以下端点需要提供有效的鉴权凭证：

| 端点 | 方法 | 鉴权方式 |
|------|------|----------|
| `/version` | POST | API Key |
| `/version/branch` | POST | API Key |
| `/conflict/check` | POST | API Key |
| `/reference` | POST | API Key |
| `/report/{session_id}/anchor` | POST | API Key |
| `/config/reload` | POST | API Key |
| `/version/{session_id}/{field}` | GET | API Key 或 JWT |
| `/version/{session_id}/{field}/latest` | GET | API Key 或 JWT |
| `/conflict/{session_id}` | GET | API Key 或 JWT |
| `/report/{session_id}` | GET | API Key 或 JWT |
| `/report/{session_id}/json` | GET | API Key 或 JWT |
| `/report/{session_id}/html` | GET | API Key 或 JWT |
| `/config/priority` | GET | API Key 或 JWT |

### 请求示例

**API Key 方式：**

```bash
curl -X POST http://localhost:8000/version \
  -H "X-API-Key: mdtvc-api-key-stub" \
  -H "Content-Type: application/json" \
  -d '{"session_id":"TEST_001","field":"radiology","opinion_text":"test","author_dept":"影像科","timestamp":"2026-01-01T10:00:00"}'
```

**JWT Bearer Token 方式：**

```bash
curl http://localhost:8000/version/TEST_001/radiology \
  -H "Authorization: Bearer <your-jwt-token>"
```

### 扩展为正式鉴权

#### 替换为医院 LDAP/CAS

修改 `src/api/auth.py` 中的 `APIKeyAuth.validate()` 方法，接入医院 LDAP 目录服务验证用户身份：

```python
import ldap

def validate(self, key: str) -> bool:
    conn = ldap.initialize("ldap://hospital-ldap.internal")
    user_dn = f"cn={key},ou=staff,dc=hospital,dc=org"
    try:
        conn.simple_bind_s(user_dn, key)
        return True
    except ldap.INVALID_CREDENTIALS:
        return False
```

#### 替换为 OAuth2/OIDC

修改 `src/api/auth.py` 中的 `JWTAuth.verify_token()` 方法，接入医院 OAuth2 授权服务器：

```python
import jwt
from jwt import PyJWKClient

def verify_token(self, token: str) -> bool:
    jwks_url = "https://sso.hospital.org/.well-known/jwks.json"
    try:
        key = PyJWKClient(jwks_url).get_signing_key_from_jwt(token)
        payload = jwt.decode(token, key.key, algorithms=["RS256"], audience="mdtvc-api")
        return True
    except jwt.PyJWTError:
        return False
```

#### 接入医院 HMIS 单点登录

在 `src/api/routes.py` 的 `startup_event()` 中初始化会话映射，前端登录后通过 cookie 或 header 传递 session token，由 `optional_auth()` 验证。

## 合规性

报告输出符合《卫健委电子病历基本规范（2010版）》可追溯要求。

---

## 部署与使用

### 环境要求

- Python 3.11+
- pip
- SQLite（默认，无需额外数据库服务）

### 安装步骤

**方式一：pip 安装**

```bash
# 克隆仓库（或解压项目）
git clone <repo-url>
cd mdt-semantic-version-controller

# 安装依赖
pip install -r requirements.txt
```

**方式二：Docker 部署**

```bash
# 启动服务（后台运行）
docker-compose up -d

# 查看服务状态
docker-compose ps

# 查看日志
docker-compose logs -f mdtvc
```

### 配置说明

**config.yaml 优先级规则字段：**

| 字段 | 说明 | 示例值 |
|------|------|--------|
| `dept` | 科室名称 | `影像科`、`病理科`、`外科` |
| `base_weight` | 基础权重值（0-100） | `70`、`80`、`60` |
| `override_conditions` | 场景化权重增量 | `frozen_pathology: +15` |
| `exceptions` | 例外降低条件 | `imaging_review: -10` |

**.env.example 环境变量：**

| 变量 | 说明 | 默认值 |
|------|------|--------|
| `DATABASE_URL` | SQLite 数据库路径 | `sqlite:///./data/mdtvc.db` |
| `HMAC_SECRET_KEY` | 报告签名密钥 | `<your-secret-key>` |
| `ALERT_WEBHOOK_URL` | 告警 Webhook 地址 | `<your-webhook-url>` |
| `LOG_LEVEL` | 日志级别 | `INFO` |
| `AUTHORITATIVE_TIMESTAMP` | 时间戳权威来源 | `device` |
| `CONFIG_PATH` | 配置文件路径 | `./config.yaml` |

### 摄入数据

**CLI 摄入（推荐）：**

```bash
# 摄入 MDT 会诊日志（JSONL 格式）
mdtvc ingest --input data/sample_mdt_scenarios.jsonl --verbose

# 摄入后验证
mdtvc version --session <EXAMPLE_SESSION_A> --field frozen_pathology
```

**API 摄入：**

```bash
# 提交版本意见
curl -X POST http://localhost:8000/version \
  -H "Content-Type: application/json" \
  -d '{
    "session_id": "TEST_SESSION",
    "field": "radiology",
    "opinion_text": "CT 显示左肺下叶结节，建议手术",
    "author_dept": "影像科",
    "timestamp": "2026-06-06T10:00:00",
    "priority_weight": 70
  }'

# 创建分支版本
curl -X POST http://localhost:8000/version/branch \
  -H "Content-Type: application/json" \
  -d '{
    "version_id": "radiology_v1.0.0",
    "new_opinion_text": "补充：结节大小 1.2cm，边缘有毛刺",
    "author_dept": "外科",
    "timestamp": "2026-06-06T11:00:00"
  }'

# 登记决策引用
curl -X POST http://localhost:8000/reference \
  -H "Content-Type: application/json" \
  -d '{
    "version_id": "radiology_v1.0.0",
    "dept": "外科",
    "decision": "术中冰冻送检",
    "ref_timestamp": "2026-06-06T12:00:00"
  }'
```

### API 使用

**查询版本链：**

```bash
# 获取某字段完整版本 DAG
curl http://localhost:8000/version/{session_id}/{field}

# 获取某字段最新版本
curl http://localhost:8000/version/{session_id}/{field}/latest
```

**冲突检测：**

```bash
# 触发版本冲突检测
curl -X POST http://localhost:8000/conflict/check \
  -H "Content-Type: application/json" \
  -d '{"session_id": "TEST_SESSION"}'

# 获取悬空引用清单
curl http://localhost:8000/conflict/{session_id}
```

**报告生成：**

```bash
# 生成完整合规举证报告（JSON+HTML）
curl http://localhost:8000/report/{session_id}

# 仅返回 JSON 格式
curl http://localhost:8000/report/{session_id}/json

# 仅返回 HTML 格式
curl http://localhost:8000/report/{session_id}/html

# 对报告进行 HMAC 锚定
curl -X POST http://localhost:8000/report/{session_id}/anchor
```

### CLI 使用

```bash
# 查看所有命令
mdtvc --help

# 查看具体命令帮助
mdtvc ingest --help
mdtvc conflict-check --help
mdtvc report --help
mdtvc version --help

# 显示当前配置
mdtvc config show --config ./config.yaml

# 验证配置文件
mdtvc config validate --config ./config.yaml
```

### 验收步骤

使用样例数据验证完整流程：

```bash
# 1. 摄入样例数据
mdtvc ingest --input data/sample_mdt_scenarios.jsonl --verbose

# 2. 验证版本链（场景A：术中冰冻）
mdtvc version --session <EXAMPLE_SESSION_A> --field frozen_pathology
# 预期：显示 2 个版本（v1.0.0 被引用后产生 v1.0.1）

# 3. 检测悬空引用
mdtvc conflict-check --session <EXAMPLE_SESSION_A>
# 预期：检测到 1 个悬空引用事件

# 4. 生成 JSON 报告
mdtvc report --session <EXAMPLE_SESSION_A> --format json --output /tmp/report.json
# 预期：生成版本链报告 + 冲突事件报告

# 5. 生成 HTML 报告
mdtvc report --session <EXAMPLE_SESSION_A> --format html --output /tmp/report.html
# 预期：生成可打印 HTML 报告

# 6. 验证 API 端点
curl http://localhost:8000/health
# 预期：{"status":"ok","timestamp":"..."}

curl http://localhost:8000/metrics
# 预期：返回版本总数、会话数、悬空事件数
```

### API 文档

启动服务后访问：

- Swagger UI：http://localhost:8000/docs
- ReDoc：http://localhost:8000/redoc
- OpenAPI JSON：http://localhost:8000/openapi.json

---

## 支持作者

如果您觉得这个项目对您有帮助，欢迎打赏支持！
Wechat:gdgdmp
![Buy Me a Coffee](buymeacoffee.png)

**Buy me a coffee (crypto)**

| 币种 | 地址 |
|------|------|
| BTC | `bc1qc0f5tv577z7yt59tw8sqaq3tey98xehy32frzd` |
| ETH / USDT | `0x3b7b6c47491e4778157f0756102f134d05070704` |
| SOL | `6Xuk373zc6x6XWcAAcqvbWW92zabJdCmN3CSwpsVM6sd` |
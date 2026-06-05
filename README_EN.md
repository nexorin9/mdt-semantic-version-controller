# MDT Semantic Version Controller

Provides field-level semantic version control, concurrent conflict detection, and responsibility anchoring for MDT (Multidisciplinary Team) consultation opinions in EMR, solving the problem of record drift and evidence difficulty in dynamic consultation opinion evolution scenarios.

## Target Roles

- Information Technology Department (integration configuration)
- Medical Affairs / Quality Control Office (conflict alert review, compliance evidence)
- Attending Physician / Surgeon (version reference confirmation)
- Medical Records Room (pre-archive verification)

## Core Features

- **Version Chain Engine**: Field-level DAG version graph, supporting version creation, branching, and reference registration
- **Conflict Detector**: Version dangling detection + reference tracking
- **Priority Arbiter Layer**: Configurable rule engine (Radiology vs Pathology vs Surgery)
- **Audit Report Generator**: JSON + HTML + HMAC anchoring
- **Multi Access Layer**: REST API + Typer CLI + FHIR adapter

## Minimal Data Contract

Input: MDT consultation operation log JSONL

```
session_id/field/timestamp/version_id/parent_version_id/referenced_by/priority_weight
```

Output: Conflict alert JSON + compliance evidence report JSON/HTML

## Tech Stack

- Python 3.11
- FastAPI + uvicorn
- SQLAlchemy + SQLite
- Pydantic
- Typer CLI
- HMAC-SHA256

## Quick Start

### Installation

```bash
pip install -r requirements.txt
```

### Configuration

```bash
cp .env.example .env
# Edit .env to fill in your configuration
```

### Ingest Data

```bash
mdtvc ingest --input data/sample_mdt_scenarios.jsonl
```

### Query Version Chain

```bash
mdtvc version --session <session_id> --field radiology
```

### Detect Conflicts

```bash
mdtvc conflict-check --session <session_id>
```

### Generate Report

```bash
mdtvc report --session <session_id> --format html --output report.html
```

### API Service

```bash
mdtvc serve
# Visit http://localhost:8000/docs for API documentation
```

## Deployment

### Docker

```bash
docker-compose up -d
```

## Project Structure

```
mdt-semantic-version-controller/
├── src/
│   ├── version_chain/       # Version chain engine
│   ├── conflict_detector/  # Conflict detector
│   ├── priority_arbiter/   # Priority arbiter
│   ├── audit_reporter/     # Audit report generator
│   ├── api/                 # FastAPI routes
│   └── adapters/           # FHIR adapter layer
├── config.yaml              # Priority rules configuration
├── data/                   # Sample data
├── scripts/                # Utility scripts
└── tests/                  # Test suite
```

## API Authentication (Extended Description)

This system provides two authentication methods: **API Key** and **JWT Bearer Token**, implemented as stubs in `src/api/auth.py`. They can be extended based on actual deployment environments.

### Authentication Configuration

| Environment Variable | Description | Default Value |
|----------|------|--------|
| `API_KEY` | API Key secret | `mdtvc-api-key-stub` |
| `JWT_SECRET` | JWT signing secret | `jwt-secret-stub` |

### Public Endpoints (No Authentication Required)

- `GET /health` - Health check
- `GET /ready` - Readiness check
- `GET /metrics` - Metrics query
- `GET /docs` - Swagger UI
- `GET /redoc` - ReDoc

### Protected Endpoints

The following endpoints require valid authentication credentials:

| Endpoint | Method | Auth Type |
|------|------|----------|
| `/version` | POST | API Key |
| `/version/branch` | POST | API Key |
| `/conflict/check` | POST | API Key |
| `/reference` | POST | API Key |
| `/report/{session_id}/anchor` | POST | API Key |
| `/config/reload` | POST | API Key |
| `/version/{session_id}/{field}` | GET | API Key or JWT |
| `/version/{session_id}/{field}/latest` | GET | API Key or JWT |
| `/conflict/{session_id}` | GET | API Key or JWT |
| `/report/{session_id}` | GET | API Key or JWT |
| `/report/{session_id}/json` | GET | API Key or JWT |
| `/report/{session_id}/html` | GET | API Key or JWT |
| `/config/priority` | GET | API Key or JWT |

### Request Examples

**API Key Method:**

```bash
curl -X POST http://localhost:8000/version \
  -H "X-API-Key: mdtvc-api-key-stub" \
  -H "Content-Type: application/json" \
  -d '{"session_id":"TEST_001","field":"radiology","opinion_text":"test","author_dept":"Radiology","timestamp":"2026-01-01T10:00:00"}'
```

**JWT Bearer Token Method:**

```bash
curl http://localhost:8000/version/TEST_001/radiology \
  -H "Authorization: Bearer <your-jwt-token>"
```

### Extending to Full Authentication

#### Replacing with Hospital LDAP/CAS

Modify the `APIKeyAuth.validate()` method in `src/api/auth.py` to integrate with hospital LDAP directory service for user identity verification:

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

#### Replacing with OAuth2/OIDC

Modify the `JWTAuth.verify_token()` method in `src/api/auth.py` to integrate with hospital OAuth2 authorization server:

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

#### Integrating with Hospital HMIS Single Sign-On

Initialize session mapping in `startup_event()` in `src/api/routes.py`. After frontend login, pass session token via cookie or header, validated by `optional_auth()`.

## Compliance

Report output conforms to the traceability requirements of the "National Health Commission Electronic Medical Record Basic Standards (2010 Edition)".

---

## Deployment and Usage

### Environment Requirements

- Python 3.11+
- pip
- SQLite (default, no additional database service required)

### Installation Steps

**Method One: pip Installation**

```bash
# Clone the repository (or extract the project)
git clone <repo-url>
cd mdt-semantic-version-controller

# Install dependencies
pip install -r requirements.txt
```

**Method Two: Docker Deployment**

```bash
# Start service (background)
docker-compose up -d

# Check service status
docker-compose ps

# View logs
docker-compose logs -f mdtvc
```

### Configuration Description

**config.yaml Priority Rules Fields:**

| Field | Description | Example Value |
|------|------|--------|
| `dept` | Department name | `Radiology`, `Pathology`, `Surgery` |
| `base_weight` | Base weight value (0-100) | `70`, `80`, `60` |
| `override_conditions` | Scenario-based weight increment | `frozen_pathology: +15` |
| `exceptions` | Exception reduction conditions | `imaging_review: -10` |

**.env.example Environment Variables:**

| Variable | Description | Default Value |
|------|------|--------|
| `DATABASE_URL` | SQLite database path | `sqlite:///./data/mdtvc.db` |
| `HMAC_SECRET_KEY` | Report signing secret | `<your-secret-key>` |
| `ALERT_WEBHOOK_URL` | Alert webhook URL | `<your-webhook-url>` |
| `LOG_LEVEL` | Log level | `INFO` |
| `AUTHORITATIVE_TIMESTAMP` | Authoritative timestamp source | `device` |
| `CONFIG_PATH` | Configuration file path | `./config.yaml` |

### Ingest Data

**CLI Ingestion (Recommended):**

```bash
# Ingest MDT consultation logs (JSONL format)
mdtvc ingest --input data/sample_mdt_scenarios.jsonl --verbose

# Verify after ingestion
mdtvc version --session <EXAMPLE_SESSION_A> --field frozen_pathology
```

**API Ingestion:**

```bash
# Submit version opinion
curl -X POST http://localhost:8000/version \
  -H "Content-Type: application/json" \
  -d '{
    "session_id": "TEST_SESSION",
    "field": "radiology",
    "opinion_text": "CT shows left lower lobe pulmonary nodule, surgery recommended",
    "author_dept": "Radiology",
    "timestamp": "2026-06-06T10:00:00",
    "priority_weight": 70
  }'

# Create branch version
curl -X POST http://localhost:8000/version/branch \
  -H "Content-Type: application/json" \
  -d '{
    "version_id": "radiology_v1.0.0",
    "new_opinion_text": "Additional: nodule size 1.2cm, margins spiculated",
    "author_dept": "Surgery",
    "timestamp": "2026-06-06T11:00:00"
  }'

# Register decision reference
curl -X POST http://localhost:8000/reference \
  -H "Content-Type: application/json" \
  -d '{
    "version_id": "radiology_v1.0.0",
    "dept": "Surgery",
    "decision": "Intraoperative frozen section",
    "ref_timestamp": "2026-06-06T12:00:00"
  }'
```

### API Usage

**Query Version Chain:**

```bash
# Get complete version DAG for a field
curl http://localhost:8000/version/{session_id}/{field}

# Get latest version for a field
curl http://localhost:8000/version/{session_id}/{field}/latest
```

**Conflict Detection:**

```bash
# Trigger version conflict detection
curl -X POST http://localhost:8000/conflict/check \
  -H "Content-Type: application/json" \
  -d '{"session_id": "TEST_SESSION"}'

# Get dangling reference list
curl http://localhost:8000/conflict/{session_id}
```

**Report Generation:**

```bash
# Generate complete compliance evidence report (JSON+HTML)
curl http://localhost:8000/report/{session_id}

# Return JSON format only
curl http://localhost:8000/report/{session_id}/json

# Return HTML format only
curl http://localhost:8000/report/{session_id}/html

# Anchor report with HMAC
curl -X POST http://localhost:8000/report/{session_id}/anchor
```

### CLI Usage

```bash
# View all commands
mdtvc --help

# View specific command help
mdtvc ingest --help
mdtvc conflict-check --help
mdtvc report --help
mdtvc version --help

# Display current configuration
mdtvc config show --config ./config.yaml

# Validate configuration file
mdtvc config validate --config ./config.yaml
```

### Verification Steps

Verify the complete flow using sample data:

```bash
# 1. Ingest sample data
mdtvc ingest --input data/sample_mdt_scenarios.jsonl --verbose

# 2. Verify version chain (Scenario A: Intraoperative frozen)
mdtvc version --session <EXAMPLE_SESSION_A> --field frozen_pathology
# Expected: Display 2 versions (v1.0.0 generates v1.0.1 after being referenced)

# 3. Detect dangling references
mdtvc conflict-check --session <EXAMPLE_SESSION_A>
# Expected: Detect 1 dangling reference event

# 4. Generate JSON report
mdtvc report --session <EXAMPLE_SESSION_A> --format json --output /tmp/report.json
# Expected: Generate version chain report + conflict event report

# 5. Generate HTML report
mdtvc report --session <EXAMPLE_SESSION_A> --format html --output /tmp/report.html
# Expected: Generate printable HTML report

# 6. Verify API endpoints
curl http://localhost:8000/health
# Expected: {"status":"ok","timestamp":"..."}

curl http://localhost:8000/metrics
# Expected: Return total version count, session count, dangling event count
```

### API Documentation

After starting the service, visit:

- Swagger UI: http://localhost:8000/docs
- ReDoc: http://localhost:8000/redoc
- OpenAPI JSON: http://localhost:8000/openapi.json

---

## Support the Author

If you find this project helpful, feel free to buy me a coffee! ☕

![Buy Me a Coffee](buymeacoffee.png)

**Buy me a coffee (crypto)**

| Chain | Address |
|-------|---------|
| BTC | `bc1qc0f5tv577z7yt59tw8sqaq3tey98xehy32frzd` |
| ETH / USDT | `0x3b7b6c47491e4778157f0756102f134d05070704` |
| SOL | `6Xuk373zc6x6XWcAAuqvbWW92zabJdCmN3CSwpsVM6sd` |

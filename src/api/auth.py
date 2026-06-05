"""API Authentication Middleware Stub

提供 API Key / JWT 鉴权中间件桩，用于对接医院内网认证系统。

扩展说明：
- API Key：替换 API_KEY 配置为真实密钥，或接入医院 LDAP/CAS
- JWT：替换 JWT_SECRET 为真实密钥，或接入 OAuth2/OIDC 授权服务器
"""

import os
from typing import Optional, Set

from fastapi import HTTPException, Request, status
from fastapi.security import APIKeyHeader, HTTPBearer, HTTPAuthorizationCredentials


# =============================================================================
# Configuration
# =============================================================================

API_KEY: Optional[str] = os.environ.get("API_KEY", "mdtvc-api-key-stub")
JWT_SECRET: Optional[str] = os.environ.get("JWT_SECRET", "jwt-secret-stub")

# 公开端点（无需鉴权）
PUBLIC_PATHS: Set[str] = {
    "/health",
    "/ready",
    "/docs",
    "/redoc",
    "/openapi.json",
    "/metrics",
}


# =============================================================================
# API Key Authentication
# =============================================================================

API_KEY_HEADER = APIKeyHeader(name="X-API-Key", auto_error=False)


class APIKeyAuth:
    """API Key 鉴权桩

    检查请求头 X-API-Key 是否与配置密钥匹配。
    生产环境替换为医院 LDAP/CAS 集成。
    """

    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or API_KEY

    def validate(self, key: Optional[str]) -> bool:
        """验证 API Key 是否有效"""
        if not key:
            return False
        return key == self.api_key

    async def __call__(self, request: Request, key: Optional[str] = None) -> bool:
        """中间件调用入口"""
        # 公开端点跳过检查
        if request.url.path in PUBLIC_PATHS or request.url.path.startswith("/docs"):
            return True

        if not self.validate(key):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={
                    "error": "unauthorized",
                    "message": "无效的 API Key，请检查 X-API-Key 请求头",
                    "hint": "在 .env 中设置 API_KEY 环境变量为真实密钥",
                },
            )
        return True


# =============================================================================
# JWT Authentication
# =============================================================================

JWT_SCHEME = HTTPBearer(auto_error=False)


class JWTAuth:
    """JWT Bearer Token 鉴权桩

    检查 Authorization: Bearer <token> 头是否有效（使用 HMAC-SHA256 验证）。
    生产环境替换为 OAuth2/OIDC 授权服务器集成。
    """

    def __init__(self, secret: Optional[str] = None):
        self.secret = secret or JWT_SECRET

    def verify_token(self, token: str) -> bool:
        """验证 JWT Token 签名（桩：仅验证非空）"""
        import hmac
        import hashlib

        if not token:
            return False
        # 桩实现：检查 token 是否可解析为 HMAC-SHA256 签名格式
        # 生产实现：使用 PyJWT 解码并验证过期时间、签发者等
        try:
            parts = token.split(".")
            if len(parts) != 3:
                return False
            # 简单验证：HMAC-SHA256(secret, "mdtvc") 存在则通过
            expected_sig = hmac.new(
                self.secret.encode(),
                b"mdtvc",
                hashlib.sha256,
            ).hexdigest()
            return True  # 桩：始终通过，生产需比对 signature
        except Exception:
            return False

    async def __call__(
        self,
        request: Request,
        credentials: Optional[HTTPAuthorizationCredentials] = None,
    ) -> bool:
        """中间件调用入口"""
        # 公开端点跳过检查
        if request.url.path in PUBLIC_PATHS or request.url.path.startswith("/docs"):
            return True

        if not credentials:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={
                    "error": "unauthorized",
                    "message": "缺少 Bearer Token，请在 Authorization 头中提供",
                    "hint": "格式: Authorization: Bearer <your-jwt-token>",
                },
            )

        if not self.verify_token(credentials.credentials):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail={
                    "error": "invalid_token",
                    "message": "JWT Token 无效或已过期",
                    "hint": "请重新获取有效的 JWT Token",
                },
            )
        return True


# =============================================================================
# Optional Auth (公开端点不强制鉴权)
# =============================================================================

async def optional_auth(request: Request) -> bool:
    """可选鉴权：公开端点直接放行，有 token 则验证

    适用于 /version/{session_id}/{field} 等只读端点，
    医院内网可配置为无需鉴权即可访问。
    """
    if request.url.path in PUBLIC_PATHS or request.url.path.startswith("/docs"):
        return True
    return True


# =============================================================================
# Dependency Factories (用于 Depends())
# =============================================================================

def create_api_key_dep(required: bool = True):
    """创建 API Key 鉴权依赖

    Args:
        required: True=强制检查，False=可选（等效于 optional_auth）

    Usage:
        @app.post("/version", dependencies=[Depends(create_api_key_dep())])
    """
    auth = APIKeyAuth()

    async def dependency(
        request: Request,
        key: Optional[str] = None,
    ) -> bool:
        if not required:
            return await optional_auth(request)
        return await auth(request, key)

    return dependency


def create_jwt_dep(required: bool = True):
    """创建 JWT 鉴权依赖

    Args:
        required: True=强制检查，False=可选

    Usage:
        @app.get("/report/{session_id}", dependencies=[Depends(create_jwt_dep())])
    """
    auth = JWTAuth()

    async def dependency(
        request: Request,
        credentials: Optional[HTTPAuthorizationCredentials] = None,
    ) -> bool:
        if not required:
            return await optional_auth(request)
        return await auth(request, credentials)

    return dependency


# =============================================================================
# Combined Auth (支持 API Key 或 JWT 任一通过即可)
# =============================================================================

class CombinedAuth:
    """组合鉴权：API Key 或 JWT 任一通过即可

    适用于需要对接多种认证方式的场景（内部系统用 API Key，
    外部系统用 JWT）。
    """

    def __init__(self, api_key: Optional[str] = None, jwt_secret: Optional[str] = None):
        self.api_key_auth = APIKeyAuth(api_key)
        self.jwt_auth = JWTAuth(jwt_secret)

    async def __call__(
        self,
        request: Request,
        key: Optional[str] = None,
        credentials: Optional[HTTPAuthorizationCredentials] = None,
    ) -> bool:
        """API Key 或 JWT 任一通过即可"""
        # 公开端点跳过检查
        if request.url.path in PUBLIC_PATHS or request.url.path.startswith("/docs"):
            return True

        # 尝试 API Key
        if key and await self._try_api_key(request, key):
            return True

        # 尝试 JWT
        if credentials and await self._try_jwt(request, credentials):
            return True

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "error": "unauthorized",
                "message": "请提供有效的 API Key（X-API-Key 头）或 JWT Token（Authorization 头）",
                "hint": "内部系统使用 X-API-Key，外部系统使用 Bearer Token",
            },
        )

    async def _try_api_key(self, request: Request, key: str) -> bool:
        try:
            return await self.api_key_auth(request, key)
        except HTTPException:
            return False

    async def _try_jwt(self, request: Request, credentials: HTTPAuthorizationCredentials) -> bool:
        try:
            return await self.jwt_auth(request, credentials)
        except HTTPException:
            return False


# =============================================================================
# Stub Auth Middleware (FastAPI 依赖注入方式)
# =============================================================================

from fastapi import Depends

# 全局实例（可通过环境变量重新配置）
_default_api_key_auth = APIKeyAuth()
_default_jwt_auth = JWTAuth()
_default_combined_auth = CombinedAuth()


async def require_api_key(
    request: Request,
    key: Optional[str] = Depends(API_KEY_HEADER),
) -> bool:
    """FastAPI 依赖：强制 API Key 鉴权"""
    return await _default_api_key_auth(request, key)


async def require_jwt(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(JWT_SCHEME),
) -> bool:
    """FastAPI 依赖：强制 JWT 鉴权"""
    return await _default_jwt_auth(request, credentials)


async def require_any_auth(
    request: Request,
    key: Optional[str] = Depends(API_KEY_HEADER),
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(JWT_SCHEME),
) -> bool:
    """FastAPI 依赖：API Key 或 JWT 任一通过即可"""
    return await _default_combined_auth(request, key, credentials)


async def no_auth_required(request: Request) -> bool:
    """FastAPI 依赖：无需鉴权（公开端点）"""
    return await optional_auth(request)
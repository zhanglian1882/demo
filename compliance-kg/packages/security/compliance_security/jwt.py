"""最小 JWT 实现（HS256 自签 + 可选 RS256/JWKS 校验）。

设计取舍：
- 不引入 PyJWT：HS256 用标准库 hmac/hashlib 即可，测试密钥签发与校验可完全离线；
- RS256 需要非对称验签，依赖可选包 cryptography；未安装时明确报错，不静默降级；
- 只实现平台需要的校验项：签名、alg 白名单、exp/nbf/iat、iss、aud。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Any, Callable, Mapping


class JwtError(Exception):
    """令牌非法（签名、格式、声明校验失败）。"""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    try:
        return base64.urlsafe_b64decode(data + padding)
    except Exception as exc:  # noqa: BLE001 - 统一转成 JwtError
        raise JwtError("JWT_MALFORMED", "令牌不是合法的 base64url") from exc


def _json_bytes(payload: Mapping[str, Any]) -> bytes:
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sign_hs256(claims: Mapping[str, Any], secret: str) -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    signing_input = b".".join(
        (b64url_encode(_json_bytes(header)).encode("ascii"), b64url_encode(_json_bytes(claims)).encode("ascii"))
    )
    signature = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return signing_input.decode("ascii") + "." + b64url_encode(signature)


def _split(token: str) -> tuple[dict[str, Any], dict[str, Any], bytes, bytes]:
    parts = token.split(".")
    if len(parts) != 3:
        raise JwtError("JWT_MALFORMED", "令牌必须由 header.payload.signature 三段组成")
    try:
        header = json.loads(b64url_decode(parts[0]))
        payload = json.loads(b64url_decode(parts[1]))
    except (json.JSONDecodeError, JwtError) as exc:
        raise JwtError("JWT_MALFORMED", "令牌 header/payload 不是合法 JSON") from exc
    if not isinstance(header, dict) or not isinstance(payload, dict):
        raise JwtError("JWT_MALFORMED", "令牌 header/payload 必须是 JSON 对象")
    signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
    return header, payload, signing_input, b64url_decode(parts[2])


@dataclass(frozen=True)
class HmacKeyResolver:
    """HS256 共享密钥（本地测试 / Mock IdP 使用）。"""

    secret: str
    alg: str = "HS256"

    def __call__(self, header: Mapping[str, Any]) -> bytes:
        if header.get("alg") != self.alg:
            raise JwtError("JWT_ALG_NOT_ALLOWED", f"仅允许 {self.alg}，实际 {header.get('alg')}")
        return self.secret.encode("utf-8")


@dataclass
class JwksKeyResolver:
    """JWKS 公钥解析（RS256）。

    jwks 可以是已下载的 JWKS dict，也可给出 jwks_uri + fetch 函数；本环境无公网 IdP，
    该路径只在配置 OIDC_JWKS_URI 时启用，缺少 cryptography 会明确失败。
    """

    jwks: dict[str, Any]
    alg: str = "RS256"
    fetch: Callable[[str], dict[str, Any]] | None = None
    jwks_uri: str | None = None

    def __call__(self, header: Mapping[str, Any]) -> Any:
        if header.get("alg") != self.alg:
            raise JwtError("JWT_ALG_NOT_ALLOWED", f"仅允许 {self.alg}，实际 {header.get('alg')}")
        kid = header.get("kid")
        keys = (self.jwks or {}).get("keys") or []
        if not keys and self.jwks_uri and self.fetch is not None:
            self.jwks = self.fetch(self.jwks_uri)
            keys = self.jwks.get("keys") or []
        matches = [key for key in keys if kid is None or key.get("kid") == kid]
        if not matches:
            raise JwtError("JWT_KEY_NOT_FOUND", f"JWKS 中找不到 kid={kid} 的公钥")
        try:  # pragma: no cover - 依赖可选包 cryptography
            from cryptography.hazmat.primitives.asymmetric import rsa
            from cryptography.hazmat.primitives.asymmetric.padding import PKCS1v15
            from cryptography.hazmat.primitives import hashes
        except Exception as exc:  # noqa: BLE001
            raise JwtError(
                "JWKS_UNAVAILABLE",
                "RS256/JWKS 校验依赖可选包 cryptography，当前环境未安装；"
                "本地测试请使用 HS256 测试密钥（OIDC_LOCAL_SECRET）",
            ) from exc
        key = matches[0]
        n = int.from_bytes(b64url_decode(key["n"]), "big")
        e = int.from_bytes(b64url_decode(key["e"]), "big")
        return (rsa.RSAPublicNumbers(e, n).public_key(), PKCS1v15(), hashes.SHA256())


def _verify_signature(
    header: Mapping[str, Any],
    signing_input: bytes,
    signature: bytes,
    resolver: Callable[[Mapping[str, Any]], Any],
) -> None:
    key = resolver(header)
    if isinstance(key, bytes):
        expected = hmac.new(key, signing_input, hashlib.sha256).digest()
        if not hmac.compare_digest(expected, signature):
            raise JwtError("JWT_SIGNATURE_INVALID", "令牌签名校验失败")
        return
    # RS256：resolver 返回 (public_key, padding, hash)
    public_key, padding, algorithm = key
    try:  # pragma: no cover - 依赖可选包 cryptography
        public_key.verify(signature, signing_input, padding, algorithm)
    except Exception as exc:  # noqa: BLE001
        raise JwtError("JWT_SIGNATURE_INVALID", "令牌签名校验失败") from exc


def decode_jwt(
    token: str,
    *,
    key_resolver: Callable[[Mapping[str, Any]], Any],
    issuer: str | None = None,
    audience: str | None = None,
    leeway: int = 30,
    now: float | None = None,
) -> dict[str, Any]:
    if not token or token.count(".") != 2:
        raise JwtError("JWT_MALFORMED", "令牌格式非法")
    header, claims, signing_input, signature = _split(token)
    if header.get("typ") not in (None, "JWT", "at+jwt"):
        raise JwtError("JWT_MALFORMED", f"不支持的 typ: {header.get('typ')}")
    _verify_signature(header, signing_input, signature, key_resolver)

    timestamp = time.time() if now is None else now
    exp = claims.get("exp")
    if not isinstance(exp, (int, float)):
        raise JwtError("JWT_EXPIRED", "令牌缺少 exp")
    if timestamp > float(exp) + leeway:
        raise JwtError("JWT_EXPIRED", "令牌已过期")
    nbf = claims.get("nbf")
    if isinstance(nbf, (int, float)) and timestamp + leeway < float(nbf):
        raise JwtError("JWT_NOT_YET_VALID", "令牌尚未生效")
    iat = claims.get("iat")
    if isinstance(iat, (int, float)) and float(iat) > timestamp + leeway:
        raise JwtError("JWT_NOT_YET_VALID", "令牌签发时间在未来")
    if issuer is not None and claims.get("iss") != issuer:
        raise JwtError("JWT_ISSUER_MISMATCH", f"issuer 不匹配：期望 {issuer}")
    if audience is not None:
        aud = claims.get("aud")
        audiences = aud if isinstance(aud, list) else [aud]
        if audience not in audiences:
            raise JwtError("JWT_AUDIENCE_MISMATCH", f"audience 不匹配：期望 {audience}")
    return claims

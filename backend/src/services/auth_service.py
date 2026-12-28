"""认证服务：JWT 签发/验证"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from passlib.context import CryptContext
from passlib.exc import UnknownHashError

from src.config import get_config
from src.models.user import User
from src.services import system_recovery_auth as recovery_auth

_PASSWORD_CONTEXT = CryptContext(schemes=["pbkdf2_sha256"], deprecated="auto")
_MIN_PASSWORD_LENGTH = 8


@dataclass(frozen=True)
class TokenIdentity:
    """JWT 身份载荷。"""

    user_id: int
    username: str
    auth_version: int
    recovery_context: Optional[recovery_auth.RecoveryAuthContext] = field(default=None, compare=False, repr=False)


def validate_password_policy(password: str) -> None:
    if len(password) < _MIN_PASSWORD_LENGTH:
        raise ValueError(f"密码长度不能少于 {_MIN_PASSWORD_LENGTH} 个字符")


def hash_password(password: str) -> str:
    validate_password_policy(password)
    return _PASSWORD_CONTEXT.hash(password)


def has_usable_password_hash(hashed: Optional[str]) -> bool:
    if not hashed:
        return False
    try:
        handler = _PASSWORD_CONTEXT.identify(hashed, resolve=True)
    except ValueError:
        return False
    if handler is None:
        return False
    try:
        handler.from_string(hashed)
    except (TypeError, ValueError):
        return False
    return True


def verify_password(password: str, hashed: Optional[str]) -> bool:
    if not has_usable_password_hash(hashed):
        return False
    try:
        return _PASSWORD_CONTEXT.verify(password, hashed)
    except (UnknownHashError, ValueError):
        return False


def change_own_password(user: User, current_password: str, new_password: str) -> None:
    """修改当前普通用户自己的密码，并使旧 token 立即失效。"""
    if not verify_password(current_password, user.hashed_password):
        raise ValueError("当前密码错误")
    if new_password == current_password:
        raise ValueError("新密码不能与当前密码相同")
    validate_password_policy(new_password)
    user.hashed_password = hash_password(new_password)
    user.auth_version += 1


def _encode_access_token(
    user_id: int,
    username: str,
    auth_version: int,
    *,
    expected_context: Optional[recovery_auth.RecoveryAuthContext] = None,
) -> str:
    config = get_config().auth
    expire = datetime.now(timezone.utc) + timedelta(minutes=config.access_token_expire_minutes)
    payload = recovery_auth.attach_recovery_generation_claim(
        {
            "sub": str(user_id),
            "username": username,
            "ver": auth_version,
            "exp": expire,
        },
        expected_context=expected_context,
    )
    return jwt.encode(payload, config.secret_key, algorithm=config.algorithm)


def create_access_token(user_id: int, username: str, auth_version: int) -> str:
    return _encode_access_token(user_id, username, auth_version)


def refresh_access_token(
    user_id: int,
    username: str,
    auth_version: int,
    *,
    context: Optional[recovery_auth.RecoveryAuthContext],
) -> str:
    """使用已校验的同一运行时上下文重新签发 token；不回退到当前上下文。"""
    validated = recovery_auth.require_recovery_auth_context(context)
    return _encode_access_token(user_id, username, auth_version, expected_context=validated)


def decode_token(token: str) -> TokenIdentity:
    """解码 JWT，返回稳定主键、用户名快照与认证版本。失败抛出 jwt.PyJWTError。"""
    config = get_config().auth
    payload = jwt.decode(token, config.secret_key, algorithms=[config.algorithm])
    try:
        context = recovery_auth.verify_recovery_generation_claim(payload)
    except recovery_auth.RecoveryAuthError as exc:
        if exc.code in {
            recovery_auth.RECOVERY_AUTH_TOKEN_CLAIM_MISSING,
            recovery_auth.RECOVERY_AUTH_TOKEN_CLAIM_MISMATCH,
        }:
            raise jwt.InvalidTokenError("invalid token payload") from exc
        raise
    try:
        return TokenIdentity(
            user_id=int(payload["sub"]),
            username=str(payload["username"]),
            auth_version=int(payload["ver"]),
            recovery_context=context,
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise jwt.InvalidTokenError("invalid token payload") from exc

"""极简鉴权：HMAC 签名 token + 角色过滤（不引入额外依赖）。"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from dataclasses import dataclass

# 签名密钥必须来自环境变量。未配置时生成进程内随机密钥——这能防止「默认密钥被公开后
# 任何人可自行签发 token」，代价是重启后旧 token 全部失效，且多副本之间无法互验。
# 多进程/多副本部署请显式设置：export AUTH_SECRET=$(openssl rand -hex 32)
_secret = os.environ.get("AUTH_SECRET")
SECRET = _secret.encode() if _secret else secrets.token_bytes(32)
TOKEN_TTL = 8 * 3600

# 演示账号：生产环境应接企业 SSO / LDAP
USERS = {
    "operator01": {"password": "op123", "role": "operator", "name": "王强（操作工）"},
    "process01": {"password": "pe123", "role": "process", "name": "张工（工艺）"},
    "quality01": {"password": "qa123", "role": "quality", "name": "李工（质量）"},
    "manager01": {"password": "mg123", "role": "manager", "name": "田明（生产经理）"},
}

# 角色 -> 可见文档类型 / 可见工位（None 表示不限）
ROLE_POLICY = {
    "operator": {"doc_types": ["SOP", "TRAINING"], "work_centers": ["WC-CUT", "WC-CNC", "WC-WASH", "WC-ASM", "WC-QC"]},
    "process": {"doc_types": ["SOP", "DRAWING", "ECN", "MANUAL", "INSPECTION"], "work_centers": None},
    "quality": {"doc_types": ["SOP", "INSPECTION", "8D", "ECN"], "work_centers": None},
    "manager": {"doc_types": None, "work_centers": None},
}


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def sign(username: str, role: str, ttl=TOKEN_TTL) -> str:
    payload = {"sub": username, "role": role, "exp": int(time.time()) + ttl}
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    mac = hmac.new(SECRET, body.encode(), hashlib.sha256).digest()
    return f"{body}.{_b64(mac)}"


def verify(token: str):
    try:
        body, sig = token.split(".", 1)
        expect = _b64(hmac.new(SECRET, body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expect):
            return None
        payload = json.loads(_unb64(body))
        if payload.get("exp", 0) < time.time():
            return None
        if payload.get("role") not in ROLE_POLICY:
            return None
        return payload
    except Exception:
        return None


def login(username: str, password: str):
    u = USERS.get(username)
    if not u or u["password"] != password:
        return None
    return {"token": sign(username, u["role"]), "role": u["role"], "name": u["name"]}


def filters_for(role: str):
    """返回 (doc_types, work_centers)。"""
    p = ROLE_POLICY.get(role, ROLE_POLICY["operator"])
    return p["doc_types"], p["work_centers"]

"""JWT + RBAC helpers for Sentinel API."""
from __future__ import annotations
import os, functools
from datetime import datetime, timedelta, timezone
import jwt
from flask import request, jsonify, g
from werkzeug.security import check_password_hash

JWT_SECRET = os.environ.get("JWT_SECRET") or "dev-insecure-change-me"
JWT_ALGO   = "HS256"
JWT_TTL_H  = int(os.environ.get("JWT_TTL_HOURS", "8"))

# which roles can hit which route groups
ROLE_MATRIX = {
    "ADMIN":           {"*"},
    "POLICE_OPERATOR": {"map","live","events","alerts","watchlist","cameras"},
    "ANALYST":         {"map","events","alerts","watchlist","cameras","health","reports"},
    "VIEWER":          {"map","live","events","alerts","cameras","health"},
}

def make_token(user: dict) -> str:
    payload = {
        "sub":      str(user["user_id"]),   # ← cast to str
        "username": user["username"],
        "role":     user["role"],
        "dept_id":  user.get("department_id"),
        "exp":      datetime.now(timezone.utc) + timedelta(hours=JWT_TTL_H),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGO)

def _decode(token: str) -> dict | None:
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGO])
    except Exception:
        return None

def _extract_token() -> str | None:
    h = request.headers.get("Authorization", "")
    if h.startswith("Bearer "):
        return h[7:].strip()
    return request.args.get("token") or None

def current_user() -> dict | None:
    if hasattr(g, "_sentinel_user"):
        return g._sentinel_user
    tok = _extract_token()
    g._sentinel_user = _decode(tok) if tok else None
    return g._sentinel_user

def require_auth(fn):
    @functools.wraps(fn)
    def wrapper(*a, **kw):
        u = current_user()
        if not u:
            return jsonify({"error": "auth required"}), 401
        return fn(*a, **kw)
    return wrapper

def require_role(*allowed):
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*a, **kw):
            u = current_user()
            if not u:
                return jsonify({"error": "auth required"}), 401
            role = u.get("role")
            grants = ROLE_MATRIX.get(role, set())
            if "*" in grants or any(r in grants for r in allowed):
                return fn(*a, **kw)
            return jsonify({"error": "forbidden"}), 403
        return wrapper
    return deco
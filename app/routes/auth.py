"""Authentication, workspace onboarding, session cookies, and current user profile."""

from __future__ import annotations

import secrets
import time

from flask import Blueprint, current_app, g, jsonify, make_response, request

from app.repositories.base import ROOT
from app.repositories.retailers import create_retailer_workspace, get_retailer_profile
from app.security import (
    AuthError,
    authenticate_request,
    hash_password_dev,
    rate_limit,
    require_auth,
    sanitize_firebase_key,
    sanitize_text,
)

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")


def _issue_dev_session(db, uid: str, email: str, retailer_id: str, role: str = "owner") -> str:
    token = f"dev_{secrets.token_urlsafe(32)}"
    expires_at = int(time.time() * 1000) + 7 * 86_400_000
    db.set(
        f"{ROOT}/dev_sessions/{sanitize_firebase_key(token)}",
        {
            "uid": uid,
            "email": email,
            "retailerId": retailer_id,
            "role": role,
            "expiresAt": expires_at,
        },
    )
    return token


@auth_bp.post("/session")
@rate_limit(scope="auth")
def create_session():
    """Exchange a Firebase ID token for a secure HttpOnly session cookie (or return claims)."""
    cfg = current_app.config["APP_CONFIG"]
    fb_auth = current_app.extensions["fb_auth"]
    db = current_app.extensions["db"]
    body = request.get_json(silent=True) or {}
    id_token = (body.get("idToken") or "").strip()
    if not id_token:
        return jsonify({"error": "idToken is required."}), 400

    try:
        decoded = fb_auth.verify_id_token(id_token, check_revoked=True)
    except Exception:
        return jsonify({"error": "Invalid or expired Firebase ID token."}), 401

    uid = decoded["uid"]
    email = decoded.get("email", "")
    mapping = db.get(f"{ROOT}/user_retailers/{sanitize_firebase_key(uid)}")
    retailer_id = mapping.get("retailerId") if mapping else decoded.get("retailerId")

    if not retailer_id and body.get("businessName"):
        profile = create_retailer_workspace(
            db,
            owner_uid=uid,
            email=email,
            business_name=body.get("businessName", "My Store"),
            phone=body.get("phone", ""),
            currency=body.get("currency", "NPR"),
        )
        retailer_id = profile["retailerId"]
        try:
            fb_auth.set_custom_user_claims(uid, {"retailerId": retailer_id, "role": "owner"})
        except Exception:
            pass

    if not retailer_id:
        return jsonify({"needsOnboarding": True, "uid": uid, "email": email}), 200

    profile = get_retailer_profile(db, retailer_id)
    resp = make_response(
        jsonify(
            {
                "ok": True,
                "uid": uid,
                "email": email,
                "role": (mapping or {}).get("role", "owner"),
                "retailerId": retailer_id,
                "profile": profile,
            }
        )
    )
    if not fb_auth.dev_mode:
        try:
            cookie = fb_auth.create_session_cookie(id_token, expires_in_seconds=5 * 86400)
            resp.set_cookie(
                "rf_session",
                cookie,
                max_age=5 * 86400,
                httponly=True,
                secure=cfg.is_production,
                samesite="Lax",
            )
        except Exception:
            pass
    return resp


@auth_bp.post("/onboard")
@rate_limit(scope="auth")
def onboard_workspace():
    """Create a retailer workspace for a newly authenticated Firebase user."""
    fb_auth = current_app.extensions["fb_auth"]
    db = current_app.extensions["db"]
    try:
        ctx = authenticate_request(resolve_retailer=False)
    except AuthError as exc:
        return jsonify({"error": exc.message}), exc.status_code

    uid = ctx["uid"]
    existing = db.get(f"{ROOT}/user_retailers/{sanitize_firebase_key(uid)}")
    if existing and existing.get("retailerId"):
        rid = existing["retailerId"]
        return jsonify({"ok": True, "retailerId": rid, "profile": get_retailer_profile(db, rid)})

    body = request.get_json(silent=True) or {}
    business_name = sanitize_text(body.get("businessName"), 140)
    if not business_name:
        return jsonify({"error": "Business name is required."}), 400

    profile = create_retailer_workspace(
        db,
        owner_uid=uid,
        email=ctx.get("email", ""),
        business_name=business_name,
        phone=sanitize_text(body.get("phone"), 40),
        currency=sanitize_text(body.get("currency", "NPR"), 8) or "NPR",
    )
    try:
        fb_auth.set_custom_user_claims(uid, {"retailerId": profile["retailerId"], "role": "owner"})
    except Exception:
        pass
    return jsonify({"ok": True, "retailerId": profile["retailerId"], "profile": profile}), 201


@auth_bp.post("/dev/register")
@rate_limit(scope="auth")
def dev_register():
    """Local development/testing registration when ALLOW_DEV_AUTH=true and not in production."""
    cfg = current_app.config["APP_CONFIG"]
    if not (cfg.allow_dev_auth and not cfg.is_production):
        return jsonify({"error": "Not found."}), 404

    db = current_app.extensions["db"]
    body = request.get_json(silent=True) or {}
    email = sanitize_text(body.get("email"), 180).lower()
    password = str(body.get("password") or "")
    business_name = sanitize_text(body.get("businessName"), 140) or "My Store"
    if not email or "@" not in email:
        return jsonify({"error": "Valid email is required."}), 400
    if len(password) < 6:
        return jsonify({"error": "Password must be at least 6 characters."}), 400

    email_key = sanitize_firebase_key(email)
    if db.get(f"{ROOT}/dev_users/{email_key}"):
        return jsonify({"error": "An account with this email already exists."}), 409

    uid = f"devu_{secrets.token_hex(6)}"
    salt = secrets.token_hex(12)
    profile = create_retailer_workspace(
        db,
        owner_uid=uid,
        email=email,
        business_name=business_name,
        phone=sanitize_text(body.get("phone"), 40),
        currency=sanitize_text(body.get("currency", "NPR"), 8) or "NPR",
    )
    db.set(
        f"{ROOT}/dev_users/{email_key}",
        {
            "uid": uid,
            "email": email,
            "salt": salt,
            "passwordHash": hash_password_dev(password, salt),
            "retailerId": profile["retailerId"],
            "role": "owner",
        },
    )
    token = _issue_dev_session(db, uid, email, profile["retailerId"])
    resp = make_response(
        jsonify(
            {
                "ok": True,
                "token": token,
                "uid": uid,
                "email": email,
                "retailerId": profile["retailerId"],
                "role": "owner",
                "profile": profile,
            }
        ),
        201,
    )
    resp.set_cookie("rf_session", token, max_age=7 * 86400, httponly=True, samesite="Lax")
    return resp


@auth_bp.post("/dev/login")
@rate_limit(scope="auth")
def dev_login():
    """Local development/testing login when ALLOW_DEV_AUTH=true and not in production."""
    cfg = current_app.config["APP_CONFIG"]
    if not (cfg.allow_dev_auth and not cfg.is_production):
        return jsonify({"error": "Not found."}), 404

    db = current_app.extensions["db"]
    body = request.get_json(silent=True) or {}
    email = sanitize_text(body.get("email"), 180).lower()
    password = str(body.get("password") or "")
    user = db.get(f"{ROOT}/dev_users/{sanitize_firebase_key(email)}")
    if not user or hash_password_dev(password, user["salt"]) != user["passwordHash"]:
        return jsonify({"error": "Invalid email or password."}), 401

    token = _issue_dev_session(db, user["uid"], email, user["retailerId"], user.get("role", "owner"))
    profile = get_retailer_profile(db, user["retailerId"])
    resp = make_response(
        jsonify(
            {
                "ok": True,
                "token": token,
                "uid": user["uid"],
                "email": email,
                "retailerId": user["retailerId"],
                "role": user.get("role", "owner"),
                "profile": profile,
            }
        )
    )
    resp.set_cookie("rf_session", token, max_age=7 * 86400, httponly=True, samesite="Lax")
    return resp


@auth_bp.post("/logout")
def logout():
    db = current_app.extensions["db"]
    cookie = request.cookies.get("rf_session")
    if cookie and cookie.startswith("dev_"):
        db.delete(f"{ROOT}/dev_sessions/{sanitize_firebase_key(cookie)}")
    resp = make_response(jsonify({"ok": True}))
    resp.delete_cookie("rf_session")
    return resp


@auth_bp.get("/me")
@require_auth()
def me():
    db = current_app.extensions["db"]
    rid = g.retailer_id
    return jsonify(
        {
            "uid": g.user_uid,
            "email": g.user_email,
            "role": g.user_role,
            "retailerId": rid,
            "profile": get_retailer_profile(db, rid),
        }
    )

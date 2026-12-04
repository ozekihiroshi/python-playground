from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import hmac
import json
import os
import secrets
import time
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import jwt
from jwt.algorithms import RSAAlgorithm

SESSION_COOKIE = "python_playground_session"
SESSION_TTL_SEC = 12 * 3600

ALLOWED_ROLES = {
    "http://purl.imsglobal.org/vocab/lis/v2/membership#Learner",
    "http://purl.imsglobal.org/vocab/lis/v2/membership#Instructor",
    "http://purl.imsglobal.org/vocab/lis/v2/membership#TeachingAssistant",
    "http://purl.imsglobal.org/vocab/lis/v2/institution/person#Student",
    "http://purl.imsglobal.org/vocab/lis/v2/institution/person#Instructor",
    "http://purl.imsglobal.org/vocab/lis/v2/institution/person#Administrator",
    "http://purl.imsglobal.org/vocab/lis/v2/system/person#Administrator",
}


@dataclass(frozen=True)
class SessionUser:
    user_id: str
    name: str
    role: str


class LtiManager:
    def __init__(self) -> None:
        self.issuer = os.environ.get("LTI_ISSUER", "").strip().rstrip("/")
        self.client_ids = [
            v.strip()
            for v in os.environ.get("LTI_CLIENT_ID", "").split(",")
            if v.strip()
        ]
        self.deployment_ids = {
            v.strip()
            for v in os.environ.get("LTI_DEPLOYMENT_IDS", "").split(",")
            if v.strip()
        }
        self.authorize_url = os.environ.get("LTI_AUTHORIZE_URL", "").strip()
        self.jwks_endpoint = os.environ.get("LTI_JWKS_ENDPOINT", "").strip()
        self.username_key = os.environ.get("LTI_USERNAME_KEY", "sub").strip() or "sub"
        self.secret = os.environ.get("APP_SECRET", "").strip() or secrets.token_urlsafe(32)
        self._jwks_cache: tuple[float, dict] | None = None

    @property
    def enabled(self) -> bool:
        return bool(
            self.issuer
            and self.client_ids
            and self.authorize_url
            and self.jwks_endpoint
        )

    def encode_session(self, user: SessionUser) -> str:
        payload = {
            "uid": user.user_id,
            "name": user.name,
            "role": user.role,
            "exp": int(time.time()) + SESSION_TTL_SEC,
        }
        raw = base64.urlsafe_b64encode(
            json.dumps(payload, separators=(",", ":")).encode("utf-8")
        ).decode("ascii")
        sig = hmac.new(
            self.secret.encode("utf-8"), raw.encode("ascii"), hashlib.sha256
        ).hexdigest()
        return f"{raw}.{sig}"

    def decode_session(self, cookie: str | None) -> SessionUser | None:
        if not cookie or "." not in cookie:
            return None
        raw, sig = cookie.rsplit(".", 1)
        expected = hmac.new(
            self.secret.encode("utf-8"), raw.encode("ascii"), hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        try:
            data = json.loads(base64.urlsafe_b64decode(raw.encode("ascii")))
            if int(data.get("exp", 0)) < int(time.time()):
                return None
            uid = str(data.get("uid", "")).strip()
            if not uid:
                return None
            return SessionUser(
                user_id=uid,
                name=str(data.get("name", uid))[:80],
                role=str(data.get("role", "learner"))[:40],
            )
        except Exception:
            return None

    def extract_lesson_from_uri(self, uri: str) -> str:
        if not uri:
            return ""
        parsed = urlsplit(uri)
        qs = parse_qs(parsed.query)
        if "lesson" in qs and qs["lesson"]:
            return qs["lesson"][0].strip()
        # Support legacy JupyterHub tree URLs: /hub/user-redirect/lab/tree/[ja/]01_...ipynb
        marker = "/lab/tree/"
        if marker in parsed.path:
            rel = parsed.path.split(marker, 1)[1].strip("/")
            if rel.startswith("ja/"):
                return rel
            if rel.endswith(".ipynb"):
                return f"en/{rel}"
        return ""

    def build_oidc_redirect(
        self,
        *,
        login_hint: str,
        lti_message_hint: str,
        redirect_uri: str,
        state: str,
        nonce: str,
        client_id: str = "",
    ) -> str:
        chosen_client = client_id if client_id in self.client_ids else self.client_ids[0]
        params = {
            "scope": "openid",
            "response_type": "id_token",
            "response_mode": "form_post",
            "prompt": "none",
            "client_id": chosen_client,
            "redirect_uri": redirect_uri,
            "login_hint": login_hint,
            "state": state,
            "nonce": nonce,
        }
        if lti_message_hint:
            params["lti_message_hint"] = lti_message_hint
        sep = "&" if "?" in self.authorize_url else "?"
        return f"{self.authorize_url}{sep}{urlencode(params)}"

    async def _fetch_jwks(self, force: bool = False) -> dict:
        now = time.monotonic()
        if not force and self._jwks_cache and now - self._jwks_cache[0] < 300:
            return self._jwks_cache[1]
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(self.jwks_endpoint)
            resp.raise_for_status()
            data = resp.json()
        self._jwks_cache = (now, data)
        return data

    async def verify_id_token(self, id_token: str, expected_nonce: str) -> tuple[SessionUser, str]:
        header = jwt.get_unverified_header(id_token)
        kid = header.get("kid")
        jwks = await self._fetch_jwks(force=False)
        key_dict = next((k for k in jwks.get("keys", []) if not kid or k.get("kid") == kid), None)
        if key_dict is None:
            jwks = await self._fetch_jwks(force=True)
            key_dict = next((k for k in jwks.get("keys", []) if not kid or k.get("kid") == kid), None)
        if key_dict is None:
            raise ValueError("Moodle JWKS に一致する署名鍵が見つかりませんでした。")

        public_key = RSAAlgorithm.from_jwk(json.dumps(key_dict))
        claims = jwt.decode(
            id_token,
            key=public_key,
            algorithms=["RS256"],
            audience=self.client_ids,
            issuer=self.issuer,
            options={"require": ["exp", "iat", "sub", "nonce"]},
        )

        if claims.get("nonce") != expected_nonce:
            raise ValueError("LTI nonce の検証に失敗しました。")

        if self.deployment_ids:
            dep = str(claims.get("https://purl.imsglobal.org/spec/lti/claim/deployment_id", ""))
            if dep not in self.deployment_ids:
                raise ValueError("許可されていない Moodle deployment ID です。")

        roles = set(claims.get("https://purl.imsglobal.org/spec/lti/claim/roles", []))
        if roles and not roles.intersection(ALLOWED_ROLES):
            raise ValueError("ゲストまたは許可されていないロールからは利用できません。")

        uid = str(claims.get(self.username_key) or claims.get("sub") or "").strip()
        if not uid:
            raise ValueError("ユーザー識別子を取得できませんでした。")
        display_name = str(claims.get("name") or claims.get("given_name") or f"User-{uid}")[:80]
        is_instructor = any(
            k in r for r in roles for k in ("Instructor", "TeachingAssistant", "Administrator")
        )
        target_uri = str(claims.get("https://purl.imsglobal.org/spec/lti/claim/target_link_uri", ""))
        lesson = self.extract_lesson_from_uri(target_uri)
        return SessionUser(user_id=uid, name=display_name, role="instructor" if is_instructor else "learner"), lesson

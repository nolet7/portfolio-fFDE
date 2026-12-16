import shutil
import time
import unittest
from unittest.mock import patch

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.main import create_app
from tests.helpers import bearer, make_data_dir, settings

ISSUER = "https://login.example.com/"
AUDIENCE = "northstar-analyzer"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
ATTACKER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class FakeJwks:
    class Signing:
        key = KEY.public_key()

    def get_signing_key_from_jwt(self, token):
        return self.Signing()


def token(key=KEY, algorithm="RS256", **overrides):
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": "user-42",
        "iat": now,
        "exp": now + 300,
        "tenant": "northstar",
        "groups": ["finance-analyst"],
    }
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm=algorithm)


class OidcTests(unittest.TestCase):
    def setUp(self):
        data = make_data_dir()
        self.addCleanup(shutil.rmtree, data, ignore_errors=True)
        patcher = patch("app.auth.jwks_client", return_value=FakeJwks())
        patcher.start()
        self.addCleanup(patcher.stop)
        app = create_app(
            settings(
                data,
                auth_mode="oidc",
                demo_tokens={},
                oidc_jwks_url="https://login.example.com/keys",
                oidc_issuer=ISSUER,
                oidc_audience=AUDIENCE,
            )
        )
        self.client = TestClient(app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def status(self, tok, path="/v1/documents", method="get"):
        return getattr(self.client, method)(path, headers=bearer(tok)).status_code

    def test_valid_analyst_and_controller(self):
        docs = self.client.get("/v1/documents", headers=bearer(token())).json()["documents"]
        self.assertNotIn("ns-bp-fy2025-draft", {d["doc_id"] for d in docs})
        controller = token(groups=["finance-controller"])
        self.assertEqual(self.status(controller, "/v1/admin/reload", "post"), 200)
        self.assertEqual(self.status(token(), "/v1/admin/reload", "post"), 403)

    def test_rejected_tokens(self):
        now = int(time.time())
        cases = {
            "expired": token(exp=now - 120, iat=now - 600),
            "wrong audience": token(aud="someone-else"),
            "wrong issuer": token(iss="https://evil.example.com/"),
            "missing tenant": token(tenant=None),
            "malformed tenant": token(tenant="../other"),
            "missing exp": token(exp=None),
            "groups not a list": token(groups="finance-analyst"),
            "wrong signing key": token(key=ATTACKER_KEY),
            "symmetric algorithm": jwt.encode(
                {"iss": ISSUER, "aud": AUDIENCE, "sub": "x", "tenant": "northstar", "iat": now, "exp": now + 60},
                "secret-secret-secret-secret-secret",
                algorithm="HS256",
            ),
            "garbage": "not-a-jwt",
        }
        for name, tok in cases.items():
            with self.subTest(name):
                self.assertEqual(self.status(tok), 401)

    def test_missing_finance_group_is_forbidden(self):
        self.assertEqual(self.status(token(groups=["engineering"])), 403)

    def test_tenant_comes_from_issuer_claim(self):
        body = self.client.post(
            "/v1/ask", json={"question": "FY2025 revenue"}, headers=bearer(token(tenant="other"))
        ).json()
        self.assertIn("999,000,000", body["answer"])


if __name__ == "__main__":
    unittest.main()

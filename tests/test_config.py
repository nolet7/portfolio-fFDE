import unittest

from app.config import ConfigError, Settings

TOKEN = "t" * 20


class ConfigTests(unittest.TestCase):
    def assertRejected(self, env, message):
        with self.assertRaises(ConfigError) as ctx:
            Settings.from_env(env)
        self.assertIn(message, str(ctx.exception))

    def test_defaults_to_prod_and_requires_auth_mode(self):
        self.assertRejected({}, "AUTH_MODE must be set")

    def test_demo_mode_blocked_in_prod(self):
        self.assertRejected({"AUTH_MODE": "demo", "DEMO_ANALYST_TOKEN": TOKEN}, "not allowed when APP_ENV=prod")

    def test_demo_tokens_required_and_long_enough(self):
        self.assertRejected({"APP_ENV": "dev", "AUTH_MODE": "demo"}, "requires at least one")
        self.assertRejected({"APP_ENV": "dev", "AUTH_MODE": "demo", "DEMO_ANALYST_TOKEN": "short"}, "at least 16")
        settings = Settings.from_env({"APP_ENV": "dev", "AUTH_MODE": "demo", "DEMO_ANALYST_TOKEN": TOKEN})
        self.assertEqual(settings.demo_tokens[TOKEN], ("analyst", "northstar"))

    def test_oidc_requirements(self):
        self.assertRejected({"AUTH_MODE": "oidc"}, "OIDC_JWKS_URL is required")
        base = {"AUTH_MODE": "oidc", "OIDC_JWKS_URL": "http://idp/keys", "OIDC_ISSUER": "i", "OIDC_AUDIENCE": "a"}
        self.assertRejected(base, "must use https")
        self.assertRejected(base | {"OIDC_JWKS_URL": "https://idp/keys", "OIDC_ALGORITHMS": "HS256"}, "asymmetric")
        ok = Settings.from_env(base | {"OIDC_JWKS_URL": "https://idp/keys"})
        self.assertEqual(ok.env, "prod")

    def test_model_endpoint_rules(self):
        base = {"AUTH_MODE": "oidc", "OIDC_JWKS_URL": "https://idp/keys", "OIDC_ISSUER": "i", "OIDC_AUDIENCE": "a"}
        self.assertRejected(base | {"OLLAMA_URL": "http://ollama.internal:11434"}, "must use https in prod")
        self.assertRejected(base | {"OLLAMA_URL": "ftp://x"}, "http(s) URL")
        self.assertEqual(
            Settings.from_env(base | {"OLLAMA_URL": "http://localhost:11434/"}).ollama_url, "http://localhost:11434"
        )

    def test_numeric_bounds(self):
        base = {"APP_ENV": "dev", "AUTH_MODE": "demo", "DEMO_ANALYST_TOKEN": TOKEN}
        self.assertRejected(base | {"RATE_LIMIT_PER_MINUTE": "abc"}, "must be an integer")
        self.assertRejected(base | {"RATE_LIMIT_PER_MINUTE": "0"}, "between 1 and 10000")
        self.assertRejected(base | {"MAX_BODY_BYTES": "10"}, "MAX_BODY_BYTES")
        self.assertRejected(base | {"OLLAMA_TIMEOUT_SECONDS": "x"}, "must be a number")
        self.assertRejected(base | {"LOG_LEVEL": "LOUD"}, "LOG_LEVEL")
        self.assertRejected(base | {"APP_ENV": "staging"}, "APP_ENV")


if __name__ == "__main__":
    unittest.main()

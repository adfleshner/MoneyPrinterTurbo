"""Tests for API exposure policy: bind guard, Host allow-list, docs toggle."""

import runpy
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.config import config
from app.security.network import (
    ALLOW_UNAUTHENTICATED_ENV,
    DEFAULT_ALLOWED_HOSTS,
    UnsafeBindError,
    check_bind_safety,
    is_loopback_host,
    is_truthy,
    parse_allowed_hosts,
)

ROOT_DIR = Path(__file__).resolve().parents[2]


class LoopbackTest(unittest.TestCase):
    def test_loopback_hosts(self):
        for host in ("127.0.0.1", "127.8.8.8", "localhost", "LOCALHOST", "::1", "[::1]"):
            with self.subTest(host=host):
                self.assertTrue(is_loopback_host(host))

    def test_exposed_hosts(self):
        for host in ("0.0.0.0", "::", "192.168.1.20", "homeserver.lan", "", None):
            with self.subTest(host=host):
                self.assertFalse(is_loopback_host(host))


class BindGuardTest(unittest.TestCase):
    def test_loopback_without_key_is_allowed(self):
        check_bind_safety("127.0.0.1", "", {})

    def test_exposed_without_key_is_refused(self):
        with self.assertRaises(UnsafeBindError) as ctx:
            check_bind_safety("0.0.0.0", "", {})
        self.assertIn("api_key", str(ctx.exception))

    def test_whitespace_or_non_string_key_counts_as_missing(self):
        for key in ("   ", None, 12345, ["k"]):
            with self.subTest(key=key), self.assertRaises(UnsafeBindError):
                check_bind_safety("0.0.0.0", key, {})

    def test_exposed_with_key_is_allowed(self):
        check_bind_safety("0.0.0.0", "a-long-random-key", {})

    def test_explicit_override(self):
        check_bind_safety("0.0.0.0", "", {ALLOW_UNAUTHENTICATED_ENV: "1"})
        with self.assertRaises(UnsafeBindError):
            check_bind_safety("0.0.0.0", "", {ALLOW_UNAUTHENTICATED_ENV: "0"})

    def test_main_exits_before_starting_uvicorn(self):
        with (
            patch.object(config, "listen_host", "0.0.0.0"),
            patch.dict(config.app, {"api_key": ""}),
            patch.dict("os.environ", {}, clear=False) as environ,
            patch("uvicorn.run") as run_server,
        ):
            environ.pop(ALLOW_UNAUTHENTICATED_ENV, None)
            with self.assertRaises(SystemExit) as ctx:
                runpy.run_path(str(ROOT_DIR / "main.py"), run_name="__main__")
        self.assertEqual(ctx.exception.code, 2)
        run_server.assert_not_called()


class AllowedHostsTest(unittest.TestCase):
    def test_default_is_localhost_only(self):
        for raw in (None, "", [], " , "):
            with self.subTest(raw=raw):
                self.assertEqual(parse_allowed_hosts(raw), list(DEFAULT_ALLOWED_HOSTS))

    def test_comma_string_and_list(self):
        self.assertEqual(parse_allowed_hosts("API, localhost,api"), ["api", "localhost"])
        self.assertEqual(parse_allowed_hosts(["a", "b"]), ["a", "b"])
        self.assertEqual(parse_allowed_hosts("*"), ["*"])

    def test_rejects_other_types(self):
        with self.assertRaises(ValueError):
            parse_allowed_hosts(42)

    def test_truthy(self):
        self.assertTrue(is_truthy(True))
        self.assertTrue(is_truthy("Yes"))
        self.assertFalse(is_truthy("false"))
        self.assertFalse(is_truthy(None))


class AsgiHardeningTest(unittest.TestCase):
    def test_trusted_host_middleware_is_installed(self):
        from app import asgi

        classes = [m.cls for m in asgi.app.user_middleware]
        self.assertIn(TrustedHostMiddleware, classes)

    def test_unknown_host_header_is_rejected(self):
        from app import asgi

        client = TestClient(asgi.app)
        self.assertEqual(client.get("/ping").status_code, 200)
        rebinding = client.get("/ping", headers={"host": "evil.example"})
        self.assertEqual(rebinding.status_code, 400)

    def test_docs_hidden_unless_enabled(self):
        from app import asgi

        with patch.dict(config.app, {"enable_api_docs": False}):
            hidden = asgi.get_application()
        with patch.dict(config.app, {"enable_api_docs": "true"}):
            shown = asgi.get_application()
        self.assertIsNone(hidden.docs_url)
        self.assertIsNone(hidden.openapi_url)
        self.assertEqual(shown.docs_url, "/docs")


class VersionCheckToggleTest(unittest.TestCase):
    def test_disabled_check_makes_no_request(self):
        from app.services import version_checker

        with patch.object(version_checker._ASYNC_UPDATE_CHECKER, "poll") as poll:
            snapshot = version_checker.poll_available_update("1.0.0", enabled=False)
        poll.assert_not_called()
        self.assertTrue(snapshot.complete)
        self.assertIsNone(snapshot.available_version)


class WebuiEditableFieldsTest(unittest.TestCase):
    def test_executable_paths_are_not_webui_editable(self):
        from app.models.llm_provider import LLM_PROVIDER_REGISTRY

        for provider in LLM_PROVIDER_REGISTRY:
            for field in provider.extra_fields:
                if field.config_suffix.endswith("path"):
                    with self.subTest(provider=provider.provider_id, field=field.config_suffix):
                        self.assertFalse(field.webui_editable)


if __name__ == "__main__":
    unittest.main()

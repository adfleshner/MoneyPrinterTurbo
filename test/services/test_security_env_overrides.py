"""Tests for MPT__ environment overrides (app/security/env_overrides.py)."""

import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import toml

from app.config import config
from app.security.env_overrides import (
    EnvOverrideError,
    EnvOverrides,
    apply_overrides,
    parse_env_overrides,
    restore_persisted_values,
)

SECTIONS = frozenset({"app", "azure", "minimax_tts"})


class ParseEnvOverridesTest(unittest.TestCase):
    def test_ignores_unrelated_variables(self):
        result = parse_env_overrides({"PATH": "/bin", "MPT_HOME": "/data"}, SECTIONS)
        self.assertFalse(result)
        self.assertEqual(result.values, {})

    def test_top_level_and_section_keys_are_lowercased(self):
        result = parse_env_overrides(
            {
                "MPT__LOG_LEVEL": "INFO",
                "MPT__APP__API_KEY": "k1",
                "mpt__minimax_tts__API_KEY": "k2",
            },
            SECTIONS,
        )
        self.assertEqual(
            result.values,
            {"": {"log_level": "INFO"}, "app": {"api_key": "k1"}, "minimax_tts": {"api_key": "k2"}},
        )
        self.assertEqual(result.keys_for("app"), frozenset({"api_key"}))

    def test_file_variant_reads_and_strips_trailing_newline(self):
        with tempfile.TemporaryDirectory() as tmp:
            secret = Path(tmp) / "api_key"
            secret.write_text("s3cret\n", encoding="utf-8")
            result = parse_env_overrides({"MPT__APP__API_KEY_FILE": str(secret)}, SECTIONS)
        self.assertEqual(result.values, {"app": {"api_key": "s3cret"}})

    def test_unreadable_file_fails_without_leaking_contents(self):
        def failing_reader(path):
            raise PermissionError(13, "Permission denied")

        with self.assertRaises(EnvOverrideError) as ctx:
            parse_env_overrides(
                {"MPT__APP__API_KEY_FILE": "/run/secrets/x"}, SECTIONS, read_file=failing_reader
            )
        self.assertIn("/run/secrets/x", str(ctx.exception))
        self.assertIn("Permission denied", str(ctx.exception))

    def test_unknown_section_is_rejected(self):
        with self.assertRaises(EnvOverrideError):
            parse_env_overrides({"MPT__APPP__API_KEY": "x"}, SECTIONS)

    def test_too_many_parts_is_rejected(self):
        with self.assertRaises(EnvOverrideError):
            parse_env_overrides({"MPT__APP__X__Y": "x"}, SECTIONS)

    def test_empty_key_is_rejected(self):
        with self.assertRaises(EnvOverrideError):
            parse_env_overrides({"MPT__APP__": "x"}, SECTIONS)

    def test_empty_value_is_kept(self):
        # An explicitly empty env var deliberately blanks a file value.
        result = parse_env_overrides({"MPT__APP__API_KEY": ""}, SECTIONS)
        self.assertEqual(result.values, {"app": {"api_key": ""}})


class ApplyAndRestoreTest(unittest.TestCase):
    def setUp(self):
        self.overrides = EnvOverrides(
            {"": {"log_level": "INFO"}, "app": {"api_key": "env-key", "only_env": "e"}}
        )

    def test_apply_writes_into_live_dicts(self):
        top = {"log_level": "DEBUG"}
        sections = {"app": {"api_key": "file-key"}}
        apply_overrides(sections, top, self.overrides)
        self.assertEqual(top["log_level"], "INFO")
        self.assertEqual(sections["app"], {"api_key": "env-key", "only_env": "e"})

    def test_restore_puts_back_file_values_and_drops_env_only_keys(self):
        file_snapshot = {"log_level": "DEBUG", "app": {"api_key": "file-key", "other": 1}}
        to_save = {
            "log_level": "INFO",
            "app": {"api_key": "env-key", "only_env": "e", "other": 2},
        }
        original = copy.deepcopy(to_save)
        result = restore_persisted_values(to_save, file_snapshot, self.overrides)
        self.assertEqual(
            result, {"log_level": "DEBUG", "app": {"api_key": "file-key", "other": 2}}
        )
        self.assertEqual(to_save, original, "input must not be mutated")

    def test_restore_tolerates_missing_section(self):
        result = restore_persisted_values({"log_level": "INFO"}, {}, self.overrides)
        self.assertEqual(result, {})


class SaveConfigDoesNotPersistEnvSecretsTest(unittest.TestCase):
    """Integration: config.save_config must keep env secrets off disk."""

    def test_env_secret_never_written_to_config_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            config_path = Path(tmp) / "config.toml"
            config_path.write_text('[app]\napi_key = "file-key"\n', encoding="utf-8")
            overrides = EnvOverrides({"app": {"api_key": "env-only-secret"}})
            with (
                patch.object(config, "config_file", str(config_path)),
                patch.object(config, "root_dir", tmp),
                patch.object(config, "_file_snapshot", {"app": {"api_key": "file-key"}}),
                patch.object(config, "_env_overrides_loaded", overrides),
                patch.dict(config.app, {"api_key": "env-only-secret", "new_setting": "v"}),
                patch.dict(config._cfg, {}, clear=False),
            ):
                config.save_config()
                raw = config_path.read_text(encoding="utf-8")
                saved = toml.loads(raw)

        self.assertNotIn("env-only-secret", raw)
        self.assertEqual(saved["app"]["api_key"], "file-key")
        self.assertEqual(saved["app"]["new_setting"], "v")
        # The live value used by the running process is untouched.
        self.assertNotEqual(config.app.get("api_key"), "file-key")


if __name__ == "__main__":
    unittest.main()

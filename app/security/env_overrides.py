"""Read configuration overrides (mainly secrets) from environment variables.

Why: secrets in a bind-mounted ``config.toml`` end up in backups, are readable
by anything that can read the file, and get written back by the WebUI. Docker
users usually prefer ``environment:`` / Docker secrets. This module lets any
config key come from the environment instead, without persisting it.

Naming convention (double underscores separate the parts unambiguously, since
section and key names themselves contain single underscores)::

    MPT__<KEY>                  -> top-level key, e.g. MPT__LOG_LEVEL
    MPT__<SECTION>__<KEY>       -> [section] key, e.g. MPT__APP__API_KEY
    MPT__<SECTION>__<KEY>_FILE  -> value read from that file (Docker secrets),
                                   e.g. MPT__APP__API_KEY_FILE=/run/secrets/mpt_api_key

Names are case-insensitive and lowered. Values are always strings: this is
meant for secrets, URLs, host lists and model names, not numbers or booleans.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

ENV_PREFIX = "MPT__"
FILE_SUFFIX = "_FILE"
TOP_LEVEL = ""


class EnvOverrideError(ValueError):
    """Raised when an override variable is malformed or its file is unreadable."""


@dataclass(frozen=True)
class EnvOverrides:
    """Parsed overrides, keyed by section (``""`` for top-level) then key."""

    values: dict[str, dict[str, str]] = field(default_factory=dict)

    def keys_for(self, section: str) -> frozenset[str]:
        """Keys overridden in ``section`` (used to avoid persisting them)."""
        return frozenset(self.values.get(section, {}))

    def __bool__(self) -> bool:
        return any(self.values.values())


def _read_file(path: str) -> str:
    with open(path, encoding="utf-8") as handle:
        # Docker secret files conventionally end with a newline.
        return handle.read().strip()


def parse_env_overrides(
    environ: Mapping[str, str],
    known_sections: frozenset[str],
    read_file: Callable[[str], str] = _read_file,
) -> EnvOverrides:
    """Collect ``MPT__`` variables into per-section overrides.

    Args:
        environ: The environment (injected for tests).
        known_sections: Section names that exist in config. A two-part name
            whose first part is not a known section is rejected instead of
            silently creating a junk section, which is the usual typo.
        read_file: File reader for ``_FILE`` variables (injected for tests).

    Raises:
        EnvOverrideError: malformed name, unknown section, empty key, or an
            unreadable ``_FILE`` path. Failing loudly at startup beats running
            with a secret silently missing.
    """
    values: dict[str, dict[str, str]] = {}
    for name, raw_value in environ.items():
        if not name.upper().startswith(ENV_PREFIX):
            continue
        body = name[len(ENV_PREFIX) :]
        from_file = body.upper().endswith(FILE_SUFFIX)
        if from_file:
            body = body[: -len(FILE_SUFFIX)]
        parts = body.lower().split("__")
        if len(parts) == 1:
            section, key = TOP_LEVEL, parts[0]
        elif len(parts) == 2:
            section, key = parts
            if section not in known_sections:
                raise EnvOverrideError(
                    f"{name}: unknown config section '{section}'"
                )
        else:
            raise EnvOverrideError(f"{name}: expected MPT__<SECTION>__<KEY>")
        if not key:
            raise EnvOverrideError(f"{name}: empty key name")

        if from_file:
            try:
                value = read_file(raw_value)
            except OSError as exc:
                # Never echo file contents; the path is not secret.
                raise EnvOverrideError(
                    f"{name}: cannot read secret file {raw_value!r}: {exc.strerror}"
                ) from exc
        else:
            value = raw_value
        values.setdefault(section, {})[key] = value
    return EnvOverrides(values)


def apply_overrides(
    sections: Mapping[str, dict], top_level: dict, overrides: EnvOverrides
) -> None:
    """Write overrides into the live config dicts (mutates in place)."""
    for section, entries in overrides.values.items():
        target = top_level if section == TOP_LEVEL else sections[section]
        for key, value in entries.items():
            target[key] = value


def restore_persisted_values(
    to_save: dict, file_snapshot: Mapping, overrides: EnvOverrides
) -> dict:
    """Swap env-provided values back to what the file had before saving.

    ``save_config`` serializes the live dicts. Without this, the first WebUI
    save would copy every env secret into ``config.toml`` on disk, defeating
    the point of keeping it in the environment. A key that only exists in the
    environment is omitted; a key that was also in the file keeps the file's
    value. Returns a new dict; inputs are not mutated.
    """
    result = {
        name: (dict(value) if isinstance(value, dict) else value)
        for name, value in to_save.items()
    }
    for section, entries in overrides.values.items():
        if section == TOP_LEVEL:
            target, original = result, file_snapshot
        else:
            target = result.get(section)
            original = file_snapshot.get(section, {})
            if not isinstance(target, dict):
                continue
        for key in entries:
            if isinstance(original, Mapping) and key in original:
                target[key] = original[key]
            else:
                target.pop(key, None)
    return result

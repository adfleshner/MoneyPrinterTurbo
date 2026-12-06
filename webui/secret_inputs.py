"""Keep stored secrets on the server: masked password inputs for the WebUI.

Why this exists
---------------
Streamlit sends a widget's initial value to the browser. Upstream renders every
API key with ``st.text_input(..., value=<stored key>, type="password")``, so the
real key is delivered to anyone who can open the page; ``type="password"`` only
hides it visually. See ``docs/adr/0001-webui-secret-masking.md``.

How it works
------------
:func:`install_masked_password_inputs` wraps ``DeltaGenerator.text_input`` once
per process. For ``type="password"`` calls the wrapper:

1. Reads the stored secret from ``st.session_state[key]`` (the page may have
   pre-seeded it, or it holds what the user just typed) or from ``value``.
2. Blanks ``st.session_state[key]`` and renders the widget with an empty value,
   so the browser never receives the stored secret. A placeholder says that a
   value is saved.
3. Returns the stored secret, so page code that uses the return value
   (``_set_runtime_config(..., value)``) never wipes a saved key just because
   the field is displayed empty.

The widget keeps its original key, and Streamlit runs ``on_change`` before the
next script run, so existing save handlers that read
``st.session_state[key]`` still see the newly typed value. After the save the
field shows the "saved" placeholder again.

Patching at the widget layer (rather than editing ~26 call sites) means new
password fields added upstream are covered automatically and upstream merges
stay small.

Because the field is always displayed empty, typing cannot express "delete
this key". When a value is saved, the wrapper therefore renders a small "Clear"
button under the field. It blanks ``st.session_state[key]`` and calls the
page's ``on_change`` handler, exactly as if the user had erased the old value.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable, MutableMapping
from typing import Any

_PATCH_MARKER = "_mpt_masked_password_inputs"


def resolve_secret_value(typed: Any, stored: Any) -> str:
    """Pick the effective secret: what the user typed wins, else the stored one.

    Pure helper so the precedence rule is unit-testable without Streamlit.
    """
    typed_text = "" if typed is None else str(typed)
    if typed_text:
        return typed_text
    return "" if stored is None else str(stored)


def read_stored_secret(
    session_state: MutableMapping[str, Any], key: Any, value: Any
) -> str:
    """Return the secret the page wanted to show, without rendering it.

    A non-empty ``st.session_state[key]`` wins: it is either a value the page
    seeded (shared tokens, env-var fallbacks) or what the user typed on the
    previous run. Otherwise the ``value`` argument is the stored secret.
    """
    current = session_state.get(key) if key is not None else None
    return resolve_secret_value(current, value)


def clear_button_key(key: Any) -> str:
    """Widget key of the "Clear" button rendered under a saved secret."""
    return f"{key}__mpt_clear"


def clear_flag_key(key: Any) -> str:
    """Session key marking that the user cleared ``key`` on this run."""
    return f"{key}__mpt_cleared"


def install_masked_password_inputs(
    saved_placeholder: Callable[[], str],
    clear_label: Callable[[], str] = lambda: "Clear",
    *,
    delta_generator_cls: type | None = None,
    streamlit_module: Any = None,
) -> bool:
    """Patch ``text_input`` so password fields never send stored secrets.

    Args:
        saved_placeholder: Returns the (translated) placeholder shown when a
            secret is already saved. A callable so the active UI language is
            read at render time.
        clear_label: Returns the (translated) label of the "Clear" button.
        delta_generator_cls: Injection point for tests; defaults to
            ``streamlit.delta_generator.DeltaGenerator``.
        streamlit_module: Injection point for tests; defaults to ``streamlit``.

    Returns:
        ``True`` if the patch was installed now, ``False`` if already active.
        Streamlit re-executes the page script on every interaction, so this is
        idempotent.
    """
    if streamlit_module is None:
        import streamlit as streamlit_module  # noqa: PLC0415
    if delta_generator_cls is None:
        from streamlit.delta_generator import DeltaGenerator  # noqa: PLC0415

        delta_generator_cls = DeltaGenerator

    original = delta_generator_cls.text_input
    if getattr(original, _PATCH_MARKER, False):
        return False

    signature = inspect.signature(original)

    def masked_text_input(self, *args, **kwargs):
        bound = signature.bind(self, *args, **kwargs)
        bound.apply_defaults()
        params = dict(bound.arguments)
        if params.get("type") != "password":
            return original(self, *args, **kwargs)

        session_state = streamlit_module.session_state
        key = params.get("key")
        if key is not None and session_state.pop(clear_flag_key(key), False):
            # The user pressed "Clear" on the previous run: the secret is gone
            # even if the page still passes the old value= this run.
            stored = ""
        else:
            stored = read_stored_secret(session_state, key, params.get("value"))
        if key is not None and session_state.get(key):
            # Allowed because the widget for this key has not been created in
            # this run yet; Streamlit then pushes the empty value to the browser.
            session_state[key] = ""

        params["value"] = ""
        if stored:
            params["placeholder"] = saved_placeholder()

        call_self = params.pop("self")
        typed = original(call_self, **params)

        if stored and key is not None and not params.get("disabled"):
            _render_clear_button(call_self, key, params, session_state)
        return resolve_secret_value(typed, stored)

    def _render_clear_button(container, key, params, session_state):
        user_callback = params.get("on_change")
        callback_args = params.get("args") or ()
        callback_kwargs = params.get("kwargs") or {}

        def _clear():
            session_state[key] = ""
            session_state[clear_flag_key(key)] = True
            if callable(user_callback):
                user_callback(*callback_args, **callback_kwargs)

        try:
            container.button(
                clear_label(),
                key=clear_button_key(key),
                on_click=_clear,
                type="tertiary",
                icon=":material/close:",
            )
        except streamlit_module.errors.StreamlitAPIException:
            # Plain buttons are not allowed inside st.form; the field still
            # works, only the shortcut to clear it is unavailable there.
            pass

    setattr(masked_text_input, _PATCH_MARKER, True)
    masked_text_input.__wrapped__ = original
    masked_text_input.__doc__ = original.__doc__
    delta_generator_cls.text_input = masked_text_input

    # ``st.text_input`` is a method bound at import time to the main
    # DeltaGenerator, so patching the class alone would not affect it.
    main_dg = getattr(streamlit_module.text_input, "__self__", None)
    if main_dg is not None:
        streamlit_module.text_input = masked_text_input.__get__(main_dg)
    return True

# ADR 0001: Mask WebUI secrets at the widget layer

Date: 2026-12-06. Status: accepted.

## Context

Upstream renders about 26 API-key fields as
`st.text_input(value=<stored key>, type="password")`. Streamlit sends the
initial value to the browser, so every saved key reaches anyone who can open the
page. `type="password"` only hides it visually. Upstream also offered a
one-click export of all keys. The WebUI has no login of its own.

The fork wants to keep merging upstream, which adds new providers (and new
password fields) almost weekly.

## Decision

1. Wrap `DeltaGenerator.text_input` once per process
   (`webui/secret_inputs.py`). For `type="password"` it reads the stored value,
   blanks `st.session_state[key]`, renders the field empty with a "Saved
   (hidden)" placeholder, and returns the stored value to the page code.
   Widget keys and `on_change` handlers are unchanged.
2. When a value is saved, render a "Clear saved key" button under the field
   that blanks the session value and calls the page's `on_change`, because an
   always-empty field can't express deletion.
3. Remove key export/import from the UI (helpers kept to ease merges).
4. Mark executable-path provider fields `webui_editable=False`.

## Alternatives considered

- **Edit each call site.** Explicit, but about 26 edits in a 10k-line upstream
  file. Every merge would conflict, and new upstream fields would leak again
  by default.
- **Only rely on the auth proxy.** Necessary, but defence in depth matters:
  browser caches, extensions and screen sharing all see a prefilled field.
- **Read-only settings in the WebUI.** Safest, but removes the main way the
  app is configured.

## Tradeoffs

- Monkeypatching Streamlit is implicit. A Streamlit upgrade that changes the
  `text_input` signature could break it. `test_webui_secret_inputs.py` checks
  the serialized widget payload, so a regression shows up as a test failure.
- Upstream tests that asserted `widget.value == <secret>` were changed to
  assert the masked state (`test/services/masked_secret.py`).
- After saving, the field goes back to empty with the "saved" placeholder, so
  you can't see which key is stored. That is intended.
- It does not stop a WebUI user from repointing a provider's base URL. See the
  residual risks in `SECURITY.md`.

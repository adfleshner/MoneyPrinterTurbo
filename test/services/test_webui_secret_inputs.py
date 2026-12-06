"""Tests that stored secrets are never sent to the browser (webui/secret_inputs.py)."""

import unittest

import streamlit as st
from streamlit.delta_generator import DeltaGenerator
from streamlit.testing.v1 import AppTest

from webui.secret_inputs import (
    clear_button_key,
    read_stored_secret,
    resolve_secret_value,
)

SECRET = "sk-live-DO-NOT-LEAK-1234567890"

APP_SCRIPT = f"""
import streamlit as st
from webui.secret_inputs import install_masked_password_inputs

install_masked_password_inputs(lambda: "saved-placeholder")
saved = st.session_state.setdefault("saved", [])

def on_save():
    saved.append(st.session_state["api_key_input"])

returned = st.text_input(
    "API Key", value="{SECRET}", type="password",
    key="api_key_input", on_change=on_save,
)
st.session_state["returned"] = returned

# Seeded through session state instead of value=, like the shared useapi token.
st.session_state["seeded_input"] = "seeded-{SECRET}"
seeded = st.sidebar.text_input("Seeded", type="password", key="seeded_input")
st.session_state["seeded_returned"] = seeded

plain = st.text_input("Model", value="llama3", key="model_input")
"""


class PureHelpersTest(unittest.TestCase):
    def test_typed_value_wins(self):
        self.assertEqual(resolve_secret_value("new", "old"), "new")

    def test_empty_typed_falls_back_to_stored(self):
        self.assertEqual(resolve_secret_value("", "old"), "old")
        self.assertEqual(resolve_secret_value(None, None), "")

    def test_stored_secret_prefers_non_empty_session_state(self):
        self.assertEqual(read_stored_secret({"k": "state"}, "k", "value"), "state")
        self.assertEqual(read_stored_secret({"k": ""}, "k", "value"), "value")
        self.assertEqual(read_stored_secret({}, "k", "value"), "value")
        self.assertEqual(read_stored_secret({}, None, None), "")


class MaskedInputAppTest(unittest.TestCase):
    def setUp(self):
        self._dg_text_input = DeltaGenerator.text_input
        self._st_text_input = st.text_input
        # Earlier WebUI tests may have installed the patch process-wide with
        # Main.py's translator; start every test from stock Streamlit.
        original = DeltaGenerator.text_input
        while hasattr(original, "__wrapped__"):
            original = original.__wrapped__
        DeltaGenerator.text_input = original
        st.text_input = original.__get__(self._st_text_input.__self__)

    def tearDown(self):
        # The patch is process-wide; undo it so other tests see stock Streamlit.
        DeltaGenerator.text_input = self._dg_text_input
        st.text_input = self._st_text_input

    def _run(self):
        app = AppTest.from_string(APP_SCRIPT, default_timeout=30)
        app.run()
        self.assertFalse(app.exception, app.exception)
        return app

    def _browser_payload(self, app):
        return b"".join(w.proto.SerializeToString() for w in app.text_input)

    def test_secret_not_in_widget_payload(self):
        app = self._run()
        payload = self._browser_payload(app)
        self.assertNotIn(SECRET.encode(), payload)
        self.assertIn(b"saved-placeholder", payload)

    def test_page_still_receives_stored_secret(self):
        app = self._run()
        self.assertEqual(app.session_state["returned"], SECRET)
        self.assertEqual(app.session_state["seeded_returned"], f"seeded-{SECRET}")

    def test_non_password_inputs_untouched(self):
        app = self._run()
        model = app.text_input(key="model_input")
        self.assertEqual(model.value, "llama3")

    def test_typing_replaces_and_calls_original_callback(self):
        app = self._run()
        app.text_input(key="api_key_input").input("sk-new-key").run()
        self.assertFalse(app.exception, app.exception)
        self.assertEqual(app.session_state["saved"], ["sk-new-key"])
        self.assertEqual(app.session_state["returned"], "sk-new-key")
        # After saving, the field goes back to the masked placeholder.
        self.assertEqual(app.text_input(key="api_key_input").value, "")

    def test_seeded_secret_is_blanked_on_every_run(self):
        app = self._run()
        app.run()
        self.assertEqual(app.text_input(key="seeded_input").value, "")
        self.assertNotIn(SECRET.encode(), self._browser_payload(app))

    def test_clear_button_erases_saved_secret(self):
        app = self._run()
        app.button(key=clear_button_key("api_key_input")).click().run()
        self.assertFalse(app.exception, app.exception)
        self.assertEqual(app.session_state["saved"], [""])
        # The page still passes the old value= on this run; the clear wins.
        self.assertEqual(app.session_state["returned"], "")

    def test_no_clear_button_without_saved_value(self):
        app = AppTest.from_string(
            "import streamlit as st\n"
            "from webui.secret_inputs import install_masked_password_inputs\n"
            "install_masked_password_inputs(lambda: 'p')\n"
            "st.text_input('k', type='password', key='empty_input')\n"
        )
        app.run()
        self.assertEqual(len(app.button), 0)
        self.assertEqual(app.text_input(key="empty_input").placeholder, "")

    def test_install_is_idempotent(self):
        from webui.secret_inputs import install_masked_password_inputs

        self.assertTrue(install_masked_password_inputs(lambda: "x"))
        self.assertFalse(install_masked_password_inputs(lambda: "x"))


if __name__ == "__main__":
    unittest.main()

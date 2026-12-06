"""Shared assertion for WebUI password fields in this fork.

Stored secrets are never sent to the browser (webui/secret_inputs.py), so a
saved key shows as an empty field with a "saved" placeholder. Upstream tests
that asserted ``widget.value == <secret>`` were asserting the leak; they now
check the masked state here and the stored value in config separately.
"""

SAVED_PLACEHOLDER = "Saved (hidden). Type to replace."


def assert_masked_saved(widget):
    """The field holds a saved secret but exposes none of it to the browser."""
    assert widget.value == ""
    assert widget.placeholder == SAVED_PLACEHOLDER

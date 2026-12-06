"""Test-wide environment for the fork's hardening defaults.

The fork rejects unexpected Host headers and hides /docs by default
(see SECURITY.md). Starlette's TestClient sends ``Host: testserver`` and some
upstream tests exercise /docs, so the suite opts back in through the same
``MPT__`` environment overrides a deployment would use. These must be set
before ``app.config`` is first imported, which is why they live here.

The defaults themselves are covered in ``test/services/test_security_*.py``.
"""

import os

os.environ.setdefault("MPT__APP__ALLOWED_HOSTS", "testserver,localhost,127.0.0.1")
os.environ.setdefault("MPT__APP__ENABLE_API_DOCS", "true")

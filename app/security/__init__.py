"""Fork-local hardening helpers (env secrets, host checks, bind guard).

Kept in its own package so upstream merges rarely touch these files. Every
function here is pure or takes its inputs explicitly so it can be unit tested
without the global ``app.config`` module. See ``SECURITY.md``.
"""

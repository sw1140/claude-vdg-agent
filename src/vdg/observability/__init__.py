"""Observability — structured logging and audit (NFR-008, SEC-004).

Modules
-------
- ``logger`` — structlog-based JSON logger. One configuration entry point.
- ``audit``  — security audit log: caller, timestamp, seed, row count.

All modules in VDG should import the logger from here rather than configuring
their own. Centralizing the config keeps log schema consistent across the app.
"""

"""Preview service (FR-009, UX-002).

Generates a small (default 20-row) sample BEFORE committing to a full run so
users can catch spec errors early. The preview is the default flow — full
generation always passes through this gate unless ``--no-preview`` is set.
"""

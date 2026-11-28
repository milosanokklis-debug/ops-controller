"""`opsctl update`: one pass that brings this device up to date (no model). See docs/update.md."""

REPO_RESULTS = ("updated", "current", "skipped_dirty", "skipped_branch", "rolled_back", "failed")
STATUSES = ("ok", "partial", "failed", "skipped")
TRIGGERS = ("manual", "timer", "command")

# Status (2026-12-15)

- Day 1 (literature check) was done in an earlier container that was lost; `docs/related_work.md` still needs rebuilding.
- Day 2 in progress: downloading mini-SWE-agent trajectories + eval reports (`scripts/download.py`).
- Known data gaps: v0.0.0 runs store trajectories as `.traj` (now handled); some submissions lack per-task `report.json` labels (to resolve).
- Next: parse runs into a common table, build waste detectors (repeated commands, edit-revert cycles, repeated errors, idle exploration), measure waste and its cost, then the same-task failure test.

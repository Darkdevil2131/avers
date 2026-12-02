CREATE TABLE IF NOT EXISTS evidence_only_runs (
    run_id TEXT PRIMARY KEY REFERENCES runs(id)
);
CREATE TRIGGER IF NOT EXISTS evidence_mode_immutable_update BEFORE UPDATE ON evidence_only_runs
 BEGIN SELECT RAISE(ABORT, 'run modes are immutable'); END;
CREATE TRIGGER IF NOT EXISTS evidence_mode_immutable_delete BEFORE DELETE ON evidence_only_runs
 BEGIN SELECT RAISE(ABORT, 'run modes are immutable'); END;
INSERT OR IGNORE INTO schema_versions VALUES(9);

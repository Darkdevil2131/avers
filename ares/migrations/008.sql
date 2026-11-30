CREATE TABLE IF NOT EXISTS run_crossref (
    run_id TEXT PRIMARY KEY REFERENCES runs(id)
);
INSERT OR IGNORE INTO schema_versions VALUES(8);

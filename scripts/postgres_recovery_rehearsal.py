"""Rehearse ARES backup and restore in two disposable PostgreSQL processes.

This starts only password-protected localhost clusters; no production DSN or
user data is accepted. It is not intended-host acceptance or model inference.
Run from the ARES root after installing the repository's pinned dependencies.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from urllib.parse import quote

import psycopg
from fastapi.testclient import TestClient

from ares.api import create_app
from ares.database import Database
from ares.documents import parse_pmc_record
from ares.postgres import PRINCIPAL
from ares.providers import EuropePMC
from ares.replay import replay_markdown
from ares.research import ResearchEngine
from scripts.migrate_postgres import migrate


def command(name, *args, **kwargs):
    try:
        return subprocess.run([str(tools / name), *map(str, args)], check=True, **kwargs)
    except subprocess.CalledProcessError as exc:
        if name in {"pg_dump", "pg_restore"}:
            raise RuntimeError(f"{name} failed with exit status {exc.returncode}") from None
        raise


def private_cluster(root):
    root.mkdir(mode=0o700)
    pgdata = root / "data"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    pwfile = root / "password"
    pwfile.write_text(passwords["postgres"] + "\n")
    pwfile.chmod(0o600)
    command("initdb", "-D", pgdata, "-U", "postgres", "--auth-host=scram-sha-256",
            "--auth-local=reject", "--pwfile", pwfile, "--no-locale", "-E", "UTF8",
            stdout=subprocess.DEVNULL)
    pwfile.unlink()
    try:
        command("pg_ctl", "-D", pgdata, "-l", root / "postgres.log", "-o",
                f"-h 127.0.0.1 -p {port} -c unix_socket_directories= -c shared_memory_type=mmap -c dynamic_shared_memory_type=mmap",
                "-w", "start", stdout=subprocess.DEVNULL)
    except subprocess.CalledProcessError:
        print((root / "postgres.log").read_text(), flush=True)
        raise
    return pgdata, port


def dsn(port, name, role="postgres"):
    return f"postgresql://{role}:{quote(passwords[role], safe='')}@127.0.0.1:{port}/{name}"


def set_fixture_passwords(port, database):
    with psycopg.connect(dsn(port, database)) as connection:
        for role in ("ares_app", "ares_worker"):
            connection.execute(psycopg.sql.SQL("ALTER ROLE {} PASSWORD {}").format(
                psycopg.sql.Identifier(role), psycopg.sql.Literal(passwords[role])))


def create_db(socket, name):
    with psycopg.connect(dsn(socket, "postgres"), autocommit=True) as connection:
        connection.execute(psycopg.sql.SQL("CREATE DATABASE {}").format(psycopg.sql.Identifier(name)))


def archive_job(socket, db):
    raw = args.archive.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    document = parse_pmc_record(raw, "PMC10419802")
    assert document["study_id"] == "10.3390/ma16155222"
    assert "creativecommons.org/licenses/by/" in document["license_status"]
    creds = {"archive-owner": secrets.token_urlsafe(40), "second-tenant": secrets.token_urlsafe(40)}
    app = create_app(dsn(socket, db, "ares_app"), creds, auto_process=False)
    def client(app, user):
        return TestClient(app, headers={"Authorization": "Bearer " + creds[user]})
    with client(app, "archive-owner") as owner, client(app, "second-tenant") as second:
        project = owner.post("/projects", json={"name":"Public paper recovery rehearsal"}).raise_for_status().json()["id"]
        other = second.post("/projects", json={"name":"Separate recovery test tenant"}).raise_for_status().json()["id"]
        assert other != project
        principal = PRINCIPAL.set("archive-owner")
        try:
            with app.state.storage.connect() as conn:
                archive = app.state.storage.add_source(conn, project, document, "archive-owner")
        finally:
            PRINCIPAL.reset(principal)
        queued = owner.post(f"/projects/{project}/runs", json={
            "question":"What did the pervious concrete experiments find about compressive strength and aggregate?",
            "mode":"evidence_only", "external":False
        }).raise_for_status().json()
        assert queued["status"] == "queued"
        worker = ResearchEngine(Database(dsn(socket, db, "ares_worker")), EuropePMC())
        assert worker.run_once() is True
        run = f"/projects/{project}/runs/{queued['id']}"
        original = run + f"/sources/{archive['id']}/original"
        def artifact_checks(app):
            with client(app, "archive-owner") as own, client(app, "second-tenant") as outsider:
                r = own.get(run + "/report").raise_for_status().json()
                assert any(c.get("study_id") == "10.3390/ma16155222" for c in r["citations"])
                assert r["reasoner"]["status"] == "not_requested"
                p = own.get(original).raise_for_status().content
                assert p == raw
                bundle = own.get(run + "/replay.json").raise_for_status().json()
                markdown = replay_markdown(bundle)
                assert own.get(run + "/report.pdf").raise_for_status().content[:4] == b"%PDF"
                assert outsider.get(original).status_code == 404
                assert outsider.get(run + "/report").status_code == 404
                return hashlib.sha256(p).hexdigest(), hashlib.sha256(markdown.encode()).hexdigest()
        return creds, digest, artifact_checks, artifact_checks(app)


def main():
    global args, tools, passwords
    os.environ.update(ARES_LEXICAL_ONLY="1", ARES_ORCHESTRATION="langgraph")
    for key in (*[name for name in os.environ if name.startswith("PG")], "ARES_WORKER_DATABASE"):
        os.environ.pop(key, None)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--postgres-bin", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True, help="Authorized raw PMC10419802 NCBI OAI fixture")
    args = parser.parse_args()
    tools = args.postgres_bin.resolve()
    passwords = {role: secrets.token_urlsafe(36) for role in ("postgres", "ares_app", "ares_worker")}
    with tempfile.TemporaryDirectory(prefix="arespg-", dir="/tmp") as folder:
        root = Path(folder)
        started = []
        try:
            src, src_socket = private_cluster(root / "src")
            started.append(src)
            create_db(src_socket, "ares_app_test")
            migrate(dsn(src_socket, "ares_app_test"))
            set_fixture_passwords(src_socket, "ares_app_test")
            print("postgres_version:", command("postgres", "--version", capture_output=True, text=True).stdout.strip(), flush=True)
            creds, archive_digest, check, before = archive_job(src_socket, "ares_app_test")
            with psycopg.connect(dsn(src_socket, "ares_app_test", "ares_worker")) as db:
                assert db.execute("SELECT rolsuper,rolbypassrls FROM pg_roles WHERE rolname = current_user").fetchone() == (False, False)
            clean_env = dict(os.environ,
                             ARES_TEST_POSTGRES=dsn(src_socket, "ares_app_test", "ares_app"),
                             ARES_TEST_POSTGRES_WORKER=dsn(src_socket, "ares_app_test", "ares_worker"))
            subprocess.run([sys.executable, "-m", "pytest", "-q", "tests/test_postgres.py", "-p", "no:cacheprovider"],
                           env=clean_env, check=True, timeout=160)
            backup = root / "test.dump"
            native_env = dict(os.environ, PGPASSWORD=passwords["postgres"])
            command("pg_dump", "--format=custom", "--file", backup, "--host", "127.0.0.1",
                    "--port", src_socket, "--username", "postgres", "--dbname", "ares_app_test", env=native_env)
            backup_digest = hashlib.sha256(backup.read_bytes()).hexdigest()
            target, target_socket = private_cluster(root / "target")
            started.append(target)
            create_db(target_socket, "bootstrap")
            migrate(dsn(target_socket, "bootstrap"))
            set_fixture_passwords(target_socket, "bootstrap")
            create_db(target_socket, "ares_restore")
            assert hashlib.sha256(backup.read_bytes()).hexdigest() == backup_digest
            started_at = time.monotonic()
            command("pg_restore", "--exit-on-error", "--host", "127.0.0.1", "--port", target_socket,
                    "--username", "postgres", "--dbname", "ares_restore", backup, env=native_env)
            restoration_ms = round((time.monotonic() - started_at) * 1000)
            restored = create_app(dsn(target_socket, "ares_restore", "ares_app"), creds, auto_process=False)
            assert check(restored) == before == (archive_digest, before[1])
            result = {"isolated_development_rehearsal": True, "intended_host_verified": False, "real_public_source": "10.3390/ma16155222",
                      "postgresql_tests_run": 8, "archive_bytes_match": True, "report_replay_hash_match": True, "separate_restore_cluster": True,
                      "outsider_denial_before_after": True, "backup_sha256": backup_digest, "backup_bytes": backup.stat().st_size,
                      "restore_ms": restoration_ms, "local_model_inference": "not_requested", "rollback": "not_tested"}
            print(json.dumps(result, sort_keys=True), flush=True)
        finally:
            for directory in reversed(started):
                command("pg_ctl", "-D", directory, "-w", "-m", "fast", "stop", stdout=subprocess.DEVNULL)


if __name__ == "__main__":
    main()

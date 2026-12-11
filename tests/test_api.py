import json
import sqlite3
import pytest
from fastapi.testclient import TestClient
from ares.api import create_app
@pytest.fixture
def workspace(tmp_path):
    path = tmp_path / "ares.db"
    app = create_app(path, {"alice": "a" * 40, "bob": "b" * 40})
    return path, TestClient(app, headers={"Authorization": "Bearer " + "a" * 40}), TestClient(
        app, headers={"Authorization": "Bearer " + "b" * 40}
    )
def test_startup_fails_without_credentials(tmp_path):
    with pytest.raises(ValueError):
        create_app(tmp_path / "db", {})
    assert not (tmp_path / "db").exists()
def test_authentication_and_project_isolation(workspace):
    _, alice, bob = workspace
    assert TestClient(alice.app).get("/projects").status_code == 401
    pid = alice.post("/projects", json={"name": "Materials"}).json()["id"]
    assert bob.get("/projects").json() == []
    assert bob.get(f"/projects/{pid}/sources").status_code == 404
    assert bob.post(f"/projects/{pid}/runs", json={"question": "Does coating improve stability?"}).status_code == 404
def test_provenance_deduplication_and_immutability(workspace):
    path, alice, _ = workspace
    pid = alice.post("/projects", json={"name": "Materials"}).json()["id"]
    source = {"url": "https://example.org/paper", "text": "A synthetic test passage.", "license_status": "fixture"}
    first = alice.post(f"/projects/{pid}/sources", json=source).json()
    assert first["id"] == alice.post(f"/projects/{pid}/sources", json=source).json()["id"]
    assert first["verification"] == "unverified"
    with sqlite3.connect(path) as db, pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE sources SET text='tampered'")
    assert alice.get(f"/projects/{pid}/sources").json()[0]["text"] == source["text"]
def test_runs_survive_restart_and_stay_project_scoped(workspace):
    path, alice, _ = workspace
    pid = alice.post("/projects", json={"name": "A"}).json()["id"]
    other = alice.post("/projects", json={"name": "B"}).json()["id"]
    run = alice.post(f"/projects/{pid}/runs", json={"question": "Does a coating resist humidity?"}).json()
    fresh = TestClient(create_app(path, {"alice": "a" * 40}), headers=alice.headers)
    assert fresh.get(f"/projects/{pid}/runs/{run['id']}").status_code == 200
    assert fresh.get(f"/projects/{other}/runs/{run['id']}").status_code == 404
    with sqlite3.connect(path) as db, pytest.raises(sqlite3.IntegrityError):
        db.execute("DELETE FROM runs")


def check_membership_revocation(app):
    owner, member, viewer = [
        TestClient(app, headers={"Authorization": "Bearer " + key * 40})
        for key in ("a", "b", "c")
    ]
    project = owner.post("/projects", json={"name": "Membership lifecycle"}).raise_for_status().json()["id"]
    root = f"/projects/{project}"
    members = root + "/members"
    owner.put(members, json={"username": "bob", "role": "editor"}).raise_for_status()
    owner.put(members, json={"username": "charlie", "role": "viewer"}).raise_for_status()
    assert member.get(root + "/sources").status_code == 200
    assert viewer.get(root + "/sources").status_code == 200
    run = owner.post(root + "/runs", json={"question": "Which controls are recorded?"}).raise_for_status().json()["id"]
    run_path = root + f"/runs/{run}"
    assert member.get(run_path + "/events").status_code == 200
    assert member.delete(members, params={"username": "charlie"}).status_code == 404
    assert viewer.delete(members, params={"username": "bob"}).status_code == 404
    assert owner.delete(members, params={"username": "alice"}).status_code == 422
    for _ in range(2):
        assert owner.delete(members, params={"username": "bob"}).raise_for_status().json() == {"status": "revoked"}
    assert all(p["id"] != project for p in member.get("/projects").raise_for_status().json())
    assert member.get(root + "/sources").status_code == 404
    assert member.get(run_path + "/events").status_code == 404
    assert member.get(run_path + "/stream").status_code == 404
    assert viewer.get(root + "/sources").status_code == 200
    assert owner.get(root + "/sources").status_code == 200
    audit = owner.get(root + "/audit").raise_for_status().json()
    assert [json.loads(entry["detail"]) for entry in audit if entry["action"] == "membership_revoked"] == [
        {"username": "bob"}
    ]
    return project


def test_owner_can_revoke_editor_in_sqlite(tmp_path):
    check_membership_revocation(create_app(tmp_path / "revoke.db",
                                          {"alice": "a" * 40, "bob": "b" * 40, "charlie": "c" * 40},
                                          auto_process=False))

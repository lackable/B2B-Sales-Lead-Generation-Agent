"""created_at / updated_at / updated_by on every table, and the 0002 upgrade on existing data."""

import sqlite3
from datetime import timedelta

from alembic import command

from leadgen import config
from leadgen.db import migrate
from leadgen.db import repositories as repo
from leadgen.db.base import set_actor, utcnow


def _make_user(db, username="alice", **kwargs):
    user = repo.users.create(
        db,
        username=username,
        username_normalized=username.casefold(),
        password_hash=f"hash-{username}",
        recovery_code_hash=f"recovery-{username}",
        **kwargs,
    )
    db.commit()
    return user


def test_insert_gives_every_auth_table_equal_created_and_updated_timestamps(db_session):
    user = _make_user(db_session)
    session = repo.sessions.create(
        db_session, user_id=user.id, token_hash="t1", expires_at=utcnow() + timedelta(hours=1)
    )
    event = repo.events.record(db_session, event_type="logout", user_id=user.id)
    db_session.commit()

    for row in (user, session, event):
        assert row.created_at == row.updated_at


def test_updated_by_is_null_without_an_actor(db_session):
    user = _make_user(db_session)
    event = repo.events.record(db_session, event_type="logout", user_id=user.id)
    db_session.commit()

    assert user.updated_by is None
    assert event.updated_by is None


def test_actor_is_recorded_on_inserts_and_updates(db_session):
    admin = _make_user(db_session, "admin", role="admin")
    member = _make_user(db_session, "bob")
    before = member.updated_at

    set_actor(db_session, admin.id)
    member.is_active = False
    event = repo.events.record(db_session, event_type="user_disabled", user_id=member.id)
    db_session.commit()

    assert member.updated_by == admin.id
    assert member.updated_at > before
    assert event.updated_by == admin.id


def test_an_unchanged_object_is_not_stamped(db_session):
    admin = _make_user(db_session, "admin", role="admin")
    member = _make_user(db_session, "bob")

    set_actor(db_session, admin.id)
    member.role = member.role  # attribute touched, value unchanged
    db_session.commit()

    assert member.updated_by is None


def test_bulk_revoke_stamps_updated_by_and_updated_at(db_session):
    admin = _make_user(db_session, "admin", role="admin")
    member = _make_user(db_session, "bob")
    session = repo.sessions.create(
        db_session, user_id=member.id, token_hash="t1", expires_at=utcnow() + timedelta(hours=1)
    )
    db_session.commit()
    before = session.updated_at

    set_actor(db_session, admin.id)
    repo.sessions.revoke_all_for_user(db_session, member.id, reason="admin")
    db_session.commit()
    db_session.expire_all()

    assert session.updated_by == admin.id
    assert session.updated_at > before


def test_upgrade_from_0001_keeps_existing_rows_and_backfills_updated_at(isolated_var):
    config.DATA_DIR.mkdir(parents=True)
    command.upgrade(migrate.alembic_config(), "0001")
    db_path = config.APP_DB_URL.replace("sqlite:///", "")
    created = "2026-01-02 03:04:05.000000"
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "INSERT INTO users (id, username, username_normalized, password_hash, recovery_code_hash,"
            " recovery_code_created_at, password_changed_at, created_at, updated_at)"
            " VALUES ('u1', 'alice', 'alice', 'h', 'r', ?, ?, ?, ?)",
            (created, created, created, created),
        )
        conn.execute(
            "INSERT INTO auth_sessions (id, user_id, token_hash, created_at, last_seen_at, expires_at)"
            " VALUES ('s1', 'u1', 'tok', ?, ?, '2099-01-01 00:00:00.000000')",
            (created, created),
        )
        conn.execute(
            "INSERT INTO auth_events (user_id, event_type, created_at) VALUES ('u1', 'login_success', ?)",
            (created,),
        )
        conn.commit()
    finally:
        conn.close()

    migrate.upgrade_database()

    conn = sqlite3.connect(db_path)
    try:
        assert conn.execute("SELECT id, updated_at, updated_by FROM auth_sessions").fetchall() == [
            ("s1", created, None)
        ]
        assert conn.execute("SELECT user_id, updated_at, updated_by FROM auth_events").fetchall() == [
            ("u1", created, None)
        ]
        assert conn.execute("SELECT id, updated_by FROM users").fetchall() == [("u1", None)]
    finally:
        conn.close()

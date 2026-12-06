"""Channel -> persona mappings keyed by channel ID, plus migration from the old name-keyed table."""
import asyncio
import sqlite3

import pytest

from database import Database


@pytest.fixture
def db(tmp_path):
    d = Database(str(tmp_path / "clyde.db"))
    asyncio.run(d.init_db())
    return d


def run(coro):
    return asyncio.run(coro)


def add_legacy(db, name, persona):
    with sqlite3.connect(db.db_path) as c:
        c.execute("INSERT INTO channel_persona_mappings (channel_name, persona_name) VALUES (?, ?)", (name, persona))


def legacy_names(db):
    with sqlite3.connect(db.db_path) as c:
        return [r[0] for r in c.execute("SELECT channel_name FROM channel_persona_mappings ORDER BY channel_name")]


def test_set_get_by_id(db):
    run(db.set_channel_persona("111", "chet-zone", "Chet"))
    assert run(db.get_channel_persona("111")) == "chet"
    assert run(db.get_channel_persona("222")) is None


def test_rename_keeps_mapping(db):
    run(db.set_channel_persona("111", "chet-zone", "chet"))
    # The channel is renamed in Discord; lookups only use the ID.
    assert run(db.get_channel_persona("111")) == "chet"
    run(db.set_channel_persona("111", "chet-lounge", "chet"))
    rows = run(db.list_channel_mappings())
    assert rows == [{"channel_id": "111", "channel_name": "chet-lounge", "persona_name": "chet"}]


def test_remove_by_id(db):
    run(db.set_channel_persona("111", "chet-zone", "chet"))
    add_legacy(db, "chet-zone", "chet")
    run(db.remove_channel_persona("111", "chet-zone"))
    assert run(db.get_channel_persona("111")) is None
    assert legacy_names(db) == []


def test_set_removes_legacy_row_for_that_channel(db):
    add_legacy(db, "chet-zone", "chet")
    run(db.set_channel_persona("111", "Chet-Zone", "bard"))
    assert legacy_names(db) == []


def test_migrates_unique_name(db):
    add_legacy(db, "chet-zone", "chet")
    linked, unmatched = run(db.migrate_legacy_mappings(lambda name: [("111", "chet-zone")] if name == "chet-zone" else []))
    assert (linked, unmatched) == (1, [])
    assert run(db.get_channel_persona("111")) == "chet"
    assert legacy_names(db) == []


def test_ambiguous_name_left_unlinked(db):
    add_legacy(db, "general", "bard")
    linked, unmatched = run(db.migrate_legacy_mappings(lambda name: [("1", "general"), ("2", "general")]))
    assert (linked, unmatched) == (0, ["general"])
    assert legacy_names(db) == ["general"]
    assert run(db.list_unlinked_legacy_mappings()) == [{"channel_name": "general", "persona_name": "bard"}]


def test_missing_channel_left_unlinked(db):
    add_legacy(db, "old-name", "chet")
    linked, unmatched = run(db.migrate_legacy_mappings(lambda name: []))
    assert (linked, unmatched) == (0, ["old-name"])
    assert legacy_names(db) == ["old-name"]


def test_existing_link_wins(db):
    run(db.set_channel_persona("111", "chet-zone", "chet"))
    add_legacy(db, "chet-zone", "bard")
    linked, unmatched = run(db.migrate_legacy_mappings(lambda name: [("111", "chet-zone")]))
    assert unmatched == []
    assert run(db.get_channel_persona("111")) == "chet"
    assert legacy_names(db) == []


def test_init_db_on_existing_database_keeps_legacy_rows(db):
    add_legacy(db, "chet-zone", "chet")
    run(db.init_db())  # second startup
    assert legacy_names(db) == ["chet-zone"]

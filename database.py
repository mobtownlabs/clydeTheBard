import aiosqlite
import json
from datetime import datetime
from typing import Callable, Tuple, List, Dict, Optional


class Database:
    def __init__(self, db_path: str):
        self.db_path = db_path

    async def init_db(self):
        """Initialize database tables."""
        async with aiosqlite.connect(self.db_path) as db:
            # Message history table
            await db.execute("""
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    channel_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    username TEXT NOT NULL,
                    content TEXT NOT NULL,
                    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)

            # User personality profiles
            await db.execute("""
                CREATE TABLE IF NOT EXISTS user_profiles (
                    user_id TEXT PRIMARY KEY,
                    username TEXT NOT NULL,
                    personality_traits TEXT,
                    interests TEXT,
                    speaking_style TEXT,
                    last_updated DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)

            # Persona definitions
            await db.execute("""
                CREATE TABLE IF NOT EXISTS personas (
                    name TEXT PRIMARY KEY,
                    description TEXT NOT NULL,
                    personality TEXT NOT NULL,
                    speaking_style TEXT,
                    key_events TEXT,
                    catch_phrases TEXT,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)

            # Channel state (active persona, etc.)
            await db.execute("""
                CREATE TABLE IF NOT EXISTS channel_state (
                    channel_id TEXT PRIMARY KEY,
                    active_persona TEXT,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)

            # Group memories (shared knowledge about the friend group)
            await db.execute("""
                CREATE TABLE IF NOT EXISTS group_memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL,
                    category TEXT,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)

            # Legacy channel name -> persona mappings. Kept only as a source for
            # migrate_legacy_mappings(); rows are removed once linked by channel ID.
            await db.execute("""
                CREATE TABLE IF NOT EXISTS channel_persona_mappings (
                    channel_name TEXT PRIMARY KEY,
                    persona_name TEXT NOT NULL,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)

            # Channel -> persona links, keyed by Discord's permanent channel ID so renames
            # don't break them. channel_name is the last known name, for display only.
            await db.execute("""
                CREATE TABLE IF NOT EXISTS channel_persona_links (
                    channel_id TEXT PRIMARY KEY,
                    channel_name TEXT,
                    persona_name TEXT NOT NULL,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            """)

            await db.commit()

    async def add_message(self, channel_id: str, user_id: str, username: str, content: str):
        """Store a message in history."""
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "INSERT INTO messages (channel_id, user_id, username, content) VALUES (?, ?, ?, ?)",
                (channel_id, user_id, username, content)
            )
            await db.commit()

    async def get_recent_messages(self, channel_id: str, limit: int = 50) -> List[Dict]:
        """Get recent messages for a channel."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT user_id, username, content, timestamp FROM messages WHERE channel_id = ? ORDER BY timestamp DESC LIMIT ?",
                (channel_id, limit)
            ) as cursor:
                rows = await cursor.fetchall()
                # Reverse to get chronological order
                return [dict(row) for row in reversed(rows)]

    async def update_user_profile(self, user_id: str, username: str, profile_data: Dict):
        """Update or create user personality profile."""
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("""
                INSERT INTO user_profiles (user_id, username, personality_traits, interests, speaking_style, last_updated)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    username = excluded.username,
                    personality_traits = excluded.personality_traits,
                    interests = excluded.interests,
                    speaking_style = excluded.speaking_style,
                    last_updated = excluded.last_updated
            """, (
                user_id,
                username,
                json.dumps(profile_data.get('personality_traits', [])),
                json.dumps(profile_data.get('interests', [])),
                profile_data.get('speaking_style', ''),
                datetime.now().isoformat()
            ))
            await db.commit()

    async def get_user_profile(self, user_id: str) -> Optional[Dict]:
        """Get user personality profile."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT * FROM user_profiles WHERE user_id = ?",
                (user_id,)
            ) as cursor:
                row = await cursor.fetchone()
                if row:
                    result = dict(row)
                    result['personality_traits'] = json.loads(result['personality_traits'] or '[]')
                    result['interests'] = json.loads(result['interests'] or '[]')
                    return result
                return None

    async def get_all_user_profiles(self) -> List[Dict]:
        """Get all user profiles."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute("SELECT * FROM user_profiles") as cursor:
                rows = await cursor.fetchall()
                results = []
                for row in rows:
                    result = dict(row)
                    result['personality_traits'] = json.loads(result['personality_traits'] or '[]')
                    result['interests'] = json.loads(result['interests'] or '[]')
                    results.append(result)
                return results

    async def add_persona(self, name: str, persona_data: Dict):
        """Add or update a persona definition."""
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("""
                INSERT INTO personas (name, description, personality, speaking_style, key_events, catch_phrases, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(name) DO UPDATE SET
                    description = excluded.description,
                    personality = excluded.personality,
                    speaking_style = excluded.speaking_style,
                    key_events = excluded.key_events,
                    catch_phrases = excluded.catch_phrases,
                    updated_at = excluded.updated_at
            """, (
                name.lower(),
                persona_data.get('description', ''),
                persona_data.get('personality', ''),
                persona_data.get('speaking_style', ''),
                json.dumps(persona_data.get('key_events', [])),
                json.dumps(persona_data.get('catch_phrases', [])),
                datetime.now().isoformat()
            ))
            await db.commit()

    async def get_persona(self, name: str) -> Optional[Dict]:
        """Get a persona definition."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT * FROM personas WHERE name = ?",
                (name.lower(),)
            ) as cursor:
                row = await cursor.fetchone()
                if row:
                    result = dict(row)
                    result['key_events'] = json.loads(result['key_events'] or '[]')
                    result['catch_phrases'] = json.loads(result['catch_phrases'] or '[]')
                    return result
                return None

    async def list_personas(self) -> List[str]:
        """List all available personas."""
        async with aiosqlite.connect(self.db_path) as db:
            async with db.execute("SELECT name FROM personas") as cursor:
                rows = await cursor.fetchall()
                return [row[0] for row in rows]

    async def set_active_persona(self, channel_id: str, persona_name: Optional[str]):
        """Set the active persona for a channel."""
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("""
                INSERT INTO channel_state (channel_id, active_persona, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(channel_id) DO UPDATE SET
                    active_persona = excluded.active_persona,
                    updated_at = excluded.updated_at
            """, (channel_id, persona_name, datetime.now().isoformat()))
            await db.commit()

    async def get_active_persona(self, channel_id: str) -> Optional[str]:
        """Get the active persona for a channel."""
        async with aiosqlite.connect(self.db_path) as db:
            async with db.execute(
                "SELECT active_persona FROM channel_state WHERE channel_id = ?",
                (channel_id,)
            ) as cursor:
                row = await cursor.fetchone()
                return row[0] if row else None

    async def add_group_memory(self, title: str, description: str, category: str = None):
        """Add a general memory about the friend group."""
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "INSERT INTO group_memories (title, description, category) VALUES (?, ?, ?)",
                (title, description, category)
            )
            await db.commit()

    async def get_all_group_memories(self) -> List[Dict]:
        """Get all group memories."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT * FROM group_memories ORDER BY created_at DESC"
            ) as cursor:
                rows = await cursor.fetchall()
                return [dict(row) for row in rows]

    async def get_group_memory(self, memory_id: int) -> Optional[Dict]:
        """Get a specific group memory by ID."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT * FROM group_memories WHERE id = ?",
                (memory_id,)
            ) as cursor:
                row = await cursor.fetchone()
                return dict(row) if row else None

    async def delete_group_memory(self, memory_id: int):
        """Delete a group memory by ID."""
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("DELETE FROM group_memories WHERE id = ?", (memory_id,))
            await db.commit()

    async def set_channel_persona(self, channel_id: str, channel_name: str, persona_name: str):
        """Link a channel (by ID) to a persona."""
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("""
                INSERT INTO channel_persona_links (channel_id, channel_name, persona_name)
                VALUES (?, ?, ?)
                ON CONFLICT(channel_id) DO UPDATE SET
                    channel_name = excluded.channel_name,
                    persona_name = excluded.persona_name
            """, (channel_id, channel_name, persona_name.lower()))
            await db.execute("DELETE FROM channel_persona_mappings WHERE channel_name = ?", (channel_name.lower(),))
            await db.commit()

    async def get_channel_persona(self, channel_id: str) -> Optional[str]:
        """Get the persona linked to a channel ID."""
        async with aiosqlite.connect(self.db_path) as db:
            async with db.execute(
                "SELECT persona_name FROM channel_persona_links WHERE channel_id = ?", (channel_id,)
            ) as cursor:
                row = await cursor.fetchone()
                return row[0] if row else None

    async def list_channel_mappings(self) -> List[Dict]:
        """List channel links: channel_id, channel_name (last known), persona_name."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT channel_id, channel_name, persona_name FROM channel_persona_links ORDER BY channel_name"
            ) as cursor:
                return [dict(row) for row in await cursor.fetchall()]

    async def list_unlinked_legacy_mappings(self) -> List[Dict]:
        """Old name-keyed mappings that couldn't be linked to a channel yet."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT channel_name, persona_name FROM channel_persona_mappings ORDER BY channel_name"
            ) as cursor:
                return [dict(row) for row in await cursor.fetchall()]

    async def remove_channel_persona(self, channel_id: str, channel_name: str):
        """Remove a channel's persona link (and any old name-keyed mapping for it)."""
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("DELETE FROM channel_persona_links WHERE channel_id = ?", (channel_id,))
            await db.execute("DELETE FROM channel_persona_mappings WHERE channel_name = ?", (channel_name.lower(),))
            await db.commit()

    async def migrate_legacy_mappings(
        self, find_channels: Callable[[str], List[Tuple[str, str]]]
    ) -> Tuple[int, List[str]]:
        """Link old name-keyed mappings to channel IDs.

        find_channels(name) returns (channel_id, current_name) for every channel currently
        called `name`. Exactly one match: the mapping is linked (an existing link for that
        channel wins) and the old row removed. No match or several: the old row is kept.
        Returns (number linked, names left unlinked).
        """
        linked, unmatched = 0, []
        async with aiosqlite.connect(self.db_path) as db:
            async with db.execute("SELECT channel_name, persona_name FROM channel_persona_mappings") as cursor:
                legacy = await cursor.fetchall()
            for name, persona in legacy:
                matches = find_channels(name)
                if len(matches) != 1:
                    unmatched.append(name)
                    continue
                channel_id, current_name = matches[0]
                await db.execute(
                    "INSERT OR IGNORE INTO channel_persona_links (channel_id, channel_name, persona_name) VALUES (?, ?, ?)",
                    (channel_id, current_name, persona),
                )
                await db.execute("DELETE FROM channel_persona_mappings WHERE channel_name = ?", (name,))
                linked += 1
            await db.commit()
        return linked, unmatched

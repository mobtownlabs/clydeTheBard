# Channel → persona mappings by channel ID — design (small change)

**Intent.** People rename Discord channels. A persona mapped to a channel must keep working after
a rename. Users never see or type a channel ID: they pick `#channel` as today; Clyde stores the
ID Discord sends with it and always shows the channel's current name.

**Today.** `channel_persona_mappings` is keyed by lower-cased channel name; `/persona`, `/persona off`,
`#mention` lookups, current-channel lookups, `ContextManager.build_system_prompt` and
`/channel_mappings` all use names. Messages and `channel_state` are already keyed by channel ID.

**Goals.** Mappings keyed by channel ID; every lookup by ID; renames need no action; existing 3
mappings carried over automatically; no ID ever shown to users. **Non-goals:** changing how
personas work. **Anti-goals:** losing an existing mapping silently; showing IDs.

**Approaches.**
1. *New table keyed by ID; old table kept as a read-only legacy source, migrated at startup (chosen).*
   No ALTER on the live table; nothing deleted until a row is successfully linked.
2. ALTER the existing table to add `channel_id` and change the key — SQLite can't change a primary
   key in place; needs table rebuild during startup. More risk for no gain.
3. Keep names but update them on rename via `on_guild_channel_update` — misses renames while the bot
   is offline; same-name collisions remain.

**Design.**
- New table `channel_persona_links(channel_id TEXT PRIMARY KEY, channel_name TEXT, persona_name TEXT NOT NULL, created_at)`.
  `channel_name` = last known name, display only (used if the channel is gone).
- Startup (`on_ready`, after `init_db`): for each row in the old `channel_persona_mappings` table,
  find text channels whose current name equals it (case-insensitive) across the bot's servers.
  Exactly one match → insert link (unless that channel already has a link) and delete the legacy row.
  Zero or several matches → leave the row; log the name.
- `/persona name #channel` writes a link by ID (and removes any legacy row with that channel's name);
  `/persona off #channel` removes the link (and that legacy name).
- `/channel_mappings`: each link shows the channel's current name (`#name` via the guild); if the
  channel no longer exists, `#last-known-name (channel no longer exists)`. Legacy rows still unlinked
  show `#name — not linked yet, run /persona again`.
- Message handling and `build_system_prompt` look up by channel ID.

**Also in this change:** `/show_persona` crashed (Discord 400) when a field exceeded 1,024 chars.
Long text is split across continuation fields; fields are packed into as many embeds/messages as
Discord's limits (25 fields, 6,000 chars per embed) require, so the whole persona is always shown.

**Left to the builder:** split points (prefer paragraph, then line, then space), log wording.

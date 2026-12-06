# Channel ID Mappings Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Persona mappings survive channel renames; `/show_persona` never exceeds Discord limits.
**Architecture:** new ID-keyed table + startup migration from the legacy name table; pure helper for embed packing.
**Tech Stack:** Python 3.11, discord.py, aiosqlite, pytest. **Spec:** `docs/superpowers/specs/2026-12-06-channel-id-mappings-design.md`

## Global Constraints
- No channel ID appears in any user-facing text. Channel IDs stored as TEXT (`str(channel.id)`).
- Legacy rows are deleted only after their link is written.

## Review Focus
- Two channels share a legacy name → neither linked, row kept (test `ambiguous_name_left_unlinked`).
- Channel already linked by ID and a legacy row with its name → link untouched, legacy row removed (test `existing_link_wins`).
- Field text of exactly 1,024 chars / one word longer than 1,024 → still valid (tests in Task 2).
- Persona text totalling > 6,000 chars → split across embeds (test `packs_into_multiple_embeds`).
- Empty optional field (no key events) → no empty field emitted (test `skips_empty`).

### Task 1: ID-keyed mappings
**Files:** Modify `database.py`, `bot.py`, `context_manager.py`; Test `tests/test_channel_links.py`
**Produces:** `Database.set_channel_persona(channel_id: str, channel_name: str, persona_name: str)`,
`get_channel_persona(channel_id: str) -> Optional[str]`, `remove_channel_persona(channel_id: str, channel_name: str)`,
`list_channel_mappings() -> List[Dict]` (keys `channel_id, channel_name, persona_name`),
`list_unlinked_legacy_mappings() -> List[Dict]` (keys `channel_name, persona_name`),
`migrate_legacy_mappings(find_channels: Callable[[str], List[Tuple[str, str]]]) -> Tuple[int, List[str]]` (linked count, unmatched names).
- [ ] Write tests (temp DB via `asyncio.run`): `set_get_by_id`, `rename_keeps_mapping` (set with name a, get by id), `remove_by_id`,
  `migrates_unique_name`, `ambiguous_name_left_unlinked`, `missing_channel_left_unlinked`, `existing_link_wins`, `legacy_table_untouched_shape` (old table still exists).
- [ ] Run `pytest -q tests` → FAIL. Implement. → PASS.
- [ ] Wire `bot.py`: on_ready migration (find by name over `bot.get_all_channels()` TextChannels), message lookups by `.id`, `/persona`, `/channel_mappings` display rules; `context_manager` lookup by `channel_id`.
- [ ] `ruff check .`, `py_compile`, commit.

### Task 2: `/show_persona` within Discord limits
**Files:** Create `discord_format.py`; Modify `bot.py`; Test `tests/test_discord_format.py`
**Produces:** `split_field(name: str, text: str, limit: int = 1024) -> List[Tuple[str, str]]`,
`pack_embeds(fields: List[Tuple[str, str]], max_fields: int = 25, max_chars: int = 5500) -> List[List[Tuple[str, str]]]`.
- [ ] Tests: `short_text_one_field`, `exact_limit_one_field`, `splits_on_paragraph`, `hard_splits_long_word`, `continuation_names`, `skips_empty`, `packs_into_multiple_embeds`, `respects_field_count`.
- [ ] FAIL → implement → PASS. Wire `show_persona`: first embed via `response.send_message`, rest via `followup.send`.
- [ ] Commit; push (auto-deploys); confirm in deploy/bot log that 3 legacy mappings linked (or which names didn't match).

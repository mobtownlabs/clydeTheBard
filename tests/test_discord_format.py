"""Splitting persona text to fit Discord embed limits."""
from discord_format import pack_embeds, split_field


def test_short_text_one_field():
    assert split_field("Description", "A bard.") == [("Description", "A bard.")]


def test_exact_limit_one_field():
    text = "x" * 1024
    assert split_field("Description", text) == [("Description", text)]


def test_splits_on_paragraph():
    a, b = "a" * 700, "b" * 700
    fields = split_field("Personality", f"{a}\n\n{b}")
    assert [v for _, v in fields] == [a, b]


def test_hard_splits_long_word():
    fields = split_field("Style", "z" * 2500)
    assert all(len(v) <= 1024 for _, v in fields)
    assert "".join(v for _, v in fields) == "z" * 2500


def test_continuation_names():
    fields = split_field("Personality", " ".join(["word"] * 600))
    assert fields[0][0] == "Personality"
    assert all(n == "Personality (cont.)" for n, _ in fields[1:])
    assert all(len(v) <= 1024 for _, v in fields)
    assert " ".join(v for _, v in fields).split() == ["word"] * 600


def test_skips_empty():
    assert split_field("Key Events", "") == []
    assert split_field("Key Events", None) == []


def test_packs_into_multiple_embeds():
    fields = [("F", "y" * 1000)] * 12  # ~12k chars, over the 6,000-per-embed limit
    embeds = pack_embeds(fields)
    assert len(embeds) > 1
    assert [f for e in embeds for f in e] == fields
    assert all(sum(len(n) + len(v) for n, v in e) <= 5500 for e in embeds)


def test_respects_field_count():
    fields = [("F", "v")] * 60
    embeds = pack_embeds(fields)
    assert all(len(e) <= 25 for e in embeds)
    assert sum(len(e) for e in embeds) == 60

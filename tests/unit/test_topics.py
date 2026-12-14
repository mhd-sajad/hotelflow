"""Topic tags and language detection (SPEC §7.1 stage 7, §7.2)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from hotelflow.rag.topics import (
    TOPIC_KEYS,
    TopicVerdict,
    detect_language,
    keyword_topics,
    match_topics,
    tag_chunk,
)

ROOT = Path(__file__).resolve().parents[2]


def test_topic_keys_are_the_coverage_checklist_keys():
    checklist = yaml.safe_load((ROOT / "hotelflow/rag/coverage_questions.yaml").read_text())
    assert tuple(q["key"] for q in checklist) == TOPIC_KEYS


@pytest.mark.parametrize(
    ("title", "tags"),
    [
        ("Pets", ["pets"]),
        ("Parking", ["parking"]),
        ("Smoking", ["smoking"]),
        ("Breakfast", ["breakfast"]),
        ("ID Required at Check-in", ["id_at_checkin"]),
        ("Extra Bed", ["extra_bed"]),
        ("Airport Transfer", ["airport_transfer"]),
        ("Wi-Fi", ["wifi"]),
        ("Quiet Hours", ["quiet_hours"]),
        ("Early Check-in and Late Checkout", ["early_checkin_late_checkout"]),
        ("Check-in and Checkout", []),
        ("Cancellation Policy", []),
        ("Swimming Pool", []),
    ],
)
def test_demo_section_titles_get_their_checklist_topic(title, tags):
    assert keyword_topics(title) == tags


@pytest.mark.parametrize(
    ("question", "topics"),
    [
        ("Can I bring my dog?", ["pets"]),
        ("Is PAN card OK as ID?", ["id_at_checkin"]),
        ("Can you pick me up from the airport?", ["airport_transfer"]),
        ("What is the WiFi password?", ["wifi"]),
        ("Can I check in early?", ["early_checkin_late_checkout"]),
        ("Where can I smoke?", ["smoking"]),
        ("Is breakfast included?", ["breakfast"]),
        ("Can I swim in the lake?", []),
        ("Did you get my idea?", []),  # "id" is a whole word only
    ],
)
def test_questions_match_the_topic_they_name(question, topics):
    assert match_topics(question) == topics


class FakeTagger:
    provider, model = "fake", "tagger"

    def __init__(self, topics: list[str] | Exception) -> None:
        self.topics, self.calls = topics, 0

    def structured(self, messages: list[dict[str, Any]], schema: Any, **_: Any) -> TopicVerdict:
        self.calls += 1
        if isinstance(self.topics, Exception):
            raise self.topics
        assert "<passage>" in messages[-1]["content"]
        return TopicVerdict(topics=self.topics)  # type: ignore[arg-type]


def test_tag_order_title_then_text_then_llm_then_none():
    tagger = FakeTagger(["smoking"])
    assert tag_chunk("Pets", "Dogs and cats.", gateway=tagger) == (["pets"], "title")
    assert tag_chunk("Visitors", "Show your ID.", gateway=tagger) == (["id_at_checkin"], "text")
    assert tag_chunk("Terrace", "A place outside.", gateway=tagger) == (["smoking"], "llm")
    assert tag_chunk("Terrace", "A place outside.") == ([], "none")
    assert tagger.calls == 1  # the LLM only runs when no keyword rule matched


def test_tagger_failure_leaves_tags_empty():
    assert tag_chunk("Terrace", "A place.", gateway=FakeTagger(RuntimeError("down"))) == (
        [],
        "none",
    )


def test_tagger_output_is_limited_to_checklist_keys():
    with pytest.raises(ValueError):
        TopicVerdict(topics=["hotel_id"])  # type: ignore[list-item]


@pytest.mark.parametrize(
    ("text", "lang"),
    [
        ("Pets are not allowed at the hotel.", "en"),
        ("पालतू जानवरों की अनुमति नहीं है।", "hi"),
        ("വളർത്തുമൃഗങ്ങളെ അനുവദിക്കില്ല.", "ml"),
        ("12:00 - 14:00", "und"),
    ],
)
def test_language_from_script(text, lang):
    assert detect_language(text) == lang

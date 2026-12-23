"""Tests for the SMS information library (recipes) and its delivery honesty."""

from __future__ import annotations

import json

import pytest
from sqlalchemy import select

from app.agent.llm_agent import LLMResponse, LLMToolCall
from app.agent.tools import ToolContext, ToolError, execute_tool
from app.enums import NotificationStatus
from app.main import create_app
from app.models import Call, Caller, Conversation, KnowledgeSource, Notification
from app.seed import seed_demo
from app.services import knowledge

from helpers import say, start_call, state_of

PASTA_BODY = (
    "Creamy Tomato Pasta (serves 2). Ingredients: 250g pasta; 4 tomatoes; 2 garlic cloves; "
    "2 tbsp olive oil; a handful of basil; 2 tbsp grated cheese; salt and pepper. Steps: "
    "1) Boil the pasta for 8-10 minutes. 2) Simmer chopped tomatoes, garlic and basil in oil "
    "for 10 minutes. 3) Toss the pasta with the sauce and cheese."
)
PASTA_SUMMARY = "pasta, tomatoes, garlic, olive oil, basil and cheese"


class _CallbackClient:
    def __init__(self, fn):
        self.fn = fn
        self.calls: list[tuple[list[dict], list[dict]]] = []

    def complete(self, messages, tools):
        self.calls.append((messages, tools))
        return self.fn(len(self.calls), messages, tools)


def _last_tool_result(messages: list[dict]) -> dict:
    for message in reversed(messages):
        if message.get("role") == "tool":
            return json.loads(message["content"])
    raise AssertionError("no tool result in messages")


class RecordingSender:
    mode = "test"

    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    def send(self, to: str, body: str):
        self.sent.append((to, body))
        return NotificationStatus.SENT, "SM-test-1", None


class FailingSender:
    mode = "test"

    def send(self, to: str, body: str):
        return NotificationStatus.FAILED, None, "gateway rejected"


def test_lookup_matches_recipes(ctx):
    with ctx.session() as db:
        result = knowledge.lookup_knowledge(db, "How do I cook jollof rice?")
        assert result["matched"] is not None
        assert result["matched"].slug == "jollof-rice"
        assert len(result["candidates"]) == 6
        assert knowledge.lookup_knowledge(db, "pancakes")["matched"].slug == "pancakes"
        assert knowledge.lookup_knowledge(db, "I want to make egusi soup")["matched"].slug == "egusi-soup"
        assert knowledge.lookup_knowledge(db, "beans recipe")["matched"].slug == "beans-porridge"
        assert knowledge.lookup_knowledge(db, "tomato stew")["matched"].slug == "tomato-stew"
        assert knowledge.lookup_knowledge(db, "fried rice")["matched"].slug == "fried-rice"

        no_match = knowledge.lookup_knowledge(db, "I want to cook a meal")
        assert no_match["matched"] is None
        assert {e.slug for e in no_match["candidates"]} == {
            "jollof-rice",
            "fried-rice",
            "egusi-soup",
            "pancakes",
            "beans-porridge",
            "tomato-stew",
        }
        assert knowledge.lookup_knowledge(db, "sushi")["matched"] is None


def test_sms_body_is_labelled_demo_and_within_limit(ctx):
    with ctx.session() as db:
        entry = db.execute(select(KnowledgeSource).where(KnowledgeSource.slug == "jollof-rice")).scalar_one()
        body = knowledge.build_sms_body(entry)
        assert body.startswith("[ONECALL demo info] Jollof Rice")
        assert "Ingredients:" in body and "Steps:" in body
        assert len(body) <= knowledge.MAX_SMS_LENGTH
        data = knowledge.serialize_knowledge(entry)
        assert data["is_demo"] is True
        assert data["summary"].startswith("long-grain rice")


def test_send_information_sms_tool_simulated_records_notification(ctx):
    ids = start_call(ctx, phone="+234-800-555-1401")
    with ctx.session() as db:
        conversation = db.get(Conversation, ids["conversation_id"])
        call = db.get(Call, ids["call_id"])
        caller = db.get(Caller, ids["caller_id"])
        tool_ctx = ToolContext(
            db=db,
            settings=ctx.settings,
            conversation=conversation,
            call=call,
            caller=caller,
            sender=ctx.sender,
        )
        result = execute_tool(tool_ctx, "send_information_sms", {"query": "jollof rice"})
        assert result["found"] is True
        assert result["title"] == "Jollof Rice"
        assert result["delivery"] == "simulated"
        assert result["summary"].startswith("long-grain rice")
        assert result["sms_preview"].startswith("[ONECALL demo info]")
        db.flush()
        note = db.execute(select(Notification).where(Notification.id == result["notification_id"])).scalar_one()
        assert note.channel == "sms"
        assert note.status == "simulated"
        assert note.to_address == "+234-800-555-1401"
        assert "[ONECALL demo info] Jollof Rice" in note.body

        missing = execute_tool(tool_ctx, "send_information_sms", {"query": "sushi"})
        assert missing["found"] is False
        assert "Jollof Rice" in missing["candidates"]
        assert missing["delivery"] is None


def test_scripted_cook_a_meal_then_choose_recipe(ctx):
    ids = start_call(ctx, phone="+234-800-555-1402")
    reply = say(ctx, ids, "I want to cook a meal.")
    assert "Jollof Rice" in reply and "Pancakes" in reply
    assert "which one would you like" in reply.lower()
    state = state_of(ctx, ids)
    assert state["flow"] == "info" and state["stage"] == "awaiting_topic"

    reply2 = say(ctx, ids, "Jollof rice.")
    lowered = reply2.lower()
    assert "ingredients for jollof rice" in lowered
    assert "long-grain rice" in lowered
    assert "sms delivery isn't connected" in lowered
    assert state_of(ctx, ids)["flow"] is None
    with ctx.session() as db:
        note = db.execute(
            select(Notification).where(Notification.to_address == "+234-800-555-1402")
        ).scalars().one()
        assert note.status == "simulated"
        assert "Jollof Rice (serves 4)" in note.body


def test_scripted_awaiting_topic_unknown_choice_keeps_asking(ctx):
    ids = start_call(ctx, phone="+234-800-555-1403")
    say(ctx, ids, "I want to cook a meal.")
    reply = say(ctx, ids, "I feel like sushi.")
    assert "i don't have that one yet" in reply.lower()
    assert "Jollof Rice" in reply
    assert state_of(ctx, ids)["stage"] == "awaiting_topic"
    chosen = say(ctx, ids, "Pancakes.")
    assert "ingredients for pancakes" in chosen.lower()
    assert "flour" in chosen.lower()


def test_scripted_direct_recipe_request(ctx):
    ids = start_call(ctx, phone="+234-800-555-1404")
    reply = say(ctx, ids, "Text me the ingredients for pancakes.")
    lowered = reply.lower()
    assert "pancakes" in lowered
    assert "flour" in lowered
    assert "sms delivery isn't connected" in lowered
    with ctx.session() as db:
        notes = db.execute(select(Notification).where(Notification.to_address == "+234-800-555-1404")).scalars().all()
        assert len(notes) == 1
        assert notes[0].status == "simulated"
        assert "Pancakes" in notes[0].body


def test_recipe_sms_sent_with_configured_sender(settings):
    sender = RecordingSender()
    application = create_app(settings, sender=sender)
    with application.state.ctx.session() as db:
        seed_demo(db, settings)
    ctx = application.state.ctx
    ids = start_call(ctx, phone="+234-800-555-1405")
    reply = say(ctx, ids, "Text me the recipe for jollof rice.")
    assert "done — i've texted you the jollof rice recipe" in reply.lower()
    assert sender.sent and sender.sent[0][0] == "+234-800-555-1405"
    body = sender.sent[0][1]
    assert "Jollof Rice" in body and "Ingredients:" in body and "Steps:" in body
    with ctx.session() as db:
        note = db.execute(select(Notification).where(Notification.to_address == "+234-800-555-1405")).scalars().one()
        assert note.status == "sent"
        assert note.provider_message_id == "SM-test-1"


def test_failed_recipe_sms_is_reported_honestly(settings):
    application = create_app(settings, sender=FailingSender())
    with application.state.ctx.session() as db:
        seed_demo(db, settings)
    ctx = application.state.ctx
    ids = start_call(ctx, phone="+234-800-555-1406")
    reply = say(ctx, ids, "Send me the ingredients for beans porridge.")
    lowered = reply.lower()
    assert "couldn't send the text" in lowered
    assert "beans porridge" in lowered
    assert "brown or black-eyed beans" in lowered
    with ctx.session() as db:
        note = db.execute(select(Notification).where(Notification.to_address == "+234-800-555-1406")).scalars().one()
        assert note.status == "failed"
        assert note.error == "gateway rejected"


# ---------------------------------------------------------------------------
# LLM-generated SMS information
# ---------------------------------------------------------------------------
def test_llm_agent_generates_sms_text_on_demand_and_stores_it(settings):
    def fn(n, messages, tools):
        if n == 1:
            return LLMResponse(
                tool_calls=[
                    LLMToolCall(id="c1", name="send_information_sms", arguments={"query": "How do I cook pasta?"})
                ]
            )
        if n == 2:
            first = _last_tool_result(messages)
            assert first["ok"] is True
            result = first["result"]
            assert result["found"] is False
            assert "Pancakes" in result["candidates"]
            assert "title, sms_body and summary" in result["candidate_hint"]
            return LLMResponse(
                tool_calls=[
                    LLMToolCall(
                        id="c2",
                        name="send_information_sms",
                        arguments={
                            "query": "How do I cook pasta?",
                            "title": "Creamy Tomato Pasta",
                            "sms_body": PASTA_BODY,
                            "summary": PASTA_SUMMARY,
                        },
                    )
                ]
            )
        second = _last_tool_result(messages)
        assert second["ok"] is True
        result = second["result"]
        assert result["found"] is True
        assert result["generated"] is True
        assert result["source"] == "llm_agent"
        assert result["delivery"] == "simulated"
        assert result["title"] == "Creamy Tomato Pasta"
        return LLMResponse(
            content=(
                "SMS isn't connected in this demo, so I can't text it yet — the ingredients for creamy "
                "tomato pasta are pasta, tomatoes, garlic, olive oil, basil and cheese."
            )
        )

    fake = _CallbackClient(fn)
    application = create_app(settings, llm_client=fake)
    with application.state.ctx.session() as db:
        seed_demo(db, settings)
    ctx = application.state.ctx
    ids = start_call(ctx, phone="+234-800-555-1501")
    reply = say(ctx, ids, "How do I cook pasta?")
    assert "ingredients" in reply.lower() and "pasta" in reply.lower()
    assert len(fake.calls) == 3

    with ctx.session() as db:
        entry = db.execute(
            select(KnowledgeSource).where(KnowledgeSource.slug == "creamy-tomato-pasta")
        ).scalar_one()
        assert entry.source == "llm_agent"
        assert entry.is_demo is False
        assert entry.title == "Creamy Tomato Pasta"
        assert "250g pasta" in entry.sms_body
        assert "pasta" in entry.keywords and "tomato" in entry.keywords
        note = db.execute(
            select(Notification).where(Notification.to_address == "+234-800-555-1501")
        ).scalars().one()
        assert note.status == "simulated"
        assert note.body.startswith("[ONECALL AI-generated info] Creamy Tomato Pasta")
        assert "250g pasta" in note.body


def test_stored_library_entry_takes_priority_over_llm_draft(settings):
    def fn(n, messages, tools):
        if n == 1:
            return LLMResponse(
                tool_calls=[
                    LLMToolCall(
                        id="c1",
                        name="send_information_sms",
                        arguments={
                            "query": "jollof rice",
                            "title": "Custom Jollof",
                            "sms_body": "A custom body that should be ignored because a stored entry matches.",
                            "summary": "custom",
                        },
                    )
                ]
            )
        result = _last_tool_result(messages)["result"]
        assert result["found"] is True
        assert result["source"] == "seed"
        assert result["generated"] is False
        assert result["title"] == "Jollof Rice"
        return LLMResponse(content="I've prepared the stored Jollof Rice recipe for you by text.")

    application = create_app(settings, llm_client=_CallbackClient(fn))
    with application.state.ctx.session() as db:
        seed_demo(db, settings)
    ctx = application.state.ctx
    ids = start_call(ctx, phone="+234-800-555-1502")
    say(ctx, ids, "Text me the jollof rice recipe.")
    with ctx.session() as db:
        assert db.execute(
            select(KnowledgeSource).where(KnowledgeSource.title == "Custom Jollof")
        ).scalars().first() is None
        note = db.execute(
            select(Notification).where(Notification.to_address == "+234-800-555-1502")
        ).scalars().one()
        assert note.body.startswith("[ONECALL demo info] Jollof Rice (serves 4)")
        assert "custom body" not in note.body


def test_generated_entry_is_reused_by_scripted_mode(ctx):
    with ctx.session() as db:
        entry = knowledge.store_generated_entry(
            db,
            title="Creamy Tomato Pasta",
            sms_body=PASTA_BODY,
            summary=PASTA_SUMMARY,
            query="How do I cook pasta?",
        )
        assert entry.source == "llm_agent"
    ids = start_call(ctx, phone="+234-800-555-1503")
    reply = say(ctx, ids, "Text me the ingredients for pasta.")
    lowered = reply.lower()
    assert "creamy tomato pasta" in lowered
    assert "250g pasta" in reply or "pasta, tomatoes, garlic" in reply
    with ctx.session() as db:
        note = db.execute(
            select(Notification).where(Notification.to_address == "+234-800-555-1503")
        ).scalars().one()
        assert note.body.startswith("[ONECALL AI-generated info] Creamy Tomato Pasta")
        assert "Steps:" in note.body


def test_generated_content_validation_slug_uniqueness_and_tool_error(ctx):
    with pytest.raises(ValueError):
        knowledge.validate_generated_content("too short", None)

    long_body, auto_summary = knowledge.validate_generated_content("word " * 300, None)
    assert len(long_body) <= knowledge.MAX_SMS_LENGTH
    assert long_body.endswith("…")
    assert auto_summary and len(auto_summary) <= 180

    body, summary = knowledge.validate_generated_content(PASTA_BODY, PASTA_SUMMARY)
    assert body == PASTA_BODY and summary == PASTA_SUMMARY

    ids = start_call(ctx, phone="+234-800-555-1504")
    with ctx.session() as db:
        first = knowledge.store_generated_entry(
            db, title="Creamy Tomato Pasta", sms_body=PASTA_BODY, summary=PASTA_SUMMARY, query="cook pasta"
        )
        second = knowledge.store_generated_entry(
            db, title="Creamy Tomato Pasta", sms_body=PASTA_BODY, summary=PASTA_SUMMARY
        )
        assert first.slug == "creamy-tomato-pasta"
        assert second.slug == "creamy-tomato-pasta-2"
        assert first.source == "llm_agent" and first.is_demo is False
        assert "pasta" in first.keywords and "cook" not in first.keywords
        assert knowledge.build_sms_body(first).startswith("[ONECALL AI-generated info] Creamy Tomato Pasta")

        conversation = db.get(Conversation, ids["conversation_id"])
        call = db.get(Call, ids["call_id"])
        caller = db.get(Caller, ids["caller_id"])
        tool_ctx = ToolContext(
            db=db,
            settings=ctx.settings,
            conversation=conversation,
            call=call,
            caller=caller,
            sender=ctx.sender,
        )
        with pytest.raises(ToolError) as excinfo:
            execute_tool(
                tool_ctx,
                "send_information_sms",
                {"query": "smoothie", "title": "Smoothie", "sms_body": "too short"},
            )
        assert excinfo.value.code == "invalid_sms_content"
        db.rollback()

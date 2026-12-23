"""Tests for the SMS information library (recipes) and its delivery honesty."""

from __future__ import annotations

from sqlalchemy import select

from app.agent.tools import ToolContext, execute_tool
from app.enums import NotificationStatus
from app.main import create_app
from app.models import Call, Caller, Conversation, KnowledgeSource, Notification
from app.seed import seed_demo
from app.services import knowledge

from helpers import say, start_call, state_of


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

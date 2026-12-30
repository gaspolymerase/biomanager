"""A long AI conversation (app/ai_context.py): what the model is sent fits a
budget, older tool answers first cut to a line and the oldest turns then left
out, the last turn always sent; once long, it is summarised after a turn and
the summary sent from then on in place of what it covers."""
from __future__ import annotations

import json
import unittest
from unittest import mock

from tests.test_ai_panel import PanelBase, call, say

from app import ai_agent as agent, ai_context as ctx
from app.db import SessionLocal
from app.models import AiConversation


def turn(n, answer_chars=3000):
    """One of the person's messages, a tool call and its (long) answer, and a reply."""
    return [{"role": "user", "content": f"question {n}"},
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": f"c{n}", "type": "function", "function": {"name": "list_records", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": f"c{n}", "content": "x" * answer_chars},
            {"role": "assistant", "content": f"answer {n}"}]


def conversation(turns, answer_chars=3000):
    out = [{"role": "system", "content": "how to work"}]
    for n in range(turns):
        out += turn(n, answer_chars)
    return out


class Measuring(unittest.TestCase):
    def test_a_wide_character_is_a_token_three_others_one(self):
        self.assertEqual(ctx.tokens("小鼠笼子"), 5)
        self.assertEqual(ctx.tokens("a" * 30), 11)

    def test_a_local_model_has_the_smaller_budget(self):
        self.assertLess(ctx.budget("local"), ctx.budget("anthropic"))
        self.assertEqual(ctx.budget("deepseek"), ctx.DEFAULT_BUDGET)


class Fitting(unittest.TestCase):
    def test_what_fits_is_sent_as_it_is(self):
        messages = conversation(3)
        sent, info = ctx.fit(messages, 100_000)
        self.assertIs(sent, messages)
        self.assertEqual((info["cut"], info["dropped"]), (0, 0))

    def test_older_tool_answers_go_first_and_the_last_two_turns_stay_whole(self):
        messages = conversation(6)
        limit = ctx.size(messages) - 1500
        sent, info = ctx.fit(messages, limit)
        self.assertLessEqual(info["sent"], limit)
        self.assertEqual(info["dropped"], 0)
        self.assertGreater(info["cut"], 0)
        tools = [m for m in sent if m["role"] == "tool"]
        self.assertIn("left_out", tools[0]["content"])
        self.assertIn("list_records", tools[0]["content"])
        self.assertEqual(tools[-1]["content"], "x" * 3000)
        self.assertEqual(tools[-2]["content"], "x" * 3000)
        self.assertEqual(messages[3]["content"], "x" * 3000)      # the kept conversation is untouched

    def test_then_the_oldest_turns_and_the_model_is_told(self):
        messages = conversation(8)
        limit = 2500
        sent, info = ctx.fit(messages, limit)
        self.assertGreater(info["dropped"], 0)
        self.assertLessEqual(info["sent"], limit)
        self.assertEqual(sent[0]["role"], "system")
        self.assertIn("earliest part", sent[0]["content"])
        self.assertEqual(sent[1]["role"], "user")                   # a turn starts where it was cut
        self.assertEqual([m["content"] for m in sent if m["role"] == "user"][-1], "question 7")
        ids = {c["id"] for m in sent for c in m.get("tool_calls") or []}
        self.assertTrue(all(m["tool_call_id"] in ids for m in sent if m["role"] == "tool"))

    def test_the_last_turn_alone_too_long_keeps_its_newest_answer(self):
        messages = [{"role": "system", "content": "how to work"}, {"role": "user", "content": "q"}]
        for n in range(6):
            messages += [{"role": "assistant", "content": "", "tool_calls": [
                {"id": f"c{n}", "type": "function", "function": {"name": "get", "arguments": "{}"}}]},
                {"role": "tool", "tool_call_id": f"c{n}", "content": str(n) * 3000}]
        sent, info = ctx.fit(messages, 2000)
        self.assertEqual(sent[-1]["content"], "5" * 3000)
        self.assertIn("left_out", sent[2 + 1]["content"])

    def test_a_transcript_for_the_summary_keeps_the_one_before(self):
        text = ctx.transcript(conversation(2)[1:], earlier="They want 10 mice per group.")
        self.assertTrue(text.startswith("Summary of what came before:\nThey want 10 mice per group."))
        self.assertIn("Person: question 1", text)
        self.assertIn("list_records answered: " + "x" * 600 + "\n", text + "\n")
        self.assertNotIn("x" * 601, text)


class ALongConversation(PanelBase):
    def setUp(self):
        super().setUp()
        self.model(self.m)
        # A small window, so a few turns make it long.
        patch = mock.patch.dict(ctx.BUDGETS, {"local": 3000})
        patch.start()
        self.addCleanup(patch.stop)

    def say_in(self, cid, text):
        r = self.m.post(f"/ai/conversations/{cid}/messages", json={"text": text, "context": {}})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return self.m.get(f"/ai/conversations/{cid}/events?since=0").get_json()

    def test_is_summarised_and_the_summary_sent_in_place_of_what_it_covers(self):
        big = [call("t1", "lab_overview")]
        replies = []
        for n in range(3):
            replies += [big, say(f"reply {n} " + "y" * 3000)]
        replies.append(say("THE SUMMARY: they plan 10 mice per group."))     # written after the third turn
        replies.append(say("ok"))
        replies.append(say("THE NEXT SUMMARY"))
        p = self.script(*replies)
        cid, _ = self.ask(self.m, "first question")
        self.say_in(cid, "second question")
        events = self.say_in(cid, "third question")
        self.assertTrue(any(e["kind"] == "context" and e.get("long") for e in events["events"]))
        with SessionLocal() as s:
            conv = s.get(AiConversation, cid)
            self.assertEqual(conv.summary, "THE SUMMARY: they plan 10 mice per group.")
            self.assertGreater(conv.summary_upto, 0)
        summarise_call = p.seen[-1]
        self.assertIn("Write only the summary", summarise_call[0]["content"])
        self.assertIn("Person: first question", summarise_call[1]["content"])
        self.assertNotIn("third question", summarise_call[1]["content"])

        self.say_in(cid, "fourth question")
        sent = next(c for c in reversed(p.seen) if "Write only the summary" not in c[0]["content"])
        self.assertIn("THE SUMMARY: they plan 10 mice per group.", sent[0]["content"])
        said = [m["content"] for m in sent if m["role"] == "user"]
        self.assertNotIn("first question", " ".join(said))
        self.assertEqual(said[-1].split("\n")[0], "fourth question")
        self.assertTrue(self.m.get("/ai/state").get_json()["conversation"]["long"])

    def test_a_summary_never_goes_back_to_cover_less(self):
        self.script(say("hi"))
        cid, _ = self.ask(self.m, "hello")
        with SessionLocal() as s:
            first = s.query(agent.AiMessage).filter_by(conversation_id_fk=cid).order_by(agent.AiMessage.id).first().id
        self.assertTrue(agent.keep_summary(cid, "covers the first", first + 1))
        self.assertFalse(agent.keep_summary(cid, "covers less", first))
        self.assertFalse(agent.keep_summary(cid, "not its message", 10 ** 9))


if __name__ == "__main__":
    unittest.main()

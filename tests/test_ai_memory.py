"""What a person asks the AI panel to remember (app/ai_memory.py): offered
with the remember tool, kept only by Remember on its card, sent in their
later conversations, and theirs alone to change or forget."""
from __future__ import annotations

import unittest

from tests.test_ai_panel import PanelBase, call, say

from app import ai_blocks, ai_memory, assistant_tools as tools, lab_copy
from tests.base import client_for, execute, make_user, uniq


class Choosing(unittest.TestCase):
    def test_all_while_few(self):
        self.assertEqual(ai_memory.chosen(["a", "b"], "anything"), ["a", "b"])

    def test_many_the_ones_about_what_is_asked_first(self):
        many = [f"filler memory number {i} " + "x" * 80 for i in range(60)]
        many.insert(30, "I inject tamoxifen at 75 mg/kg")
        many.insert(45, "小鼠的笼卡写中文")
        picked = ai_memory.chosen(many, "plan a tamoxifen experiment", limit=500)
        self.assertIn("I inject tamoxifen at 75 mg/kg", picked)
        self.assertLessEqual(sum(len(m) + 3 for m in picked), 500)
        self.assertIn("小鼠的笼卡写中文", ai_memory.chosen(many, "给小鼠换笼卡", limit=300))


class TheTool(unittest.TestCase):
    def test_keeps_nothing_and_draws_remember_this(self):
        out = tools.remember(None, {"text": "  Write my notebook in Chinese  "})
        self.assertEqual(out["asked"], "Write my notebook in Chinese")
        self.assertEqual(ai_blocks.for_result("remember", {}, out),
                         [{"type": "memory", "text": "Write my notebook in Chinese"}])
        self.assertIn("error", tools.remember(None, {"text": " "}))

    def test_only_in_the_panel_and_never_in_a_copy(self):
        self.assertIn("remember", tools.PANEL_ONLY)
        self.assertIn("ai_memories", lab_copy.NEVER_COPIED)


class Memories(PanelBase):
    def setUp(self):
        super().setUp()
        execute("delete from ai_memories")
        self.addCleanup(execute, "delete from ai_memories")

    def test_remember_keeps_it_once_and_settings_changes_or_forgets_it(self):
        r = self.m.post("/ai/memories", json={"text": "Rack C is mine"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.m.post("/ai/memories", json={"text": "rack c is MINE"})            # the same again: not twice
        rows = self.m.get("/ai/memories").get_json()["memories"]
        self.assertEqual([m["text"] for m in rows], ["Rack C is mine"])
        mid = rows[0]["id"]
        self.assertEqual(self.m.post(f"/ai/memories/{mid}", json={"text": "Racks C and D are mine"})
                         .get_json()["memories"][0]["text"], "Racks C and D are mine")
        # Someone else's: neither read nor changed.
        other = client_for(make_user(uniq("u")))
        self.assertEqual(other.get("/ai/memories").get_json()["memories"], [])
        self.assertEqual(other.post(f"/ai/memories/{mid}", json={"text": "mine now"}).status_code, 404)
        other.post(f"/ai/memories/{mid}/delete")
        self.assertEqual(len(self.m.get("/ai/memories").get_json()["memories"]), 1)
        self.assertEqual(self.m.post(f"/ai/memories/{mid}/delete").get_json()["memories"], [])
        self.m.post("/ai/memories", json={"text": "one"})
        self.m.post("/ai/memories", json={"text": "two"})
        self.assertEqual(self.m.post("/ai/memories/forget").get_json()["forgotten"], 2)
        self.assertEqual(self.m.post("/ai/memories", json={"text": " "}).status_code, 400)

    def test_still_read_and_forgotten_with_the_panel_off(self):
        self.m.post("/ai/memories", json={"text": "I use Welch's t-test"})
        execute("update app_settings set value='off' where key='ai_panel'")
        self.assertEqual(self.m.post("/ai/conversations").status_code, 403)
        self.assertEqual(len(self.m.get("/ai/memories").get_json()["memories"]), 1)
        self.assertEqual(self.m.post("/ai/memories/forget").status_code, 200)

    def test_offered_in_a_conversation_and_sent_in_the_next(self):
        self.model(self.m)
        p = self.script([call("r1", "remember", text="I inject tamoxifen at 75 mg/kg")], say("Noted."),
                        say("75 mg/kg, as you do."))
        cid, events = self.ask(self.m, "I always inject tamoxifen at 75 mg/kg")
        [card] = [e for e in events["events"] if e["kind"] == "block"]
        self.assertEqual((card["type"], card["text"]), ("memory", "I inject tamoxifen at 75 mg/kg"))
        self.assertEqual(self.m.get("/ai/memories").get_json()["memories"], [])     # nothing until Remember
        self.m.post("/ai/memories", json={"text": "I inject tamoxifen at 75 mg/kg", "conversation": cid})
        self.ask(self.m, "Plan a tamoxifen induction")
        system = p.seen[-1][0]["content"]
        self.assertIn(ai_memory.HEAD.splitlines()[0][:40], system)
        self.assertIn("- I inject tamoxifen at 75 mg/kg", system)
        # Not in anyone else's.
        other = client_for(make_user(uniq("u")))
        self.model(other)
        self.ask(other, "Plan a tamoxifen induction")
        self.assertNotIn("75 mg/kg", p.seen[-1][0]["content"])

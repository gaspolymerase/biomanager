"""What the AI panel draws under a step (app/ai_blocks.py): a tool's answer
as a table, a card, a checklist, numbers, bars, a plate, a family or a
timeline, built from what BioManager answered; and the show tool, which
draws what the model put together, checked. The drawing itself is checked
in Node (tests/js/ai-blocks.check.mjs, tests/test_page_scripts.py)."""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path
from unittest import mock

from tests.base import execute, uniq
from tests.test_ai_panel import PanelBase, call, say
from tests.test_api import Base as ApiBase

from app import ai_agent as agent, ai_blocks as blocks, ai_feed as feed, assistant_tools as tools

ROOT = Path(__file__).resolve().parent.parent

MOUSE = {"alive": True, "cage": "106", "date_of_birth": "2026-09-10", "genotype": "PV-Cre/+", "litter": "L-12",
         "mouse_id": 15, "note": "", "owner": "jordan", "sex": "F", "status": "stock",
         "weights": [{"date": "2026-12-01", "grams": 21.0}, {"date": "2026-12-14", "grams": 22.1}]}
DUE = {"due": [
    {"due": "2026-11-14", "owner": "sam", "ref": {"id": 2, "kind": "cage"}, "status": "overdue",
     "title": "Past 30 w: #4, #5", "url": "http://localhost/colony?view=mice", "where": "cage 102 · Rack A · A2"},
    {"due": "2026-12-14", "owner": "alex", "ref": {"id": 71, "kind": "inventory_item"}, "status": "today",
     "title": "Expired: Ketamine", "url": "https://elsewhere.example/inventory/reagents?q=Ketamine", "where": ""},
    {"due": "2026-12-18", "owner": "sam", "status": "upcoming", "title": "Wean Cage 102", "where": "cage 102"}]}


def kinds(made):
    return [b["type"] for b in made]


class AToolsAnswer(unittest.TestCase):
    def test_a_mouse_is_a_card_and_its_weights_bars(self):
        card, weights = blocks.for_result("get", {"path": "mice/15"}, MOUSE)
        self.assertEqual((card["type"], card["title"]), ("record", "Mouse #15"))
        self.assertEqual(card["ref"], {"kind": "mouse", "id": 15, "label": "#15"})
        fields = {f["label"]: f for f in card["fields"]}
        self.assertEqual(fields["Status"], {"label": "Status", "value": "stock", "kind": "status"})
        self.assertNotIn("Note", fields)            # empty: left out
        self.assertEqual(card["href"], "/colony?view=mice&scope=all&q=15")
        self.assertEqual([i["value"] for i in weights["items"]], [21.0, 22.1])

    def test_a_cage_names_its_mice_as_chips(self):
        [card] = blocks.for_result("get", {"path": "cages/106"}, {
            "cage_id": "106", "mice": [15, 16], "purpose": "Breeder", "rack": "Rack A", "position": "B2",
            "room": "B-204", "owner": "jordan", "card_id": "F-1", "notes": ""})
        self.assertEqual(card["title"], "Cage 106")
        self.assertEqual([c["label"] for c in card["chips"]], ["#15", "#16"])
        self.assertEqual(card["chips"][0]["ref"]["kind"], "mouse")
        self.assertIn({"label": "Where", "value": "Rack A · B2 · B-204", "kind": "text"}, card["fields"])

    def test_a_list_of_mice_is_a_table_of_the_columns_that_say_something(self):
        rows = [{**MOUSE, "mouse_id": n, "owner": ""} for n in (15, 16)]
        [table] = blocks.for_result("list", {"path": "mice"}, {"data": rows, "next": None})
        self.assertEqual(table["type"], "table")
        keys = [c["key"] for c in table["columns"]]
        self.assertIn("genotype", keys)
        self.assertNotIn("owner", keys)              # no row has one
        self.assertNotIn("age", keys)
        self.assertEqual(table["rows"][1]["mouse"]["label"], "#16")
        self.assertEqual(table["href"], "/colony?view=mice")

    def test_a_long_list_is_cut_and_says_how_many_more(self):
        rows = [{**MOUSE, "mouse_id": n} for n in range(100)]
        [table] = blocks.for_result("list", {"path": "mice"}, {"data": rows})
        self.assertEqual((len(table["rows"]), table["more"], table["count"]), (blocks.MAX_ROWS, 40, 100))

    def test_whats_due_is_a_checklist_overdue_first_and_a_tick_says_what_was_done(self):
        [check] = blocks.for_result("whats_due", {}, DUE)
        self.assertEqual([g["label"] for g in check["groups"]], ["Overdue", "Today", "Coming up"])
        self.assertEqual([g["tone"] for g in check["groups"]], ["bad", "warn", ""])
        first = check["groups"][0]["items"][0]
        self.assertEqual(first["say"], "Done: Past 30 w: #4, #5 (cage 102 · Rack A · A2)")
        self.assertEqual(first["href"], "/colony?view=mice")      # a link on this server, by its path
        self.assertEqual(first["ref"]["kind"], "cage")

    def test_a_link_is_always_a_path_on_this_server(self):
        self.assertEqual(blocks._local("https://elsewhere.example/x?y=1"), "/x?y=1")
        self.assertEqual(blocks._local("//evil.example/x"), "")
        self.assertEqual(blocks._local("javascript:alert(1)"), "")

    def test_the_computing_tools(self):
        self.assertEqual(kinds(blocks.for_result("availability", {}, {
            "animals": [{"mouse": 18, "ref": {"kind": "mouse", "id": 18}, "sex": "M", "age_weeks": 12.0,
                         "genotype": "PV-Cre/+", "cage": "107", "owner": "jordan", "weight_g": None}],
            "count": 1, "by_sex": {"M": 1}, "left_out": {"breeders": 4, "in_experiments": 0}})), ["stats", "table"])
        made = blocks.for_result("breeding_plan", {}, {
            "count": 6, "litter_size": 6.0, "crosses": [{"female": "PV-Cre wt", "male": "PV-Cre hom", "matings": 1,
                                                          "females": 2, "males": 0, "males_short": 1}],
            "best_possible": [{"female": "PV-Cre hom", "male": "PV-Cre wt", "odds": 1.0}]})
        self.assertEqual(kinds(made), ["stats", "table", "bars"])
        self.assertEqual(made[1]["rows"][0]["short"], "short 1 ♂")
        self.assertEqual(made[2]["items"][0]["value"], 100.0)
        [stats] = blocks.for_result("power_analysis", {}, {"n_per_group": 12, "total": 24, "achieved_power": 0.8329,
                                                           "effect": {"cohens_d": 1.25}})
        self.assertIn({"label": "Power", "value": "83%", "tone": ""}, stats["items"])
        made = blocks.for_result("spending", {}, {"currency": "$", "months": ["2026-01", "2026-02"],
                                                  "month_totals": [442.0, 2392.0], "by": "person",
                                                  "series": [{"label": "Sam", "spent": 7468.0, "orders": 24}]})
        self.assertEqual(kinds(made), ["bars", "table"])
        [fam] = blocks.for_result("lineage", {}, {
            "mouse": {"mouse": 15, "ref": {"kind": "mouse", "id": 15}, "sex": "F", "genotype": "PV-Cre/+"},
            "parents": {"mother": {"mouse": 4, "ref": {"kind": "mouse", "id": 4}}, "father": None},
            "litter": {"litter": "L-12", "littermates": [{"mouse": 16, "ref": {"kind": "mouse", "id": 16}}]},
            "offspring": []})
        self.assertEqual([g["label"] for g in fam["groups"]], ["Parents", "This mouse", "Littermates (L-12)"])
        [tl] = blocks.for_result("history", {}, {"entries": [{"action": "update", "at": "2026-12-14T10:00:00Z",
                                                              "by": "jordan", "changes": {"cage": {"from": "106", "to": "107"}}}]})
        self.assertEqual(tl["items"][0]["text"], "update — cage: 106 → 107")
        [plate] = blocks.for_result("plate_readout", {}, {"wells": {"A1": 0.1, "B2": {"value": 0.5}, "Z9": 3, "C3": "x"}})
        self.assertEqual(plate["wells"], {"A1": 0.1, "B2": 0.5})
        self.assertEqual((plate["rows"], plate["cols"]), (8, 12))

    def test_an_error_or_an_answer_of_another_shape_draws_nothing(self):
        self.assertEqual(blocks.for_result("get", {}, {"error": "no"}), [])
        self.assertEqual(blocks.for_result("get", {}, "text"), [])
        self.assertEqual(blocks.for_result("availability", {}, {"animals": "not a list", "by_sex": []}), [])
        self.assertEqual(blocks.for_result("lab_overview", {}, {"due_today": DUE["due"]}), [])
        self.assertEqual(blocks.for_result("resolve", {}, {"matches": [{"label": "one", "ref": {"kind": "cage", "id": 1}}]}), [])


class TheShowTool(unittest.TestCase):
    def test_what_the_model_puts_together_is_kept_to_what_the_panel_draws(self):
        kept, problems = blocks.checked([
            {"type": "table", "title": "Weights", "columns": ["mouse", {"key": "g", "label": "Weight (g)", "kind": "number"},
                                                              {"key": "x", "kind": "video"}],
             "rows": [[{"label": "#15", "ref": {"kind": "mouse", "id": 15}}, 22.1, "<b>"], {"mouse": "#16", "g": 21.4}]},
            {"type": "stats", "items": [{"label": "Mean", "value": 21.75, "tone": "neon"}]},
            {"type": "checklist", "items": [{"text": "Wean 108"}, {"note": "no text"}]}])
        self.assertEqual(problems, [])
        table, stats, check = kept
        self.assertEqual([c["kind"] for c in table["columns"]], ["text", "number", "text"])
        self.assertEqual(table["rows"][0]["mouse"], {"label": "#15", "ref": {"kind": "mouse", "id": 15, "label": ""},
                                                     "href": "/colony?view=mice&scope=all&q=15"})
        self.assertEqual(table["rows"][0]["x"], "<b>")          # a string: escaped where it's drawn
        self.assertEqual(stats["items"][0]["tone"], "")
        self.assertEqual(check["groups"][0]["items"], [{"text": "Wean 108", "note": "", "ref": None, "say": "Done: Wean 108"}])

    def test_what_is_wrong_is_said_so_the_model_can_send_it_again(self):
        self.assertIn("type must be one of", blocks.show([{"type": "video"}])["error"])
        self.assertIn("error", blocks.show([]))
        self.assertIn("finite", blocks.show([{"type": "stats", "items": [{"label": "x", "value": float("inf")}]}])["error"])
        self.assertIn("a number", blocks.show([{"type": "bars", "items": [{"label": "x", "value": "lots"}]}])["error"])
        bad_ref = blocks.checked([{"type": "record", "fields": [{"label": "a", "value": 1}],
                                   "ref": {"kind": "../x", "id": "1"}}])[0][0]
        self.assertIsNone(bad_ref["ref"])
        many = blocks.show([{"type": "stats", "items": [{"label": "n", "value": i}]} for i in range(9)])
        self.assertEqual(many["shown"], blocks.MAX_BLOCKS)
        self.assertIn("first 6", many["problems"][0])

    def test_it_answers_the_model_briefly_and_the_panel_draws_it_from_what_was_sent(self):
        sent = {"blocks": [{"type": "stats", "items": [{"label": "n", "value": 3}]}]}
        answer = tools.call_tool(None, "show", sent)
        self.assertEqual(answer["shown"], 1)
        self.assertNotIn("blocks", answer)
        self.assertEqual(kinds(blocks.for_result("show", sent, answer)), ["stats"])


class InThePanel(PanelBase):
    def test_a_tools_answer_is_drawn_under_its_step_and_again_when_opened(self):
        code = uniq("C")
        self.make_cage(self.m, code, purpose="Breeding")
        self.script([call("c1", "get", path=f"cages/{code}")], say("Cage is empty."))
        self.model(self.m)
        cid, out = self.ask(self.m, f"cage {code}?")
        [block] = [e for e in out["events"] if e["kind"] == "block"]
        self.assertEqual((block["call"], block["type"], block["title"]), ("c1", "record", f"Cage {code}"))
        order = [e["kind"] for e in out["events"]]
        self.assertLess(order.index("tool_done"), order.index("block"))
        shown = self.m.get(f"/ai/conversations/{cid}").get_json()["conversation"]["messages"]
        self.assertEqual([m["role"] for m in shown], ["user", "step", "block", "assistant"])
        self.assertEqual(shown[2]["title"], f"Cage {code}")

    def test_show_draws_what_the_model_put_together(self):
        model = self.script([call("c1", "show", blocks=[{"type": "bars", "title": "Litters", "items": [
            {"label": "L-12", "value": 6}, {"label": "L-13", "value": 4}]}])], say("L-12 was bigger."))
        self.model(self.m)
        cid, out = self.ask(self.m, "compare the litters")
        [block] = [e for e in out["events"] if e["kind"] == "block"]
        self.assertEqual([i["value"] for i in block["items"]], [6, 4])
        self.assertIn('"shown": 1', model.seen[1][-1]["content"])
        shown = self.m.get(f"/ai/conversations/{cid}").get_json()["conversation"]["messages"]
        self.assertEqual([m["role"] for m in shown], ["user", "step", "block", "assistant"])

    def test_the_panel_is_told_not_to_copy_out_what_is_drawn(self):
        prompt = agent.system_prompt({})
        self.assertIn("never list its records or numbers again", prompt)
        self.assertIn("call show", prompt)

    def test_a_tool_done_with_nothing_to_draw_draws_nothing(self):
        with mock.patch.object(feed, "emit") as emit:
            agent._tool_done(1, {"id": "c1", "name": "lab_overview", "arguments": {}}, {"due_today": DUE["due"]})
            agent._tool_done(1, {"id": "c2", "name": "get", "arguments": {}}, {"error": "no such cage"})
        self.assertEqual([c.args[1] for c in emit.call_args_list], ["tool_done", "tool_done"])


class OnlyInThePanel(ApiBase):
    def mcp(self, token, method, params=None):
        from app.app import app
        r = app.test_client().post("/api/v1/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
                                   headers={"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return r.get_json()

    def test_show_is_offered_to_the_panels_cli_and_to_no_other_assistant(self):
        from app.db import SessionLocal
        from tests.base import user_id
        own = self.token(self.m, scope="read")
        names = [t["name"] for t in self.mcp(own, "tools/list")["result"]["tools"]]
        self.assertNotIn("show", names)
        self.assertIn("error", self.mcp(own, "tools/call", {"name": "show", "arguments": {"blocks": []}}))
        with SessionLocal() as s:
            tid, raw = agent._make_token(s, user_id(self.member), "")
        self.addCleanup(execute, "delete from api_tokens where id=?", tid)
        listed = {t["name"]: t for t in self.mcp(raw, "tools/list")["result"]["tools"]}
        self.assertTrue(listed["show"]["annotations"]["readOnlyHint"])
        answer = self.mcp(raw, "tools/call", {"name": "show", "arguments": {
            "blocks": [{"type": "stats", "items": [{"label": "n", "value": 1}]}]}})["result"]
        self.assertFalse(answer["isError"])


class InChinese(unittest.TestCase):
    """What a block says is English, said in the page's language by the panel
    (t(), translations/zh/js-ai.json): each word it may say has its Chinese."""

    def test_every_word_a_block_or_the_panel_says_has_its_chinese(self):
        zh = json.loads((ROOT / "app/translations/zh/js-ai.json").read_text(encoding="utf-8"))
        said = set()
        for path in ("packages/biofamily-ai/biofamily_ai/ui/ai-blocks.js", "packages/biofamily-ai/biofamily_ai/ui/ai-text.js", "packages/biofamily-ai/biofamily_ai/ui/ai-attach.js",
                     "packages/biofamily-ai/biofamily_ai/ui/ai-proposal.js", "app/static/ai-panel.js"):
            src = (ROOT / path).read_text(encoding="utf-8")
            said |= set(re.findall(r"\bt\('((?:[^'\\]|\\.)+)'", src))
        source = (ROOT / "app/ai_blocks.py").read_text(encoding="utf-8")
        # Titles, column labels, groups and stats labels: the quoted words the builders give.
        said |= set(re.findall(r'\("[a-z_]+", "([^"]+)", "(?:text|number|date|status|record|sex)"\)', source))
        said |= set(re.findall(r'"(?:title|label|chips_label)": "([^"{]+)"', source))
        said |= set(re.findall(r'_table\("([^"]+)"', source))
        said |= {label for _k, label, _t in blocks.DUE_GROUPS}
        missing = sorted(w.replace("\\'", "'") for w in said if w.replace("\\'", "'") not in zh)
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()

"""The page of six questions and the page of trials, as Grafana imports them."""

import isolation  # noqa: F401
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_dashboard import balanced  # noqa: E402
from workshop import events  # noqa: E402
from workshop.boardview import WORK  # noqa: E402
from workshop.features import verdict, week_figures  # noqa: E402

TELEMETRY = Path(__file__).resolve().parents[3] / "telemetry"
ACTIONS = {
    "Do we finish more?": "read the next panel",
    "Where does the time go?": "file a fix for the first",
    "Why is work sent back?": "change the prompt of the step that causes most",
    "What stops for me?": "change the setting or automate the answer",
    "What does a merge cost?": "try a cheaper model on the dearest step",
    "Which trial wins?": "keep the winner and end the trial",
}


def page(name):
    return json.loads((TELEMETRY / f"{name}-dashboard.json").read_text(encoding="utf-8"))


QUESTIONS, TRIALS = page("questions"), page("trials")
LAST, *SIX = QUESTIONS["panels"]
EXPRS = [t["expr"] for p in [*QUESTIONS["panels"], *TRIALS["panels"]] for t in p["targets"]]


def shown(panel, name):
    """The settings of one column."""
    return next({one["id"]: one["value"] for one in o["properties"]} for o in panel["fieldConfig"]["overrides"] if o["matcher"]["options"] == name)


def colours(panel, name):
    return {value: one["color"] for value, one in shown(panel, name)["mappings"][0]["options"].items()}


class Pages(unittest.TestCase):
    def test_six_questions_each_with_its_action_in_view(self):
        self.assertEqual([p["title"] for p in SIX], list(ACTIONS))
        for panel, action in zip(SIX, ACTIONS.values(), strict=True):
            with self.subTest(panel["title"]):
                self.assertIn(action, panel["fieldConfig"]["overrides"][0]["properties"][0]["value"])
                self.assertIn(action, panel["description"])

    def test_it_fits_one_screen_with_at_most_five_rows_a_panel(self):
        self.assertLessEqual(max(p["gridPos"]["y"] + p["gridPos"]["h"] for p in QUESTIONS["panels"]), 22)
        for panel in [*QUESTIONS["panels"], *TRIALS["panels"]]:
            self.assertLessEqual(len(panel["targets"]), 5)

    def test_each_query_takes_the_newest_line_of_one_machine_and_does_no_sum(self):
        for panel in [*QUESTIONS["panels"], *TRIALS["panels"]]:
            for target in panel["targets"]:
                with self.subTest(target["expr"]):
                    self.assertTrue(target["expr"].startswith('{service_name="workshop"} | host="$host"'))
                    self.assertEqual((target["maxLines"], target["direction"], target["queryType"]), (1, "backward", "range"))
                    self.assertTrue(balanced(target["expr"]))
                    self.assertNotRegex(target["expr"], r"_over_time|unwrap|\b(sum|avg|topk|quantile|add|sub|mul|div|addf|subf|mulf|divf)\b")
            self.assertLessEqual({t["id"] for t in panel["transformations"]}, {"extractFields", "merge", "organize", "filterFieldsByName"})
        for found in (QUESTIONS, TRIALS):
            host = found["templating"]["list"][0]
            self.assertEqual((host["name"], host["multi"], host["includeAll"]), ("host", False, False))

    def test_the_panels_read_every_row_and_only_fields_that_are_sent(self):
        read = [tuple(re.search(rf'\| {name}="([^"]*)"', expr)[1] for name in ("question", "row")) for expr in EXPRS if "week_figure" in expr]
        self.assertEqual(read, [(one["question"], str(one["row"])) for one in week_figures.rows([], 0, WORK)])
        for kind in ("week_figure", "trial_verdict"):
            event = events.table()[kind]
            sent = {name for name, one in (event.required | event.optional).items() if one.mark}
            made = {"cost", "minutes", "later_bugs", "fact", "said", "main", "trial", "figure"}  # by label_format, in the query itself
            for expr in (expr for expr in EXPRS if f'type="{kind}"' in expr):
                used = set(re.findall(r"\{\{[^}]*?\.(\w+)", expr)) | set(re.search(r"keep (.*)$", expr)[1].split(", "))
                self.assertLessEqual(used - made, sent, expr)

    def test_the_line_at_the_top_is_the_last_event_of_any_type(self):
        self.assertEqual({t["expr"] for t in LAST["targets"]}, {'{service_name="workshop"} | host="$host"'})
        self.assertEqual((LAST["timeFrom"], LAST["fieldConfig"]["defaults"]["noValue"], LAST["gridPos"]["y"]), ("14d", "No event in the last 14 days", 0))

    def test_only_worse_is_amber_and_too_few_is_grey(self):
        for panel in SIX[:5]:
            found = colours(panel, "state")
            self.assertEqual(found, {"worse": "orange", "not worse": "transparent", "too few merges to judge": "#6e7079", "not judged": "transparent"})
            self.assertEqual(shown(panel, "state")["mappings"][0]["options"][week_figures.FEW]["text"], "Too few merges to judge")
        found = colours(SIX[5], "verdict")
        self.assertEqual({name for name, colour in found.items() if colour == "transparent"}, {verdict.EARLY})
        self.assertEqual(found.keys(), {verdict.KEEP, verdict.DROP, verdict.SAME, verdict.EARLY})

    def test_the_trials_panel_opens_one_trial_picked_from_a_list(self):
        self.assertIn("/d/workshop-trials?var-host=${host:percentencode}&var-trial=${__value.text:percentencode}", shown(SIX[5], "trial_name")["links"][0]["url"])
        self.assertEqual(TRIALS["uid"], "workshop-trials")
        picker = TRIALS["templating"]["list"][1]
        self.assertEqual((picker["query"]["type"], picker["query"]["label"], picker["multi"]), (2, "trial_name", False))  # 2 lists the values of a field
        self.assertIn('host="$host" | type="trial_verdict"', picker["query"]["stream"])
        text = " ".join(t["expr"] for p in TRIALS["panels"] for t in p["targets"])
        for name in ("verdict", "runs_to_come", *(f"{arm}_{figure}" for arm in verdict.ARMS for figure in verdict.PAIRED)):
            self.assertIn(f".{name} ", text)

    def test_both_pages_link_to_the_two_old_dashboards(self):
        old = {f"/d/{page(name)['uid']}" for name in ("delivery", "claude-code")}
        for found in (QUESTIONS, TRIALS):
            self.assertLessEqual(old, {link["url"] for link in found["links"]})


if __name__ == "__main__":
    unittest.main()

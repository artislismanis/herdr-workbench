import isolation  # noqa: F401
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fakes import Case, to_draft  # noqa: E402

OFF = "CLAUDE_CODE_DISABLE_ADVISOR_TOOL"
LEAD = "ws-fd420d-de-1"


class SharedNamedAgent(Case):
    """A live session reads a `1` written to the local settings, and keeps it after the key goes. Its own --settings file beats it."""

    def setUp(self):
        super().setUp()
        live, self.seen = {}, []  # live: agent -> [its own flag sets the key, it has lost the advisor]
        start, keep, prompt = self.tools.start_agent, self.tools.keep_settings, self.tools.prompt

        def wrote(launch):
            if launch and launch.settings["env"].get(OFF) == "1":
                for agent in live.values():
                    agent[1] = agent[1] or not agent[0]

        def start_agent(name, *args, **kwargs):
            start(name, *args, **kwargs)
            launch, handover = self.tools.launches[name], self.tools.handovers[-1]
            own = launch.settings["env"].get(OFF)
            live[name] = [own is not None, own == "1"]
            wrote(launch.handed_over() if handover else launch)

        def keep_settings(*args, **kwargs):
            done = keep(*args, **kwargs)
            wrote(self.tools.kept_launches[-1])
            return done

        def prompted(name, text):
            if name == LEAD:
                self.seen.append(live[name][1])
            return prompt(name, text)

        self.tools.start_agent, self.tools.keep_settings, self.tools.prompt = start_agent, keep_settings, prompted

    def test_it_keeps_its_advisor_past_a_fresh_step(self):
        pipeline = to_draft()
        pipeline["steps"][0]["advisor"] = "opus"
        run = self.engine.start("repo", "DE-1", self.root, "main", pipeline, self.source)
        run = self.finish_agent(run, LEAD, "tasks", "VERDICT: READY\n")
        run = self.finish_agent(run, run.step_agent, "implement")
        self.finish_agent(run, f"{LEAD}-ai-review-1", "ai-review", "VERDICT: PASS\n")
        self.assertNotIn(OFF, self.tools.launches[LEAD].settings["env"])  # a named step gets no key, so your own switch holds
        self.assertEqual(self.seen, [False, False])  # planning, then the self-review brief


if __name__ == "__main__":
    unittest.main()

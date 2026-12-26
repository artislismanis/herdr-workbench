"""Numbers across every run, from the one event log. Cost is copied there at step end, so this outlives worktrees and transcripts."""

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from statistics import median
from typing import Any

from . import features
from .boardview import WORK, Work, working
from .engine_base import OUTLINE
from .engine_planning import DEPTHS, TOPIC_STEP
from .events import came_back, ended_as
from .findings import OUTCOMES
from .learn import ledger
from .outcomes import Merged, merged_prs
from .pipeline import INTERVIEW, PREPARES, RISKS, SIZES, WRITE
from .reason_codes import kind_of, wait_in_stops
from .shadow import claims
from .usage import spent_at

def _count(spent: list[dict[str, Any]]) -> int:
    """How many rounds these are. A check of a review's findings costs money but is no round."""
    return sum(not e.get("check") for e in spent)


def _totals(spent: list[dict[str, Any]]) -> dict[str, Any]:
    """What some rounds added up to. A round with no price counts as unpriced, not as 0."""
    priced = [e["usd"] for e in spent if e["usd"] is not None]
    return {"rounds": _count(spent), "tokens_in": sum(e["tokens_in"] for e in spent), "tokens_out": sum(e["tokens_out"] for e in spent), "minutes": sum(e["minutes"] for e in spent), "usd": sum(priced), "unpriced": len(priced) < len(spent)}


def _table(title: str, rows: dict[str, list[dict[str, Any]]]) -> list[str]:
    lines = [title]
    for name, spent in sorted(rows.items()):
        t = _totals(spent)
        cost = f"${t['usd']:.2f}" + (" plus unpriced" if t["unpriced"] else "")
        lines.append(f"  {name}: {t['rounds']} rounds, {t['tokens_in']:,} tokens in, {t['tokens_out']:,} out, {t['minutes']:.1f} min, {cost}")
    return lines


TALKED = {"requirements", "design", "grill-plan", *(id for id, (step, _) in PREPARES.items() if step == INTERVIEW)}  # the talks a draft can turn into, or a later prepare runs. The first three are in old logs, as is `draft-plan`
DRAFTED = {"draft-plan", *(id for id, (step, _) in PREPARES.items() if step == WRITE)}
PR_RUN = re.compile(r"(?:ci|conflict|reply)-(\d+)")  # a run on the PR, keyed by its number


def _drafted(events: list[dict[str, Any]]) -> set[tuple[str, str]]:
    """The work items a draft prepared, as its step is what ran."""
    return {(e["repo"], e["key"].removeprefix("prep-")) for e in events if e.get("step") in DRAFTED}


def _staged(events: list[dict[str, Any]]) -> set[tuple[str, str]]:
    """The work items prepare-staged prepared, as its outline step is what ran."""
    return {(e["repo"], e["key"].removeprefix("prep-")) for e in events if e.get("step") == OUTLINE}


def _by_size(events: list[dict[str, Any]]) -> list[str]:
    """What preparing cost at each size, beside how often delivery's tasks step found the work item too unclear to build."""
    sizes: dict[tuple[str, str], str] = {}
    rounds: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    blocked, drafted = set(), _drafted(events)
    for e in events:
        work_item = (e["repo"], e["key"].removeprefix("prep-"))
        if e["type"] == "sized" and e["key"].startswith("prep-"):
            sizes[work_item] = e["size"]  # the last one, as you can choose again
        elif e["type"] == "spent" and e["key"].startswith("prep-"):
            rounds[work_item].append(e)
        elif e["type"] == "step" and e["step"] == "tasks" and e.get("verdict") == "BLOCKED":
            blocked.add(work_item)
    talked = {(e["repo"], e["key"].removeprefix("prep-")) for e in events if e.get("step") in TALKED}
    how = {t: ", drafted then talked" if t in talked else ", drafted" for t in drafted} | dict.fromkeys(_staged(events), ", staged")
    lines = []
    for size, kind in ((size, kind) for size in (*SIZES, "unsized") for kind in ("", ", drafted", ", drafted then talked", ", staged")):
        if work_items := [t for t in sizes.keys() | rounds.keys() if (sizes.get(t, "unsized"), how.get(t, "")) == (size, kind)]:
            spent = [e for t in work_items for e in rounds.get(t, [])]
            unpriced = " plus unpriced" if any(e["usd"] is None for e in spent) else ""
            lines.append(f"  {size}{kind}: {len(work_items)} work items, ${sum(e['usd'] or 0 for e in spent) / len(work_items):.2f} each{unpriced}, {len(blocked & set(work_items))} with tasks BLOCKED")
    return ["Prepare cost by size:", *lines] if lines else []


def _by_depth(events: list[dict[str, Any]]) -> list[str]:
    """What a staged sub-topic cost and took at each depth. A settled one runs no step, so it has no line."""
    rounds: dict[str, dict[tuple[str, str, str], list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for e in events:
        if e["type"] == "spent" and e["key"].startswith("prep-") and (step := TOPIC_STEP.fullmatch(e["step"])):
            rounds[step[1]][e["repo"], e["key"], e["step"]].append(e)
    lines = []
    for depth in (d for d in DEPTHS if d in rounds):
        topics, spent = len(rounds[depth]), [e for each in rounds[depth].values() for e in each]
        unpriced = " plus unpriced" if any(e["usd"] is None for e in spent) else ""
        lines.append(f"  {depth}: {topics} sub-topics, ${sum(e['usd'] or 0 for e in spent) / topics:.2f} each{unpriced}, {sum(e['minutes'] for e in spent) / topics:.1f} min each")
    return ["Prepare cost by sub-topic depth:", *lines] if lines else []


def outside_by_split(splits: list[dict[str, Any]], events: list[dict[str, Any]]) -> list[int]:
    """For each split whose parts all have a count, the files outside the plan added up over its parts. The latest count of a work item stands."""
    counted = {(e["repo"], e["key"]): e["outside"] for e in events if e["type"] == "files_outside_plan"}
    runs = ([(e["repo"], key) for key in [e["key"].removeprefix("prep-"), *e["parts"]]] for e in splits if isinstance(e["parts"], list))
    return [sum(counted[run] for run in group) for group in runs if all(run in counted for run in group)]


def _outside_plan(events: list[dict[str, Any]]) -> list[str]:
    if not (found := outside_by_split([e for e in events if e["type"] == "split"], events)):
        return []
    return [f"Files outside a split's plan: median {median(found):g}, max {max(found)} ({len(found)} splits)"]


def _split(rounds: list[dict[str, Any]], work_items: int) -> list[str]:
    """Each step's cost as three factors, so a change in spend says whether it's more rework, more context or a dearer price."""
    by_step = defaultdict(list)
    for e in rounds:
        by_step[e["step"]].append(e)
    lines = ["Cost split by step, finished work items:"]
    for name, spent in sorted(by_step.items()):
        if not _count(spent):
            continue  # a scorer's grades are no rounds to split
        priced = [e for e in spent if e["usd"] is not None]
        tokens = sum(e["tokens_in"] + e["tokens_out"] for e in spent)
        priced_tokens = sum(e["tokens_in"] + e["tokens_out"] for e in priced)
        price = "unpriced"
        if priced:
            price = f"${sum(e['usd'] for e in priced) / max(priced_tokens, 1) * 1_000_000:.2f} per million tokens" + ("" if len(priced) == len(spent) else ", plus unpriced")
        lines.append(f"  {name}: {_count(spent) / work_items:.2f} rounds per work item × {tokens / max(_count(spent), 1):,.0f} tokens per round × {price}")
    return lines


def _cache_writes(rounds: list[dict[str, Any]]) -> list[str]:
    by_step: dict[str, Counter[str]] = defaultdict(Counter)
    for e in rounds:
        if "cache_write_5m" in e:  # rounds from before it was recorded would read as none written
            by_step[e["step"]].update({k: e[k] for k in ("tokens_in", "cache_write_5m", "cache_write_1h")})
    lines = []
    for name, n in sorted(by_step.items()):
        if total := n["tokens_in"]:
            short, long = n["cache_write_5m"], n["cache_write_1h"]
            lines.append(f"  {name}: {(short + long) / total:.0%} of input (5m {short / total:.0%}, 1h {long / total:.0%})")
    return ["Cache writes by step:", *lines] if lines else []


def _setup(rounds: list[dict[str, Any]]) -> list[str]:
    by_step: dict[str, dict[bool, list[int]]] = defaultdict(lambda: {False: [], True: []})
    for e in rounds:
        if "setup_tokens" in e:
            by_step[e["step"]][e.get("launch") == "trimmed"].append(e["setup_tokens"])
    lines = [f"  {name}: " + ", ".join(f"{sum(n) / len(n):,.0f} {label} ({len(n)})" for after, label in ((False, "before"), (True, "after")) if (n := sides[after])) for name, sides in sorted(by_step.items())]
    return ["Setup tokens by step:", *lines] if lines else []


def _peak_context(events: list[dict[str, Any]]) -> list[str]:
    """How full each agent step's context got, over the times it ended. A step that ran no agent, or from before it was recorded, has none."""
    by_step = defaultdict(list)
    for e in events:
        if e["type"] == "step" and "peak_context" in e:
            by_step[e["step"]].append(e["peak_context"])
    lines = [f"  {name}: median {median(n):,.0f}, max {max(n):,} ({len(n)})" for name, n in sorted(by_step.items())]
    return ["Peak context by step, input tokens:", *lines] if lines else []


def _waits(events: list[dict[str, Any]], work: Work) -> list[tuple[float, bool]]:
    """From each stop to the first thing you did about it: the working seconds, and whether all of it was out of hours."""
    stopped: dict[tuple[str, str], float] = {}
    found = []
    for e in events:
        run = (e["repo"], e["key"])
        if e.get("held_as", e["type"]) in ("stop", "wait", "finished"):
            stopped[run] = spent_at(e)
        elif e["type"] in ("lead_answered", "lead_retried", "merged") or ended_as(e) in ("merged", "released", "dropped"):  # it moved on without you
            stopped.pop(run, None)
        elif e["type"] == "intervened" and run in stopped:
            start, end = stopped.pop(run), spent_at(e)
            waited = working(start, end, work)
            found.append((waited, end > start and not waited))
    return found


def _work_items(events: list[dict[str, Any]]) -> set[tuple[str, str]]:
    # Neither chat checks nor the Operator's looks for standing decisions, logged under workshop/lead, are a work item.
    ran = [e for e in events if not (e.get("check") and e.get("step") in ("size", "risk"))]  # a rating alone makes no work item
    return {(e["repo"], e["key"].removeprefix("prep-")) for e in ran if e["repo"] != "chat" and (e["repo"], e["key"]) != ("workshop", "lead")}


def _intervention_figures(events: list[dict[str, Any]], work: Work) -> tuple[dict[str, Any], int]:
    """How often you stepped in, where, and how long stops waited for you. Also how many of those waits were wholly out of hours."""
    acted = [e for e in events if e["type"] == "intervened"]
    if not acted:
        return {"count": 0, "per_ticket": 0, "where": {}, "median_wait_minutes": None, "stops_measured": 0}, 0
    # Nothing was recorded before the first one, so work items that were over by then would only dilute the figure.
    since = events[events.index(acted[0]):]
    work_items = len(_work_items([e for e in since if e["type"] in ("spent", "intervened")]))
    where = Counter(f"{e['what']} at {e['step']}" if e["step"] else e["what"] for e in acted)
    waits = _waits(events, work)
    found = {"count": len(acted), "per_ticket": len(acted) / work_items, "where": dict(where.most_common()), "median_wait_minutes": median(waited for waited, _ in waits) / 60 if waits else None, "stops_measured": len(waits)}
    return found, sum(out for _, out in waits)


def _interventions(events: list[dict[str, Any]], work: Work) -> list[str]:
    found, out_of_hours = _intervention_figures(events, work)
    if not found["count"]:
        return []
    lines = [f"Interventions per work item: {found['per_ticket']:.2f} ({found['count']} in all)"]
    lines += ["Where you stepped in:", *(f"  {n} x {what}" for what, n in list(found["where"].items())[:5])]
    if found["stops_measured"]:
        lines.append(f"Median wait on you: {found['median_wait_minutes']:.0f} min of working time, over {found['stops_measured']} stops, {out_of_hours} of them wholly out of hours")
    return lines


def _board_figures(events: list[dict[str, Any]]) -> dict[str, Any]:
    """What you did on the board, from its own events. Each figure comes with the count it rests on."""
    answers = [e for e in events if e["type"] == "board_ask" and e["what"] == "answered"]
    waits = [e["waited"] for e in answers if e["waited"] is not None]
    offered = [e for e in answers if e["options"]]  # a card with only a talk has no recommendation to take
    sessions = [e for e in events if e["type"] == "board_session"]
    opened = sum(e["what"] == "opened" for e in sessions)
    firsts = [e["seconds"] for e in sessions if e["what"] == "acted"]
    return {
        "answers": len(answers),
        "median_seconds_to_answer": median(e["took"] for e in answers) if answers else None,
        "answers_with_a_wait": len(waits),
        "median_seconds_waited": median(waits) if waits else None,
        "answers_offering_options": len(offered),
        "took_first": sum(e["chose"] in ("first", "recommended") for e in offered),
        "reports_per_answer": sum(e["reports"] for e in answers) / len(answers) if answers else None,
        "sessions": opened,
        "first_actions": len(firsts),
        "median_seconds_to_first_action": median(firsts) if firsts else None,
        "tabs_per_session": sum(e["what"] == "tab" for e in sessions) / opened if opened else None,
    }


def _board(events: list[dict[str, Any]]) -> list[str]:
    found = _board_figures(events)
    lines = []
    if found["answers"]:
        lines += [
            f"Board, seconds from a card opening to your answer: median {found['median_seconds_to_answer']:.0f} ({found['answers']} answers)",
            f"Board, seconds from the stop to your answer: median {found['median_seconds_waited']:.0f} ({found['answers_with_a_wait']} answers)" if found["answers_with_a_wait"] else "",
            f"Board, answers that took the first option: {found['took_first']} of {found['answers_offering_options']}" if found["answers_offering_options"] else "",
            f"Board, reports opened per answered ask: {found['reports_per_answer']:.2f} ({found['answers']} answers)",
        ]
    if found["first_actions"]:
        lines.append(f"Board, seconds to your first action in a session: median {found['median_seconds_to_first_action']:.0f} ({found['first_actions']} sessions)")
    if found["sessions"]:
        lines.append(f"Board, tabs visited per session: {found['tabs_per_session']:.2f} ({found['sessions']} sessions)")
    return list(filter(None, lines))


def _ruled(events: list[dict[str, Any]]) -> list[str]:
    if not (rules := _rules(events)):
        return []
    return [f"Retried by rule, before reaching you: {sum(rules.values())}", *(f"  {n} x {rule}" for rule, n in rules.items())]


def _skipped(events: list[dict[str, Any]]) -> list[str]:
    steps = Counter(e["step"] for e in events if e["type"] == "review_skipped")
    if not steps:
        return []
    return [f"Reviews skipped, nothing changed since they passed: {steps.total()}", *(f"  {n} x {step}" for step, n in steps.most_common())]


def _outcome(after: list[dict[str, Any]], step: str, head: str) -> str:
    """What you did with what a shadow verdict judged: unchanged, changed, restacked, or nothing yet."""
    if step != "handover":
        said = {e["what"] for e in after if e["type"] == "intervened" and e["step"] == step}
        return "changed" if "reject" in said else "unchanged" if "approve" in said else ""
    moved = False
    for e in after:  # the first merge decides, as dropping a run that's merged changes none of its code
        if e["type"] == "rework" or ended_as(e) == "dropped":
            return "changed"
        moved = moved or e["type"] == "restacked"
        if e["type"] == "merged":
            if moved:
                return "restacked"  # the head moved without the code changing
            return ("unchanged" if e["head"] == head else "changed") if e.get("head") else ""
    return ""


def shadow_verdicts(events: list[dict[str, Any]]) -> Iterator[tuple[str, str, dict[str, Any], str]]:
    """The first verdict at each gate and at handover of each claim, once you've acted on it: repo, key, event, and `matched`, `false`, `missed` or `restacked`."""
    for (repo, key), attempts in claims(events).items():
        for attempt in attempts:
            seen = set()
            for n, e in enumerate(attempt):
                if e["type"] != "shadow" or e["step"] in seen:
                    continue
                seen.add(e["step"])
                outcome = _outcome(attempt[n + 1 :], e["step"], e.get("head", ""))
                if outcome == "restacked":
                    yield repo, key, e, outcome
                elif outcome:
                    passed, changed = e["verdict"] == "passes", outcome == "changed"
                    yield repo, key, e, "false" if passed and changed else "missed" if not passed and not changed else "matched"


def _shadow(events: list[dict[str, Any]]) -> list[str]:
    """The shadow verdict beside what you did, from the first at each gate and the first handover of each claim."""
    judged: dict[str, dict[str, Counter[str]]] = {"handovers": defaultdict(Counter), "gates": defaultdict(Counter)}
    false, saved, restacked = [], Counter(), 0
    for attempts in claims(events).values():
        for attempt in attempts:
            latest: dict[str, str] = {}
            for e in attempt:
                if e["type"] == "intervened":
                    # An approval or your-review that a passing verdict would have saved you.
                    step = e["step"] if e["what"] == "approve" else "handover" if e["what"] == "your-review" else ""
                    if latest.get(step) == "passes":
                        saved[f"{e['what']} at {e['step']}" if e["step"] else e["what"]] += 1
                elif e["type"] == "shadow":
                    latest[e["step"]] = e["verdict"]
    for repo, key, e, found in shadow_verdicts(events):
        if found == "restacked":
            restacked += 1
            continue
        judged["handovers" if e["step"] == "handover" else "gates"][e["source"]].update(["judged", found])
        if found == "false":
            false.append(f"  {repo}/{key} at {e['step']} ({e['source']})")
    lines = []
    if any(judged.values()):
        lines += ["Shadow false approvals, passed and then changed by you:", *false] if false else ["Shadow false approvals: none"]
    for what, sources in judged.items():
        if sources:
            lines.append(f"Shadow verdict on {what}, by source:")
            lines += [f"  {source}: {n['judged']} judged, {n['matched']} matched, {n['false']} false approvals, {n['missed']} missed savings" for source, n in sorted(sources.items())]
    if restacked:
        lines.append(f"Shadow handovers left out, as a restack moved the head: {restacked}")
    if saved:
        lines += [f"Interventions an automatic approval would have saved: {saved.total()}", *(f"  {n} x {what}" for what, n in saved.most_common())]
    return lines


def _risk_figures(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Each work item's rated risk against the one its last passing review gave. Ratings nobody made, which fell back to the default, are counted apart."""
    rated: dict[tuple[str, str], tuple[str, bool]] = {}
    reviewed: dict[tuple[str, str], str] = {}
    for e in events:
        work_item = (e["repo"], e["key"].removeprefix("prep-"))
        if e["type"] == "rated":
            rated[work_item] = (e["risk"], e["by"] == "default")  # the last one, as `Store.rated` reads it
        elif e["type"] == "shadow" and e["step"] == "handover" and (reviewer := e.get("reviewer")):
            reviewed[work_item] = reviewer["risk"]
    compared: dict[tuple[bool, str], Counter[str]] = defaultdict(Counter)
    for work_item, (risk, default) in rated.items():
        if work_item in reviewed:
            gap = RISKS.index(reviewed[work_item]) - RISKS.index(risk)
            compared[default, risk].update(["compared", "too_low" if gap > 0 else "too_high" if gap < 0 else "matched"])
    tables = {name: {risk: {k: n[k] for k in ("compared", "matched", "too_low", "too_high")} for risk in RISKS if (n := compared.get((default, risk)))} for name, default in (("rated", False), ("by_default", True))}
    return {**tables, "not_reviewed": len(rated.keys() - reviewed.keys())}


def _risk(events: list[dict[str, Any]]) -> list[str]:
    found = _risk_figures(events)
    lines = [f"  {risk}{apart}: {n['compared']} compared, {n['matched']} matched, {n['too_low']} rated too low, {n['too_high']} rated too high" for name, apart in (("rated", ""), ("by_default", ", by default")) for risk, n in found[name].items()]
    if found["not_reviewed"]:
        lines.append(f"  Rated, not yet reviewed: {found['not_reviewed']}")
    return ["Rated risk against what review found:", *lines] if lines else []


def _finding_figures(events: list[dict[str, Any]]) -> dict[str, dict[str, dict[str, Any]]]:
    """What became of the review's findings: by kind, by the model that raised them and by the month they were settled. The share fixed is the precision signal, and the share disputed or dropped is the noise."""
    found = [e for e in events if e["type"] == "finding"]
    tables: dict[str, dict[str, dict[str, Any]]] = {}
    for name, key in (("by_kind", lambda e: e["kind"]), ("by_model", _model_of), ("by_month", lambda e: e["at"][:7])):
        tables[name] = {}
        for row, some in sorted(_by(found, key).items()):
            n = Counter(e["outcome"] for e in some)
            tables[name][row] = {"total": len(some), **{outcome: n[outcome] for outcome in OUTCOMES}, "fixed_share": round(n["fixed"] / len(some), 4), "noise_share": round((n["disputed"] + n["dropped"]) / len(some), 4)}
    return tables


def _findings(events: list[dict[str, Any]]) -> list[str]:
    lines = []
    for name, rows in _finding_figures(events).items():
        if rows:
            lines.append(f"Findings {name.replace('_', ' ')}:")
            lines += [f"  {row}: {n['total']} findings, {', '.join(f'{n[o]} {o}' for o in OUTCOMES)}; {n['fixed_share']:.0%} fixed, {n['noise_share']:.0%} disputed or dropped" for row, n in rows.items()]
    return lines


def _score_figures(events: list[dict[str, Any]]) -> dict[str, dict[str, dict[str, Any]]]:
    """Each scorer's grades by repo, step model and week, apart as their scales differ."""
    tables: dict[str, dict[str, dict[str, Any]]] = {}
    for scorer, scored in sorted(_by([e for e in events if e["type"] == "scored"], lambda e: e["scorer"]).items()):
        tables[scorer] = {}
        for name, key in (("by_repo", _repo_of), ("by_model", lambda e: e["step_model"] or "not recorded"), ("by_week", lambda e: e["week"])):
            tables[scorer][name] = {}
            for row, some in sorted(_by(scored, key).items()):
                passed = sum(e["passed"] for e in some)
                tables[scorer][name][row] = {"scored": len(some), "passed": passed, "pass_share": round(passed / len(some), 4), "mean_score": round(sum(e["score"] for e in some) / len(some), 4)}
    return tables


def _scores(events: list[dict[str, Any]]) -> list[str]:
    lines = []
    for scorer, tables in _score_figures(events).items():
        for name, rows in tables.items():
            lines.append(f"Scores from {scorer} {name.replace('by_model', 'by step model').replace('_', ' ')}:")
            lines += [f"  {row}: {n['scored']} scored, {n['passed']} passed ({n['pass_share']:.0%}), mean score {n['mean_score']:.2f}" for row, n in rows.items()]
    return lines


def _counted_for(merges: list[Merged], e: dict[str, Any]) -> Merged:
    """A work item that merged twice: an event counts for the next merge after it, or else the last."""
    return merges[0] if len(merges) == 1 else next((m for m in merges if m.at >= spent_at(e)), merges[-1])


def _merges(events: list[dict[str, Any]]) -> list[Merged]:
    """Each merged PR with its cost: its work item's delivery and preparing, and the runs on the PR."""
    found = merged_prs(events)
    by_work_item, by_pr = defaultdict(list), {}
    for m in found:
        by_work_item[m.repo, m.key].append(m)
        by_pr[m.repo, m.pr.rstrip("/").rsplit("/", 1)[-1]] = m
    for e in events:
        if e["type"] != "spent":
            continue
        if fix := PR_RUN.fullmatch(e["key"]):
            if m := by_pr.get((e["repo"], fix[1])):
                m.spent.append(e)
        elif rounds := by_work_item.get((e["repo"], e["key"].removeprefix("prep-"))):
            _counted_for(rounds, e).spent.append(e)
    return found


def _send_back_figures(events: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """By the Monday of each week of merges: the work items merged, and the send-backs a step made over every attempt at them."""
    by_work_item: dict[tuple[str, str], list[Merged]] = defaultdict(list)
    weeks: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for m in merged_prs(events):
        by_work_item[m.repo, m.key].append(m)
        weeks[_week(m.at)].add((m.repo, m.key))
    sent = Counter(_week(_counted_for(merges, e).at) for e in _machine_send_backs(events) if (merges := by_work_item.get((e["repo"], e["key"]))))
    return {week: {"merged": len(work_items), "send_backs": sent[week], "per_ticket": sent[week] / len(work_items)} for week, work_items in sorted(weeks.items())}


def _week(at: float) -> str:
    day = datetime.fromtimestamp(at, UTC).date()
    return (day - timedelta(days=day.weekday())).isoformat()


def _send_backs(events: list[dict[str, Any]]) -> list[str]:
    lines = [f"  {week}: {n['per_ticket']:.2f} ({n['send_backs']} over {n['merged']} merged)" for week, n in _send_back_figures(events).items()]
    return ["Send-backs per merged work item, by week merged:", *lines] if lines else []


def _unchanged(merges: list[Merged]) -> str:
    measured = [m.event["changed"] for m in merges if m.event.get("changed") is not None]
    parts = []
    if measured:
        parts.append(f"{measured.count(0)} of {len(measured)}")
        if changed := [lines for lines in measured if lines]:
            parts.append(f"the rest by a median of {median(changed):.0f} lines")
    if len(measured) < len(merges):
        parts.append(f"{len(merges) - len(measured)} not measured")
    return f"    Merged unchanged: {', '.join(parts)}"


def _long(seconds: float) -> str:
    return f"{seconds / 3600:.1f} h" if seconds >= 3600 else f"{seconds / 60:.0f} min"


def _lead_time(merges: list[Merged]) -> list[str]:
    """Wall clock, as it's how long a work item takes end to end. A leg missing either end is left out of its median."""
    legs: dict[str, list[float]] = {"queued to draft": [], "draft to ready": [], "ready to merged": [], "in all": []}
    for m in merges:
        claim = next((e for e in m.attempt if e["type"] == "claimed"), None)
        start = claim and (claim.get("queued_at") or spent_at(claim))
        draft = next((spent_at(e) for e in m.attempt if e["type"] == "step" and e.get("pr")), None)
        ready = m.event.get("ready_at") or next((spent_at(e) for e in reversed(m.attempt) if e["type"] == "ready"), None)
        for name, since, until in (("queued to draft", start, draft), ("draft to ready", draft, ready), ("ready to merged", ready, m.at), ("in all", start, m.at)):
            if since and until:
                legs[name].append(until - since)
    found = [f"{name} {_long(median(times))}" for name, times in legs.items() if times]
    return [f"    Lead time, medians: {', '.join(found)}"] if found else []


def _after_merge(merges: list[Merged], later: dict[str, set[tuple[str, str]]]) -> str:
    checked = [m for m in merges if any(e["type"] == "after_merge" for e in m.attempt)]
    # A later pass doesn't undo it: the merge still went out failing.
    failed = sum(any(e["type"] == "step" and e["step"] == "after-merge" and e.get("verdict") == "FAILED" for e in m.attempt) for m in checked)
    reopened, followed, reverted = (sum((m.repo, m.pr) in later[kind] for m in merges) for kind in ("reopened", "followed_up", "reverted"))
    return f"    After merge: {failed} of {len(checked)} failed their checks, {reopened} work items reopened, {followed} followed by a fix, {reverted} reverted"


def _outcomes(events: list[dict[str, Any]]) -> list[str]:
    """Cost and quality over the same PRs, by the month they merged, so cheaper never hides worse."""
    months: dict[str, list[Merged]] = defaultdict(list)
    # By PR, as one found after a restart is logged among the new claim's events.
    later: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for e in events:
        if e["type"] in ("reopened", "followed_up", "reverted"):
            later[e["type"]].add((e["repo"], e["pr"]))
    for m in _merges(events):
        months[datetime.fromtimestamp(m.at, UTC).strftime("%Y-%m")].append(m)
    lines = []
    for month, merges in sorted(months.items()):
        spent = [e for m in merges for e in m.spent]
        cost = f"${sum(e['usd'] or 0 for e in spent) / len(merges):.2f} each" + (" plus unpriced" if any(e["usd"] is None for e in spent) else "")
        lines += [f"  {month}: {len(merges)} PRs merged, {cost}", _unchanged(merges), *_lead_time(merges), _after_merge(merges, later)]
    return ["Outcomes by month merged:", *lines] if lines else []


def analysed(events: list[dict[str, Any]]) -> set[tuple[str, str]]:
    """The runs that ended in a report, not a PR, which are counted apart so they don't skew the figures for PRs."""
    return {(e["repo"], e["key"]) for e in events if e["type"] == "finished" and ended_as(e) == "analysed"}


def _analysis(events: list[dict[str, Any]], spent: list[dict[str, Any]]) -> dict[str, Any]:
    """How many analysis runs finished, and what each cost with its preparing."""
    runs = analysed(events)
    rows = [e for e in spent if (e["repo"], e["key"].removeprefix("prep-")) in runs]
    return {"finished": len(runs), "cost_per_run": sum(e["usd"] or 0 for e in rows) / len(runs) if runs else None}


def _machine_send_backs(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The send-backs a step made. A rejected gate logs one too, so the verdict says whether it was you, whichever step it names."""
    return [e for e in filter(None, map(came_back, events)) if e.get("verdict") != "REJECTED"]


def _headline(events: list[dict[str, Any]], spent: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]], int]:
    """The figures over finished work items, the rounds those work items spent, and how many finished."""
    by_run, by_work_item = defaultdict(list), defaultdict(list)
    for e in spent:
        by_run[(e["repo"], e["key"])].append(e)
        by_work_item[f"{e['repo']}/{e['key'].removeprefix('prep-')}"].append(e)  # preparing a work item is part of what it cost
    done = {(e["repo"], e["key"]) for e in events if e["type"] == "finished"} & {(e["repo"], e["key"]) for e in spent if not e.get("scorer")} - analysed(events)  # a grade alone makes no work item one to measure
    found: dict[str, Any] = {"finished": len(done), "first_pass": 0, "first_pass_machine": 0, "cost_per_ticket": None, "rounds_per_ticket": None}
    work_item_rounds = [e for repo, key in sorted(done) for e in by_work_item[f"{repo}/{key}"]]
    if done:
        # A step that ran twice in a work item means something sent it back. Stopping to ask a question doesn't.
        found["first_pass"] = sum(max(Counter(e["step"] for e in by_run[run] if not e.get("asked") and not e.get("check")).values()) == 1 for run in done)
        by_machine = {(e["repo"], e["key"]) for e in _machine_send_backs(events)}
        found["first_pass_machine"] = len(done - by_machine)
        total, prepare = (sum(e["usd"] or 0 for e in some) / len(done) for some in (work_item_rounds, [e for e in work_item_rounds if e["key"].startswith("prep-")]))
        found["cost_per_ticket"] = {"total": total, "delivery": total - prepare, "prepare": prepare}
        found["rounds_per_ticket"] = sum(_count(by_run[run]) for run in done) / len(done)
    return found, work_item_rounds, len(done)


def _security_rounds(events: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The send-backs `security` alone made, `before` it read along with `ai-review` and `after`, over the claims it ended in."""
    found = {side: {"runs": 0, "rounds": 0, "per_run": None} for side in ("before", "after")}
    for attempts in claims(events).values():
        for attempt in attempts:
            ended = [e for e in attempt if e["type"] == "step" and e["step"] == "security" and e["state"] == "done"]
            if ended:
                side = found["after" if any(e.get("together") for e in ended) else "before"]
                side["runs"] += 1
                side["rounds"] += sum(e["by"] == "security" for e in _machine_send_backs(attempt))
                side["per_run"] = side["rounds"] / side["runs"]
    return found


def _security(events: list[dict[str, Any]]) -> list[str]:
    lines = [f"  {side}: {n['per_run']:.2f} ({n['rounds']} over {n['runs']} runs)" for side, n in _security_rounds(events).items() if n["runs"]]
    return ["Rounds security caused, per run it ended in:", *lines] if lines else []


def _senders(events: list[dict[str, Any]]) -> dict[str, int]:
    """Who sent work back, most first."""
    senders = Counter(e["by"] for e in _machine_send_backs(events))
    senders["you"] += sum(e["type"] in ("rejected", "rework") for e in events)  # rework is your review's feedback
    return dict((+senders).most_common())


def _causes(events: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    """Why work came back, by who sent it, as counts of each fixed cause. A send-back with no cause chosen, or from before causes were logged, is `unset`."""
    sent: Counter[str] = Counter({"your-review": sum(e["type"] == "rework" for e in events)})
    sent.update(e["by"] for e in _machine_send_backs(events) if e["by"] in ("ai-review", "copilot"))
    tagged: Counter[str] = Counter()
    found: dict[str, Counter[str]] = {}
    for e in events:
        if e["type"] == "send_back_cause":
            tagged[e["source"]] += 1
            found.setdefault(e["source"], Counter()).update(e["causes"])
    for source, n in sent.items():
        if n > tagged[source]:
            found.setdefault(source, Counter())["unset"] = n - tagged[source]
    return {source: dict(counts.most_common()) for source, counts in sorted(found.items())}


def _stops(events: list[dict[str, Any]]) -> dict[str, int]:
    """Why runs stopped, most first."""
    stops = Counter(kind_of(e["reason"], e.get("reason_code"), e.get("round_cap")) for e in events if e.get("held_as") == "stop" or e.get("held_as") == "wait" and wait_in_stops(e["reason"], e.get("reason_code")))
    return dict(stops.most_common())


def _rules(events: list[dict[str, Any]]) -> dict[str, int]:
    unused = Counter(e["rule"] for e in events if e["type"] == "check_failed" and e.get("rule"))
    return dict((Counter(e["rule"] for e in events if e["type"] == "rule_retried") - unused).most_common())


def _unapproved(events: list[dict[str, Any]]) -> dict[str, int]:
    return dict(sorted(Counter(e["repo"] for e in events if e["type"] == "merged" and not e.get("approved")).items()))


def _corrections(events: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Each repo's corrections: those still open, and how many landed, were rejected or were released."""
    found = {}
    for repo in sorted({e["repo"] for e in events if e["type"] == "correction"}):
        records = ledger(events, repo)
        waiting = {key: "waiting for you" if one["state"] == "proposed" else f"approved as {one.get('work_item')}, not landed" for key, one in sorted(records.items()) if one["state"] in ("proposed", "approved")}
        ended = Counter(one["state"] for one in records.values())
        found[repo] = {"open": waiting, "landed": ended["landed"], "rejected": ended["rejected"], "released": ended["released"]}
    return found


def _corrected(events: list[dict[str, Any]]) -> list[str]:
    lines = []
    for repo, one in _corrections(events).items():
        lines.append(f"  {repo}: {one['landed']} landed, {one['rejected']} rejected, {one['released']} released")
        lines += [f"    {key}: {what}" for key, what in one["open"].items()]
    return ["Corrections:", *lines] if lines else []


def _watch_calls(events: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    totals: dict[str, Counter[str]] = defaultdict(Counter)
    for e in events:
        if e["type"] == "watch_read":
            totals[e["repo"]].update({k: e[k] for k in ("ticks", "calls", "fell_back")})
    return {repo: {"ticks": n["ticks"], "calls": n["calls"], "per_tick": round(n["calls"] / n["ticks"], 2), "fell_back": n["fell_back"]} for repo, n in sorted(totals.items())}


def _by(spent: list[dict[str, Any]], name: Callable[[dict[str, Any]], str]) -> dict[str, list[dict[str, Any]]]:
    rows: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in spent:
        rows[name(e)].append(e)
    return rows


def _step_of(e: dict[str, Any]) -> str:
    return e["step"]


def _model_of(e: dict[str, Any]) -> str:
    return e.get("model") or "not recorded"


def _repo_of(e: dict[str, Any]) -> str:
    return e["repo"]


def _work_item_of(e: dict[str, Any]) -> str:
    return f"{e['repo']}/{e['key'].removeprefix('prep-')}"  # preparing a work item is part of what it cost


def _rounded(rows: list[dict[str, Any]]) -> dict[str, Any]:
    t = _totals(rows)
    return t | {"usd": round(t["usd"], 4), "minutes": round(t["minutes"], 1)}


def stats_data(events: list[dict[str, Any]], work: Work = WORK) -> dict[str, Any]:
    """The headline figures as data, for a session that drives workshop. The text of `stats` renders from the same helpers. Sections for tuning by a person (shadow verdicts, outcomes by month, cache writes, setup tokens, peak context, cost split, prepare cost by size) stay text only. The findings' outcomes, which later changes to review are judged on, the scorers' grades, and the rated risk against review's come with both."""
    spent = [e for e in events if e["type"] == "spent"]
    head, _, _ = _headline(events, spent)
    interventions, _ = _intervention_figures(events, work)
    tables = {name: {row: _rounded(rows) for row, rows in sorted(_by(spent, key).items())} for name, key in (("by_step", _step_of), ("by_model", _model_of), ("by_repo", _repo_of), ("by_ticket", _work_item_of))}
    return {
        "tickets_finished": head["finished"],
        "first_pass": head["first_pass"],
        "first_pass_machine": head["first_pass_machine"],
        "cost_per_ticket": head["cost_per_ticket"],
        "rounds_per_ticket": head["rounds_per_ticket"],
        "analysis": _analysis(events, spent),
        "sent_back": _senders(events),
        "send_back_causes": _causes(events),
        "security_rounds": _security_rounds(events),
        "send_backs_per_merged": _send_back_figures(events),
        "interventions": interventions,
        "board": _board_figures(events),
        "retried_by_rule": _rules(events),
        "stops": _stops(events),
        **tables,
        "merged_without_approval": _unapproved(events),
        "watch_calls": _watch_calls(events),
        "findings": _finding_figures(events),
        "corrections": _corrections(events),
        "scores": _score_figures(events),
        "risk_review": _risk_figures(events),
        **{name: found for module in features.having("stats_figures").values() for name, found in module.stats_figures(events).items()},
    }


def stats(events: list[dict[str, Any]], work: Work = WORK) -> str:
    spent = [e for e in events if e["type"] == "spent"]
    added = [line for module in features.having("stats_lines").values() for line in module.stats_lines(events)]
    if not spent:
        return "\n".join(_board(events) + added) or "Nothing recorded yet."
    head, work_item_rounds, done = _headline(events, spent)
    lines = [f"Work items finished: {head['finished']}"]
    if done:
        cost = head["cost_per_ticket"]
        lines += [
            f"First pass: {head['first_pass']} of {done}",
            f"First pass by the machine: {head['first_pass_machine']} of {done}",
            f"Average cost per work item (API-equivalent USD): ${cost['total']:.2f} (delivery ${cost['delivery']:.2f}, prepare ${cost['prepare']:.2f})",
            f"Rounds per work item: {head['rounds_per_ticket']:.2f}",
        ]
    if (found := _analysis(events, spent))["finished"]:
        lines.append(f"Analysis runs finished: {found['finished']}, ${found['cost_per_run']:.2f} each")
    if senders := _senders(events):
        work_items = len(_work_items(spent))
        lines += ["Sent back, by sender:", *(f"  {who}: {n}" + (f" ({n / work_items:.2f} per work item)" if work_items else "") for who, n in senders.items())]
    if found := _causes(events):
        lines += ["Sent back, by cause:", *(f"  {source}: " + ", ".join(f"{cause} {n}" for cause, n in counts.items()) for source, counts in found.items())]
    lines += _security(events) + added + _interventions(events, work) + _board(events) + _ruled(events) + _skipped(events) + _findings(events) + _scores(events) + _shadow(events) + _risk(events) + _outcomes(events) + _send_backs(events)
    lines += _table("By step:", _by(spent, _step_of)) + _table("By model:", _by(spent, _model_of)) + _table("By repo:", _by(spent, _repo_of)) + _table("By work item:", _by(spent, _work_item_of))
    if alone := _unapproved(events):
        lines += ["Merged without approval:", *(f"  {repo}: {n}" for repo, n in alone.items())]
    if watched := _watch_calls(events):
        lines += ["PR watch, GitHub calls per tick:", *(f"  {repo}: {n['ticks']} ticks, {n['per_tick']:.1f} calls per tick, {n['fell_back']} fell back to single reads" for repo, n in watched.items())]
    lines += _by_size(events) + _by_depth(events)
    lines += _outside_plan(events)
    if done:
        lines += _split(work_item_rounds, done)
    lines += _cache_writes(spent) + _setup(spent) + _peak_context(events) + _corrected(events)
    if stops := _stops(events):
        lines += ["Why runs stopped:", *(f"  {n} x {kind}" for kind, n in stops.items())]
    return "\n".join(lines)

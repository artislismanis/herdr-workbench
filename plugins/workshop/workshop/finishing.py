"""The pop-ups that finish a review or a reply with you: what to post, and what to push."""

import os
import subprocess
import sys
import termios
import time
import tty
from pathlib import Path
from typing import Any

from .chat import Chat
from .engine import STOPS, Engine
from .engine_base import PR_BODY
from .review import read_agent_file
from .launch import chat_of, review_settings, waited
from .shell import run, run_json
from .store import Run


DECIDED = {"APPROVED": "Approved.", "CHANGES_REQUESTED": "Changes requested, see the PR.", "COMMENTED": "Commented, see the PR."}

SHOWN_SECONDS = 1  # long enough to see it worked, with nothing to dismiss

def here() -> str:
    """The checkout of the pane the popup opened over."""
    pane = os.environ.get("HERDR_ACTIVE_PANE_ID")
    cwd = run_json("herdr", "pane", "get", pane)["result"]["pane"]["cwd"] if pane else os.getcwd()
    return run("git", "rev-parse", "--show-toplevel", cwd=cwd).strip()

def post_review(path: str, *args: str) -> int:
    code = subprocess.run([str(Path.home() / ".config/herdr/bin/hunk-pr-push"), *args, path]).returncode
    if code == 0:
        refresh_soon()
        time.sleep(SHOWN_SECONDS)
    return code

def finish_choices(changed: list[str], draft: bool) -> list[tuple[str, str, str]]:
    """Only what can happen now: posting needs a clean tree, and a PR is marked ready once."""
    if draft:
        found = [("r", "push the fixes and mark the PR ready" if changed else "mark the PR ready", "ready")]
    else:
        found = [("p", "push the fixes", "push")] if changed else []
    return found + ([("c", "post the review notes as a PR comment", "comment")] if not changed else [])

def pick() -> str:
    """One key: a popup is a quick go, not a form. Enter alone picks nothing, so it can't send anything."""
    if not sys.stdin.isatty():
        try:
            return input().strip().lower()
        except EOFError:
            return ""
    saved = termios.tcgetattr(0)
    try:
        tty.setcbreak(0)
        return sys.stdin.read(1).strip().lower()
    finally:
        termios.tcsetattr(0, termios.TCSADRAIN, saved)
        print()

def finish_review(engine: Engine, run: Run, path: str, cfg: dict[str, Any], root: Path) -> int:
    """Going visible in one step: anything new shows first, then after your go the claim goes out just before the review."""
    source = engine.source_for(run)
    started = time.time()
    settings = review_settings(cfg, cfg["repos"][run.repo])
    standing = source.standing(run.key)
    held = ("--no-approve", "CI is failing, so this can't be approved.") if settings["block_failing_ci"] and standing["failing"] else ()
    if standing["copilot"]:
        print(f"Copilot comments unresolved: {standing['copilot']}")
    if (chat := chat_of(cfg)) and (chat.message(run.pr) or {}).get("taken"):
        print("Someone has reacted to this ask in chat.")
    if run.claimed or source.action == "none":
        code = post_review(path, *held)
    else:
        for seen in source.activity(run.key, run.begun):
            print(f"Since you started: {seen}")
        code = post_review(path, *held, "--before", f"{Path.home()}/.local/bin/workshop claim {run.repo}/{run.key}")
    if code == 0:
        waited(root, lambda: engine.posted(engine.store.load(run.repo, run.key)), saving=True)
    if code == 0 and settings["after_post"] == "chat-reply":
        offer_reply(run, source, chat, started)
    if code == 0:
        step_away(engine, run, root)
    return code

def step_away(engine: Engine, run: Run, root: Path) -> None:
    refresh_soon()
    waited(root, lambda: engine.leave(engine.store.load(run.repo, run.key)), saving=True)

def refresh_soon() -> None:
    """The board only sees files, and this happened on GitHub. On its own, as the popup is about to close."""
    on_its_own("refresh")


def on_its_own(*command: str) -> None:
    """Starts a workshop command and doesn't wait for it. It outlives the process that started it."""
    subprocess.Popen([str(Path.home() / ".local/bin/workshop"), *command], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

def offer_reply(run: Run, source: Any, chat: Chat | None, started: float) -> None:
    """A go of its own, as the words only exist once your review does, and they go out as you. The review stands whatever happens here."""
    if chat is None or chat.message(run.pr) is None or not (decided := source.decided(run.key, started)):
        return
    text = DECIDED.get(decided, "Reviewed.")
    try:
        emoji = chat.outcome(decided, source.standing(run.key))
    except STOPS:
        emoji = []
    marks = f" and add {', '.join(emoji)}" if emoji else ""
    try:
        only = ", [r] reactions only" if emoji else ""
        answer = input(f'\nReply in the chat thread: "{text}"{marks}\n[enter] send it{only}, [n] skip, or type your own: ').strip()
    except EOFError:
        return
    if answer.lower() == "n":
        return
    steps = [] if emoji and answer.lower() == "r" else [lambda: chat.reply(run.pr, answer or text)]
    if emoji:
        steps.insert(0, lambda: chat.settle(run.pr, emoji))
    while steps:
        try:
            steps[0]()
            steps.pop(0)
            continue
        except STOPS as failed:
            print(f"The review is posted, but the reply failed: {failed}")
        try:
            if input("[enter] try again, [n] skip: ").strip().lower() == "n":
                return
        except EOFError:
            return
    print("Replied.")

def awaits_go(engine: Engine, run: Run) -> bool:
    """A reply run with its fixes and replies drafted, waiting on your go to send them."""
    return run.replying and engine.review_ready(run) and not run.replied

def finish_reply(engine: Engine, run: Run, path: str, root: Path) -> int:
    """Shows everything that would leave this machine, then one go for all of it."""
    body = engine.store.files(run) / PR_BODY
    try:
        read_agent_file(body.with_name("replies.json"))  # or a yes would post nothing and call it replied
        text = read_agent_file(body)
    except STOPS as failed:
        print(failed)
        return 1
    behind = engine.tools.unpushed(Path(path), run.branch)
    changed = engine.tools.changes(Path(path)) + ([f"{behind} commit(s) not pushed"] if behind else [])
    print(f"{run.repo}/{run.key}  {run.pr}")
    print("\n".join(["Fixes to push:", *changed]) if changed else "No fixes to push.")
    if text is not None:
        print(f"\nNew PR description, from {body}:\n{text.strip()}")
    replies = engine.replies(run)
    print(f"\n{len(replies)} repl{'y' if len(replies) == 1 else 'ies'} to post:")
    for reply in replies:
        print(f"\n  On {reply.get('about') or reply['comment'] or 'the PR'}:\n  {reply['reply']}" + ("\n  (and the commit it's fixed in)" if reply.get("fixed") else ""))
    print("\nTo change any of it, tell the agent here, or edit the fixes in the worktree.\n")
    print("[y] push, post and ask for another look, [n] cancel: ", end="", flush=True)
    if pick() != "y":
        return 0
    outcome = [""]

    def act() -> None:
        try:
            engine.send_replies(engine.store.load(run.repo, run.key))
            outcome[0] = "Pushed, posted and asked for another look."
        except STOPS as failed:
            outcome[0] = str(failed)

    waited(root, act)
    print(outcome[0])
    if not engine.store.load(run.repo, run.key).replied:
        return 1  # the popup stays, so the reason can be read
    time.sleep(SHOWN_SECONDS)
    step_away(engine, run, root)
    return 0

def finish(engine: Engine, root: Path, cfg: dict[str, Any]) -> int:
    """Ends a review from the workspace it happened in. Anything that isn't a delivered run is a plain PR review."""
    waited(root, lambda: None)  # a run shows done before its notes reach hunk, and whoever is loading them holds the lock
    path = here()
    if replying := next((r for r in engine.store.all() if r.worktree == path and awaits_go(engine, r)), None):
        return finish_reply(engine, replying, path, root)
    if reviewing := next((r for r in engine.store.all() if r.worktree == path and r.reviewing), None):
        return finish_review(engine, reviewing, path, cfg, root)
    delivered = next((r for r in engine.store.all() if r.worktree == path and engine.delivered(r)), None)
    if delivered is None:
        return post_review(path)
    behind = engine.tools.unpushed(Path(path), delivered.branch)
    changed = engine.tools.changes(Path(path)) + ([f"{behind} commit(s) not pushed"] if behind else [])
    print(f"{delivered.repo}/{delivered.key}  {delivered.pr}")
    print("\n".join(["Changed since the PR:", *changed]) if changed else "Nothing has changed since the PR.")
    print("\nTo change it, comment in hunk and send those to the agent with prefix+shift+s.\n")
    choices = finish_choices(changed, engine.reviewable(delivered))
    for key, label, _ in choices:
        print(f"[{key}] {label}")
    print("[n] cancel: ", end="", flush=True)
    answer = pick()
    action = next((a for key, _, a in choices if key == answer), "")
    if action == "comment":
        return post_review(path, "--as", "comment")
    if action:
        outcome = [""]
        done = [False]

        def act() -> None:
            try:
                # You may have taken a while to choose, and a tick can have moved it on.
                now = engine.store.load(delivered.repo, delivered.key)
                engine.push_fixes(now) if action == "push" else engine.ready(now)
                outcome[0], done[0] = "Pushed." if action == "push" else "Marked ready.", True
            except STOPS as failed:
                outcome[0] = str(failed)

        waited(root, act)
        print(outcome[0])
        if not done[0]:
            return 1  # the popup stays, so the reason can be read
        refresh_soon()
        time.sleep(SHOWN_SECONDS)
        if action == "ready":
            try:
                engine.tools.open_board()
            except STOPS:
                pass  # you'd only stay where you are
    return 0

"""The words of a Bash command with one space between them, and the commands inside it. See docs/reference/safety.md, "Spaces between words"."""

import json
import re
import sys
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

_VALUE = r"""(?:'[^']*'|"[^"]*"|[^\s'"])*"""
_SUM = r"\(\((?P<sum>(?:[^()]|\([^()]*\))*)\)\)"  # its << starts no heredoc
PLAIN = re.compile(rf"""
    \\. | \$?{_SUM} | '[^']*' | \$'(?:\\.|[^'\\])*' | <<< | [<>]+[&|] | &>+
    | (?P<comment>(?<![^\s;&|()])\#[^\n]*)
    | <<(?P<tabs>-?)[ \t]*(?P<heredoc>(?:\\.|'[^'\n]*'|"[^"\n]*"|[^ \t\n;&|<>()'"\\])+)
    | (?P<open>[$<>]?\(|\$\{{) | (?P<mark>["`)}}]) | (?P<end>\n|[;&|]+) | (?P<stray>')
""", re.VERBOSE | re.DOTALL)
QUOTED = re.compile(rf"""\\. | \${_SUM} | (?P<open>\$[({{]) | (?P<mark>["`)}}])""", re.VERBOSE | re.DOTALL)
DEEPEST = 50  # brackets and quotes inside each other, as each level is read again whole
CLOSERS = {"(": ")", "{": "}", '"': '"', "`": "`"}
# What Claude Code looks past to the command it runs.
BEFORE = re.compile(rf"(?:(?:!|(?:[\w-]+ ?\(\) ?)?\{{|if|then|elif|else|while|until|do|\w+\+?={_VALUE}|(?:sudo|env|command|builtin|exec|nohup|time|nice|timeout|xargs|setsid|stdbuf)(?: -\S+| \d\S*)*) )+")


def fold(command: str) -> str:
    """The command with its joined lines as one, and one space for each run of spaces and tabs."""
    joined = re.sub(r"\\(.)", lambda found: "" if found[1] == "\n" else found[0], command, flags=re.DOTALL)
    return re.sub(r"[ \t]+", " ", joined)


def commands(text: str, closed: bool = False, quoted: bool = False) -> Iterator[str]:
    """Each command in the text, and each one inside brackets or a substitution. A quoted `;` or line break ends none. Comments and the bodies of heredocs are left out. With `closed`, it raises where a quote, bracket or heredoc never ends, and takes the commands inside a sum too. `quoted` is for text that Bash reads as if in double quotes."""
    kept, size, at = [], 0, 0
    spans, bodies = [], []
    frames = [("", 0, quoted)]  # what closes it, where its command starts, and whether it is quoted
    while found := (QUOTED if frames[-1][2] else PLAIN).search(text, at):
        said, kind = found[0], found.lastgroup
        closer, start, quoted = frames[-1]
        kept.append(text[at:found.start() if kind == "comment" else found.end()])
        before, size, at = size + found.start() - at, size + len(kept[-1]), found.end()
        if kind == "stray" and closed:
            raise ValueError("a quote in it never closes")
        if kind == "sum" and closed:
            yield from commands(found["sum"], closed=True, quoted=True)
        elif kind == "heredoc":
            if closed and any(one[0] == two[0] == ")" and two[1] - one[1] == 1 for one, two in zip(frames, frames[1:])):
                raise ValueError("a sum in it has too many brackets to tell a shift from a heredoc")
            bodies.append((found["tabs"], re.sub(r"""['"\\]""", "", found["heredoc"])))
        elif kind == "open" or kind == "mark" and said in '"`' and said != closer:
            if len(frames) > DEEPEST:
                raise ValueError(f"it has over {DEEPEST} brackets or quotes inside each other")
            frames.append((CLOSERS[said[-1]], size, said == '"' or quoted and said == "${"))
        elif kind == "mark" and said == closer:
            frames.pop()
            if said in ")`":
                spans.append((start, before))
        elif (kind == "end" or said == ")") and closer in ("", ")", "`"):  # a lone bracket closes a pattern of `case`
            spans.append((start, before))
            frames[-1] = (closer, size, quoted)
            while said == "\n" and bodies:
                tabs, word = bodies.pop(0)
                last = re.compile(rf"^{chr(9) + '*' if tabs else ''}{re.escape(word)}$", re.MULTILINE).search(text, at)
                if closed and not last:
                    raise ValueError("a heredoc in it never ends")
                at = last.end() if last else len(text)
    if closed and len(frames) > 1:
        raise ValueError("a quote or bracket in it never closes")
    whole = "".join([*kept, text[at:]])
    for start, end in [*spans, *((start, len(whole)) for _, start, _ in frames)]:
        yield whole[start:end]


def glob(pattern: str, text: str) -> bool:
    """Whether `text` fits `pattern`, where a * takes any text. It takes the first place each piece fits, so the time grows with the text and not with its cube, as a regex with many `.*` does."""
    first, *rest = pattern.split("*")
    if not rest:
        return text == first
    last = rest.pop()
    if not text.startswith(first) or len(text) - len(first) < len(last) or not text.endswith(last):
        return False
    at, end = len(first), len(text) - len(last)
    for piece in rest:
        found = text.find(piece, at, end)
        if found < 0:
            return False
        at = found + len(piece)
    return True


def patterns(rule: str) -> tuple[str, ...]:
    """What a deny rule on Bash takes. One whose only * ends it after a space takes the command with no more words too, as Claude Code reads it."""
    pattern = rule[len("Bash("):-1]
    if re.search(r"[^*]:\*$", pattern):
        return pattern[:-2], f"{pattern[:-2]} *"
    return (pattern, pattern[:-2]) if re.fullmatch(r"[^*]+ \*", pattern) else (pattern,)


def _unwrapped(parts: set[str]) -> set[str]:
    return parts | {part[before.end():] for part in parts if (before := BEFORE.match(part))}


def forms(command: str) -> set[str]:
    """Each command in the text as a deny rule reads it, with and without a wrapper such as `sudo`. Raises where it can't be taken apart."""
    return _unwrapped({fold(part).strip() for part in commands(command, closed=True)})


def spaced_rule(command: str, deny: Iterable[str]) -> str:
    """The deny rule that refuses a part of this command once its words have one space between them, or nothing. A part that is spaced so already is left to Claude Code."""
    spaced = _unwrapped({fold(part).strip() for part in commands(command) if fold(part) != part})
    text = "\n".join(spaced)
    for rule in deny:
        if rule.startswith("Bash(") and any(glob(f"*{one}*", text) and any(glob(one, form) for form in spaced) for one in patterns(rule)):
            return rule
    return ""


def refusal(stdin: str, settings: Path) -> str:
    """Why a deny rule in these settings refuses the Bash call on stdin for all its spacing, or nothing."""
    event = json.loads(stdin or "{}")
    command = (event.get("tool_input") or {}).get("command", "")
    if event.get("tool_name") != "Bash" or not isinstance(command, str) or fold(command) == command:
        return ""
    rule = spaced_rule(command, json.loads(settings.read_text(encoding="utf-8")).get("permissions", {}).get("deny", []))
    return f"Refused: the deny rule {rule} holds however the words of a command are spaced." if rule else ""


def answer(judge: Callable[[str], str]) -> int:
    """The exit code of a guard, which `judge` gives the refusal of, or nothing."""
    try:
        refused = judge(sys.stdin.read())
    except (OSError, ValueError, AttributeError, TypeError, RuntimeError) as failed:
        refused = f"Refused: the guard can't read this call ({failed})."  # only exit 2 stops a command
    if refused:
        print(refused, file=sys.stderr)
        return 2
    return 0


def main(flag: str) -> int:
    """The hook of a session that started with the settings in `flag`."""
    return answer(lambda stdin: refusal(stdin, Path(flag)))

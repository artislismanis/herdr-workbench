"""The words of a Bash command with one space between them, and the commands inside it. See docs/reference/safety.md, "Spaces between words"."""

import json
import re
import sys
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import NamedTuple

_SUM = r"\(\((?:[^()]|\([^()]*\))*\)\)"  # its << starts no heredoc
_SIGN = r"[\w\s+\-*/%=!?:,;^~&|]|[<>](?!\()|\$\w"
_SIGNS = rf"(?:{_SIGN})*+"
for _ in range(4):  # brackets inside each other
    _SIGNS = rf"(?:{_SIGN}|\({_SIGNS}\)|\[{_SIGNS}\])*+"
_INDEX = r"\[(?:[\w \t+\-*/%=!?:,^~@.]|\$\w)*+\]"
_PART = rf"\$\{{[\#!]?(?:\w+|[@*])(?:{_INDEX})?:(?![-=?+])"  # of a string or a list, as in ${{x:0:2}}
_ODD_BRACE = rf"\$\{{(?:[\s|]|[\#!]?\w+(?!{_INDEX})\[)|{_PART}"


def _grammar(plain: str = "", quoted: str = "") -> tuple[re.Pattern[str], re.Pattern[str]]:
    """What to look for in plain text and in double quotes."""
    return re.compile(rf"""
        {plain} \\. | \$?{_SUM} | '[^']*' | \$'(?:\\.|[^'\\])*' | <<< | [<>]+[&|] | &>+
        | (?P<comment>(?<![^\s;&|()])\#[^\n]*)
        | <<(?P<tabs>-?)[ \t]*(?P<heredoc>(?:\\.|'[^'\n]*'|"[^"\n]*"|[^ \t\n;&|<>()'"\\])+)
        | (?P<open>[$<>]?\(|\$\{{) | (?P<mark>["`)}}]) | (?P<end>\n|[;&|]+) | (?P<stray>') | \]\](?=\s)
    """, re.VERBOSE | re.DOTALL), re.compile(rf"""{quoted} \\. | \${_SUM} | (?P<open>\$[({{]) | (?P<mark>["`)}}])""", re.VERBOSE | re.DOTALL)


LOOSE = _grammar()
# A sum or an index is known by all it holds. What Bash can read in another way than this file is odd.
STRICT = _grammar(
    rf"""\$?\(\({_SIGNS}\)\) | \$\[{_SIGNS}\] | {_PART}{_SIGNS}\}} | (?:(?<=\w)|(?=\[\S)){_INDEX}
    | (?P<odd>\$?\(\( | \$\[ | {_ODD_BRACE} | (?<=\w)\[ | \[(?![\s\[]) | \[\s[^\[\]\n]*\]\+?= | [?*+@!]\([^()]*[\#<]
        | (?<=\))\# | (?<=\\[\s;&|()])\# | [^\S \t\n]\# | \$\$(?=') | (?<=\S)\\\n(?=\S))
    | (?P<case>(?<![^\s;&|(])case(?=\s)) | """,
    rf"""\$\(\({_SIGNS}\)\) | \$\[{_SIGNS}\] | {_PART}{_SIGNS}\}} | (?P<odd>\$\(\( | \$\[ | {_ODD_BRACE} | \$\\\n) | (?P<stray>') | """,
)
WORD = re.compile(r"""(?:'[\w-]+'|"[\w-]+"|\\?[\w-]+)\r?""")  # the end word of a heredoc
TICKS = re.compile(r"""`[^`\\'"\#<]*`""")
DEEPEST = 50  # brackets and quotes inside each other, as each level is read again whole
CLOSERS = {"(": ")", "{": "}", '"': '"', "`": "`"}
# A quote, bracket or escape that `_parts` has found the end of is hidden: each character has a stand-in, so a space in it parts no words.
HIDE = {code: 0xE000 + code for code in range(128)}
SHOW = {stand_in: code for code, stand_in in HIDE.items()}
_NONE = "[{}{}]*".format(*"( ".translate(HIDE)) + ")".translate(HIDE)  # the `()` of a function
_AT = "[\\[{}][^\\]{}]*[\\]{}]".format(*"[]]".translate(HIDE))  # the index of a value
_FRONT = rf"!|function [^ ]+(?: ?{_NONE})? \{{|coproc [^ ]+ \{{|(?:[\w-]+ ?{_NONE} ?)?\{{|\}}|if|then|elif|else|fi|while|until|(?:for|select) \w+(?= do )|do|done|esac|\w+(?:{_AT})?\+?=[^ ]*|(?:sudo|env|command|builtin|exec|nohup|time|nice|timeout|xargs|setsid|stdbuf)(?: -[^ ]+| \d[^ ]*)*"
# What Claude Code looks past to the command it runs, in a folded part with its quotes and brackets hidden.
BEFORE = re.compile(rf"(?:(?:{_FRONT}|coproc) )*+")
_KEYWORD = rf"(?:(?:if|then|else|elif|fi|case|esac|for|select|while|until|do|done|in|function|time|coproc|[{{}}!]|\[\[|\]\]) |{chr(HIDE[ord('(')])})"
# A `function` or `coproc` in none of the plain shapes, in the same text with a space after it.
NAMED = re.compile(rf"(?:(?:{_FRONT}|coproc(?! (?:[^ ]+ )?{_KEYWORD})) )*+(?:function|coproc) ")


def fold(command: str) -> str:
    """The command with its joined lines as one, and one space for each run of spaces and tabs."""
    joined = re.sub(r"\\(.)", lambda found: "" if found[1] == "\n" else found[0], command, flags=re.DOTALL)
    return re.sub(r"(\\.)|[ \t]+", lambda found: found[1] or " ", joined)  # a space after a \ is part of a word


def _in_match(text: str, at: int) -> bool:
    """Whether this place is in the pattern of a `=~`, where a # starts no comment."""
    line = text.rfind("\n", 0, at) + 1
    return text.rfind("=~", line, at) > text.rfind("]]", line, at)


class Frame(NamedTuple):
    opener: str = ""
    first: int = 0  # the piece it opens with
    starts: tuple[int, ...] = (0,)  # the pieces where its command can start: one more after a bracket, as in `f() {` or a pattern of `case`
    quoted: bool = False


def _parts(text: str, closed: bool = False) -> Iterator[str]:
    """Each command in the text, and each one inside brackets or a substitution. A quoted `;` or line break ends none. Comments and the bodies of heredocs are left out, and the quotes and brackets in each are hidden. With `closed`, it raises where a quote, bracket or heredoc never ends, and where Bash can read the text in another way: diff_rules.md, "Commands it can't read"."""
    kept, at = [], 0
    bodies, frames = [], [Frame()]
    while found := (STRICT if closed else LOOSE)[frames[-1].quoted].search(text, at):
        said, kind = found[0], found.lastgroup
        opener, first, starts, quoted = frames[-1]
        closer = CLOSERS.get(opener[-1:], "")
        kept.append(text[at:found.start()])
        here, at = len(kept), found.end()
        kept.append("" if kind == "comment" else said if kind or said == "\\\n" else said.translate(HIDE))
        if closed and kind == "stray" and not quoted:
            raise ValueError("a quote in it never closes")
        odd = (
            kind == "odd" or kind == "case" and closer == ")" or said == "`" != closer and not TICKS.match(text, found.start())
            or opener == "${" and kind in ("stray", "comment") or kind == "comment" and _in_match(text, found.start())
        )
        if closed and odd:
            raise ValueError("Bash can read a part of it in another way")
        if kind == "heredoc":
            if closed and not WORD.fullmatch(found["heredoc"]):
                raise ValueError("the end word of a heredoc in it is no plain word")
            bodies.append((found["tabs"], re.sub(r"""['"\\]""", "", found["heredoc"]), len(frames)))
        elif kind == "open" or kind == "mark" and said in '"`' and said != closer:
            if len(frames) > DEEPEST:
                raise ValueError(f"it has over {DEEPEST} brackets or quotes inside each other")
            frames.append(Frame(said, here, (len(kept),), said == '"' or quoted and said == "${"))
        elif kind == "mark" and said == closer:
            frames.pop()
            if said in ")`":
                yield from ("".join(kept[start:here]) for start in starts)
            kept[first:] = ["".join(kept[first:]).translate(HIDE)]
            if opener == "(":
                frames[-1] = frames[-1]._replace(starts=(frames[-1].starts[0], len(kept)))
        elif said.startswith("((") or said == "]]":
            frames[-1] = frames[-1]._replace(starts=(starts[0], len(kept)))
        elif (kind == "end" or said == ")") and closer in ("", ")", "`"):  # a lone bracket closes a pattern of `case`
            yield from ("".join(kept[start:here]) for start in starts)
            frames[-1] = frames[-1]._replace(starts=(len(kept),))
            while said == "\n" and bodies:
                tabs, word, depth = bodies.pop(0)
                first = rf"^{chr(9) + '*' if tabs else ''}{re.escape(word)}"
                last = re.compile(f"{first}$", re.MULTILINE).search(text, at)
                if closed and not last:
                    raise ValueError("a heredoc in it never ends")
                if closed and (depth != len(frames) or re.compile(first, re.MULTILINE).search(text, at).start() != last.start()):
                    raise ValueError("a heredoc in it can end in two places")
                at = last.end() if last else len(text)
    if closed and len(frames) > 1:
        raise ValueError("a quote or bracket in it never closes")
    kept.append(text[at:])
    yield from ("".join(kept[start:]) for frame in frames for start in frame.starts)


def commands(text: str) -> Iterator[str]:
    """Each command in the text, and each one inside brackets or a substitution, as written."""
    return (part.translate(SHOW) for part in _parts(text))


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


def _unwrapped(parts: Iterable[str], closed: bool = False) -> set[str]:
    """Each part of `_parts` as a deny rule reads it, with and without a wrapper such as `sudo`."""
    folded = {fold(part).strip() for part in parts}
    if closed and any(NAMED.match(f"{part} ") for part in folded):
        raise ValueError("a function or coproc in it has an unusual form")
    return {fold(form.translate(SHOW)).strip() for part in folded for form in (part, part[BEFORE.match(part).end():])}


def forms(command: str) -> set[str]:
    """Each command in the text as a deny rule reads it, with and without a wrapper such as `sudo`. Raises where it can't be taken apart."""
    return _unwrapped(_parts(command, closed=True), closed=True)


def spaced_rule(command: str, deny: Iterable[str]) -> str:
    """The deny rule that refuses a part of this command once its words have one space between them, or nothing. A part that is spaced so already is left to Claude Code."""
    spaced = _unwrapped(part for part in _parts(command) if fold(shown := part.translate(SHOW)) != shown)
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

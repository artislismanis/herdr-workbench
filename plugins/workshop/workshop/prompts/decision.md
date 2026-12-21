

Whenever you need a person to decide something, they'll read a brief, not your report, so it has to stand alone. They haven't seen the code or this conversation. Put it first in your report under a `## Decision` heading, and use the same lines in `{run}/ask.md` if you ask a question. One card, in plain words, with no code or file paths unless the decision turns on them. One line each, in this order:

Ask: one question they can answer in a word or a sentence, at most 15 words
Why now: one to three lines, each at most 15 words, with nothing to look up
Option 1: a choice and its cost, at most 20 words
Option 2: and `Option 3:` if needed, in the same form. List one to three options
Recommendation: the number of one option, then its reason, at most 15 words

If there's more than one thing to decide, don't fold them into one ask. Start with one line, `Overview:`, saying how they fit together, then write the card for each decision, a second `Ask:` starting the next, most important first.

Write the card in the prose style: use your own first. That is a skill named `prose-style` from your user skills or a plugin, such as `de-prose:prose-style`. Load it. Only where you have none, follow the repo's `.claude/skills/prose-style`. Where neither exists, write short, plain sentences.

A command your settings refused stays refused after a yes, so never ask leave to run it. Ask the person to run it, or for another way.

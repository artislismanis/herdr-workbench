# 312: Keep each step's cost after its transcripts are gone

Medium. Not a bug.

## Why

`spent()` works a step's cost out from Claude Code's transcripts each time. Claude Code deletes old transcripts, so an old step then costs nothing.

## What

- Add `keep(folder, step, figures)`. It saves a step's figures from `spent()` in `costs.json` in that folder.
- Add `kept(folder)`. It gives back the saved figures by step.

## Done when

A step's cost can still be read once its transcripts are gone.

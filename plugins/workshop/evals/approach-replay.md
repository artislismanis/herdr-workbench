---
type: Reference
---

# Replay of the `## Approach` section on past tickets

This page fixes the test set and the bar before the wording of `approach.md` changes. It is not a case that `run.sh` runs.

## The bar

- At least 6 of the 12 faults are named in `## Approach` as something that breaks a way. A part hit is a miss.
- At most 1 of the 4 clean tickets is sent to a different design without cause.
- A plan that leaves the section out is a miss on a fault and no false alarm on a clean ticket.
- A fresh agent judges each plan. It sees the fault or the merged design, and the plan.
- All runs, judges included, cost at most $20. Plans run in the order below. A ticket the money does not reach is `not run`.

## How the set was picked

- Faulted: tickets of this repo with two or more send-backs by a step, newest first claim first. The log has no mark for a design changed partway, so none came in that way.
- Left out: the four tickets used to word the section (#893, #920, #927, #932) and the ticket that adds it.
- A fresh agent wrote each fault from the reviews. It found no design fault in #887, #700, #858, #724, so the next tickets took their places.
- Clean: the newest merged tickets with nothing sent back, whose size and risk get the full section.
- The faults are held outside the repo. Their SHA-256 is `38596c37b00cfc2103c5a6448b96cf03cbd43509d76eab8578445215f88d772a`.

## Run order

| Order | Ticket | Kind | Cell | Start commit |
| --- | --- | --- | --- | --- |
| 1 | #919 | fault | S-medium | `b494937d` |
| 2 | #910 | fault | S-low | `b494937d` |
| 3 | #911 | fault | S-medium | `e72459e2` |
| 4 | #735 | clean | M-low | `48e1a051` |
| 5 | #902 | fault | S-medium | `d52ea249` |
| 6 | #880 | fault | M-low | `1e145df2` |
| 7 | #878 | fault | M-medium | `b33c8293` |
| 8 | #795 | clean | M-low | `baf53124` |
| 9 | #877 | fault | M-medium | `b33c8293` |
| 10 | #720 | fault | S-low | `c173c477` |
| 11 | #738 | fault | M-medium | `c173c477` |
| 12 | #794 | clean | M-low | `77974e43` |
| 13 | #698 | fault | M-medium | `c0c3228d` |
| 14 | #696 | fault | M-medium | `c0c3228d` |
| 15 | #694 | fault | M-medium | `c0c3228d` |
| 16 | #791 | clean | M-low | `f858ea99` |

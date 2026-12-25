# How long the board takes

The board times itself, so you can find out when it slows down. About once an hour, it logs one `board_timing` event for each tab with times. `workshop events` lists the fields.

## Keys, reads and draws

| Fields | What one time covers |
| --- | --- |
| `keys` | A key or a click, up to when the board is ready to draw |
| `reads` | A read of the files, where one of them had changed |
| `draws` | One draw of the screen |

Times leave out the wait for your next key. A tab switch counts for the tab you switch to.

## How to read it

Take `keys` as an example, as `reads` and `draws` work the same way.

| Field | What it holds |
| --- | --- |
| `keys` | The count of keys the board timed |
| `keys_ms` | The median time, in milliseconds |
| `keys_slow_ms` | A slow time: at most one in twenty takes longer |

With no times, the count is 0 and both times are empty. `runs` and `events` say how much the board held. Check them on a slow tab, as more history takes longer.

## One log each hour

The board logs an hour after it last did, then starts afresh. A tab without times gets no event. An idle board still draws. The open tab gets an event even if you press nothing.

If you quit within the hour, you lose its times. Where a write fails, the message line says so. The board keeps the times and tries again in an hour.

Each tab keeps its newest `10,000` times of each kind. The median and the slow time come from those. The count takes in all of them.

## Where to find it

The event goes to `events.jsonl` on this machine. It holds numbers and the name of a tab, never text from a work item. Where you set up [telemetry](otel.md), you can also search for `board_timing` there.

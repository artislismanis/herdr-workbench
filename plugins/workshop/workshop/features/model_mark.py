"""An event for a model that is new to its step, which the delivery dashboard marks on each chart: model_mark.md."""

from .. import store
from ..engine import Engine
from ..events import NAME, STEP, Event, Field

WINDOW = 7 * 86400  # seconds a model counts as in use on a step

EVENTS = {
    "new_model": Event(
        "2026-12-23",
        "A round of an agent step had a main model that the step hadn't used in the last 7 days.",
        {"step": STEP, "model": Field("the model most turns used", mark=NAME)},
    )
}


def record(engine: Engine, run: store.Run, step: str, model: str) -> None:
    """Call before the round's own `spent` is logged, or the model is already in use."""
    since = store.stamp(store.now()) - WINDOW
    if not model or any(e["type"] == "spent" and e["step"] == step and e.get("model") == model and not e.get("check") and store.stamp(e["at"]) >= since for e in engine.store.history()):
        return
    engine.store.event(run, "new_model", step=step, model=model)

# A mark for a new model

Workshop logs `new_model` when a step runs on a model that is new to it. The event holds the step and the model, and both go to your telemetry store. [The delivery dashboard](../../../../docs/how-to/see-delivery-over-time.md) marks it on each chart over time.

The model of a round is the one most of its turns used. It is new where the step hasn't used it for 7 days. A step that swaps between two models in that time marks each once.

Each machine reads its own log, across all your repos. Two machines can then mark the same model.

- The first round of a step gets a mark.
- A round with no model gets none.
- The second look at the findings of a review doesn't count as use.
- Workshop looks at the rounds of agent steps in a run. It marks nothing for the lead, chat calls or your-review.

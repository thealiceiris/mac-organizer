# 0033. Native decision models (KEV) through /v1/systemone

- **Status:** Accepted
- **Date:** 2026-11-30
- **Related:** 0008, 0009, 0010, 0021, `classify.py`

## Context

Smart sort asks a chat model for JSON with a folder and a `confidence` the
model writes about itself. Self-reported confidence is a weak signal for the
threshold that decides between a folder and Misc. Native decision models such
as KEV (Apache-2.0, Qwen3.5 backbone with a pointer head, 0.8B to 27B) return
a probability for every option in one forward pass, and llama.cpp serves them
locally through `/v1/systemone`. They cannot generate text, so they cannot
write the free-form topic that suggestions rely on (0021).

## Decision

- **Detection, not configuration:** after `/health`, `LlamaServer` reads
  `/v1/models`. If the model's `architecture.output_modalities` includes
  `"decisions"`, requests go to `/v1/systemone`; otherwise, or on any error
  (older servers), the chat path is used exactly as before.
- **One request per item** with two `choice` questions: `folder` (the
  candidates, each described by its example filenames) and `topic`.
- **Threshold on probability:** the top folder's probability must reach
  `threshold`. There is no "unsure" option; a flat distribution is unsure.
- **Fixed topic list:** `topic` chooses from `[smart_sort] topics` (default
  `classify.DEFAULT_TOPICS`) plus "Other". It is kept only for an unsure item,
  when it is not "Other" and its probability also reaches `threshold`.
- Same privacy guarantees as 0008/0009: same server, same 127.0.0.1 port,
  same per-batch lifetime.

## Consequences

- KEV works by pointing `model_path` at its GGUF; chat models are unaffected.
- Topics from a decision model are already normalised and never invent a
  folder name; the user can tune the list to their life (e.g. "Tuition").
- A topic outside the list ends up as "Other" and is never suggested.
- `threshold` means a probability for decision models and a self-rating for
  chat models; the default 0.6 may need retuning per model.
- KEV's maximum number of options is undocumented; very large `expand`
  setups should be checked with the live test.

## Alternatives considered

- **A setting to choose the API:** detection makes it unnecessary.
- **Keep a chat model alongside for topics:** two models per batch, slower,
  and defeats the point.
- **No suggestions with decision models:** loses a feature for no gain.

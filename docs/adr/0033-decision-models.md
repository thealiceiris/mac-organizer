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
- **Parents fold into subfolders:** an `expand` parent and its subfolders
  split the probability for "it belongs under the parent", so the parent's
  share is added to its best subfolder and the parent is never the answer.
- **Threshold on probability:** the folded top probability must reach
  `threshold`; unset, it is 0.4 for decision models (0.6 for chat models).
  There is no "unsure" option; a flat distribution is unsure.
- **Batch size:** `llama-server` runs with `-b`/`-ub` 4096, since a decision
  model reads the question and all options in one physical batch (the default
  512 tokens fails past about a dozen folders with examples). An item that
  overflows the context (HTTP 500 from `/v1/systemone`) is unsure for that
  item only, never an outage.
- **Fixed topic list:** `topic` chooses from `[smart_sort] topics` (default
  `classify.DEFAULT_TOPICS`) plus "Other". It is kept only for an unsure item,
  when it is not "Other" and its probability also reaches `threshold`.
- Same privacy guarantees as 0008/0009: same server, same 127.0.0.1 port,
  same per-batch lifetime.

## Evidence

Measured on one user's real tree: 103 files with a known folder across 16
folders (21 candidates: 3 `expand` parents and their subfolders), plus 20
files that belong nowhere (recipes, manuals, a lease, a poem). Kev-4B Q4_K_M
and Qwen3.5-9B Q4_K_M (chat path), on an Apple-silicon Mac:

| | right folder at top | filed correctly | filed WRONG | nowhere-files filed | median s/file |
|---|---|---|---|---|---|
| chat, Qwen3.5-9B, threshold 0.6 | 81% | 81% | 19% | 17/20 | 15.7 |
| KEV, no folding, 0.6 | 58% | 1% | 0% | 0/20 | 7.3 |
| **KEV, folding, 0.4** | **84.5%** | **49.5%** | **1.9%** | **0/20** | **7.3** |
| KEV, folding, 0.4, folder names only | 65% | 47% | 8.7% | 12/20 | 4.8 |

The chat model rated almost every answer 0.95, so its threshold separated
nothing. Without folding, a parent took up to a third of the probability
from its own subfolders. Example filenames in the options matter. A
two-step question (top-level, then subfolder) was worse than folding at
every threshold. Topics on the 20 nowhere-files: 17/20 matched the expected
topic or "Other"; the 3 misses were just under the threshold (no topic,
not a wrong one).

## Consequences

- KEV works by pointing `model_path` at its GGUF; chat models are unaffected.
- Topics from a decision model are already normalised and never invent a
  folder name; the user can tune the list to their life (e.g. "Tuition").
- A topic outside the list ends up as "Other" and is never suggested.
- About half of the files are filed and half go to Misc with a topic, at
  about 2% wrong; the chat path files nearly everything and gets about one
  in five wrong. Lower `threshold` to file more, at more risk.
- KEV's maximum number of options is undocumented; very large `expand`
  setups should be checked with the live test.

## Alternatives considered

- **A setting to choose the API:** detection makes it unnecessary.
- **Keep a chat model alongside for topics:** two models per batch, slower,
  and defeats the point.
- **No suggestions with decision models:** loses a feature for no gain.

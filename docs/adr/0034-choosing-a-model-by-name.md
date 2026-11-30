# 0034. Choosing a model by name

- **Status:** Accepted
- **Date:** 2026-11-30
- **Related:** 0033 (decision models), 0033 (Apple Intelligence backend), `setup.py`

## Context

Smart sort now runs three kinds of model: a GGUF chat model, a GGUF decision
model (KEV) and Apple's on-device model. Picking one meant finding and
downloading a GGUF by hand, then `setup.py --model <path>`, or a separate
`--apple-intelligence` flag and a `backend` setting. People who want no
download, or a model other than the default, had no single place to choose.

Measured on one real tree (105 files with a known folder across 16 folders,
21 candidates, plus 20 files that belong nowhere):

| model | filed correctly | filed WRONG | nowhere-files filed | median s/file |
|---|---|---|---|---|
| KEV-4B, 0.4 | 49.5% | 1.9% | 0/20 | 7.3 |
| Qwen3.5-9B chat, 0.6 | 81% | 19% | 17/20 | 15.7 |
| Apple on-device, 0.6 | 58% | 22% | 5/20 | 2.8 |
| Apple on-device, 0.9 | 38% | 1% | 1/20 | 2.8 |

## Decision

- `[smart_sort] model` is `kev` (default), `qwen`, `apple` or `custom`.
  `custom` uses `model_path`. Unset, an older config keeps its meaning:
  `model_path` alone is `custom`, `backend = "apple"` is `apple`.
- `kev` and `qwen` are files in `models_dir` (default `~/models`), named in
  `classify.MODELS` with their URL, size and SHA-256.
- `setup.py --model <name|path>` is the one switch. A named GGUF is downloaded
  if missing (curl, resumable, HTTP/1.1, then size and SHA-256 checked; a bad
  file is deleted); `apple` builds and probes the helper. `rules.local.toml`
  changes only after that worked. `--apple-intelligence` is an alias.
- `install.sh` asks once, at a terminal, when no model is usable:
  `Model [kev]:`. No terminal or no answer sets nothing.
- `threshold` unset is 0.9 for `apple` (0.4 decision, 0.6 chat): Apple's model
  rates itself 0.6/0.85/0.9/0.95, and only 0.9 kept misfiles near 1%.

## Consequences

- KEV is what a new user gets by pressing Enter: the most accurate filing and
  the fewest misfiles, for a 3 GB download.
- Switching back and forth never re-downloads: present files of the right size
  are reused.
- A new named model is one `classify.MODELS` entry.

## Alternatives considered

- **Download in `get.sh` without asking:** 3 GB nobody agreed to.
- **Keep `backend` + `model_path` as the only settings:** two settings to
  change in step for one choice, and no download help.

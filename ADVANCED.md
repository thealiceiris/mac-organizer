# mac-organizer — advanced guide

The technical reference: every rule, setting and command. For the plain-language guide, see [README.md](README.md).

## Requirements

- macOS
- Python 3.11 or newer on your `PATH` (`brew install python`)
- For smart sort and notifications (optional, `install.sh` tells you which are missing):
  - `llama-server` (`brew install llama.cpp`) and a GGUF chat model
  - `pdftotext` (`brew install poppler`) to read PDFs
  - `terminal-notifier` (`brew install terminal-notifier`) to make the
    notification summary clickable (without it, plain macOS notifications are used)

Without these tools the rule-based routing still works; documents that need
the model go to `~/Documents/Misc`.

## Install

```bash
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/thealiceiris/mac-organizer/main/get.sh)"
```

`get.sh`:

1. Refuses to run without a terminal (`curl ... | bash` would hand
   `install.sh` a pipe and skip its questions), unless
   `MAC_ORGANIZER_ASSUME_YES=1` is set; refuses anything but macOS; needs
   `git` (`xcode-select --install`).
2. Finds Python 3.11+ on `PATH` or in `/opt/homebrew/bin` / `/usr/local/bin`.
   If there is none, asks before running `brew install python` (and points to
   https://brew.sh without Homebrew).
3. Clones the repo into `~/.mac-organizer`, or `git pull --ff-only`s an
   existing checkout (so the same line updates). Any other folder already at
   that path is left alone and the script stops.
4. Runs `install.sh` with that Python first on `PATH`.

`MAC_ORGANIZER_REPO_URL` and `MAC_ORGANIZER_DIR` override the source and the
destination. The manual equivalent:

```bash
git clone https://github.com/thealiceiris/mac-organizer.git ~/.mac-organizer
cd ~/.mac-organizer
./install.sh
```

`install.sh`:

1. Warns, with one `brew install ...` line, about any missing external tools
   (before anything is set up; a missing tool never stops the install).
   (launchd's `PATH` lacks Homebrew, so the check also looks in
   `/opt/homebrew/bin` and `/usr/local/bin`.)
2. Runs `setup.py`, which creates `~/Inbox`, `~/Media/Images`,
   `~/Media/Screenshots`, `~/Documents/Misc`, `~/Downloads/Installers`, and
   the state directory; detects your screenshot location; generates
   `rules.toml` and a personal `rules.local.toml`; installs the `launchd`
   agents (one per watched folder plus a 10-minute sweep — five, or four when
   your screenshots already land in a watched folder) and builds
   `~/Applications/Folder Suggestions.app` (`setup.py --agents`) — only when you
   said yes to loading the sorter, or were not asked; and copies the Obsidian vault template to `~/Notes`
   (never overwriting existing files).
3. Loads the agents with `launchctl`.
4. Prints a dry-run preview of what the router would do right now (smart-sort
   items show as `SMART? <file> (model decides; fallback ...)`: the preview
   never starts the model).

At a terminal, a first install also asks which model to use (Enter = KEV)
and runs `setup.py --model <choice>`. Without a model file, smart sort is off
and documents go to `~/Documents/Misc`; see "Changing the model".

Then open Obsidian and "Open folder as vault" → `~/Notes`.

## Setting up your folders

### Apple Intelligence backend

On Apple Silicon with macOS 26+, enable Apple Intelligence in System Settings
and wait for its on-device model to download. With Xcode Command Line Tools
installed, run from the checkout:

```bash
python3 setup.py --model apple
python3 setup.py
```

The first command builds `.build/apple-classify`, checks availability, and sets
`[smart_sort] model = "apple"` in `rules.local.toml` (`--apple-intelligence`
does the same). The second prepares
folders/rules without enabling background sorting. Neither moves existing files.
Use `route.py --backlog` to preview AI decisions before enabling `./install.sh`.

The Swift helper uses only `SystemLanguageModel.default` (on-device), with
guided structured output. It receives extracted document text over stdin and
returns JSON; the Python router still validates folder names and confidence.
Samples are limited to 4,000 characters to leave room in Apple's context window.
Refused or oversized requests use the existing safe fallback, not a guessed
destination. An unavailable model uses the existing outage/backoff handling.
No GGUF model or llama-server is needed. Unset, `threshold` is 0.9 for this
model: it rates itself 0.6 to 0.95, and lower thresholds misfiled about one
file in five (ADR 0034). `setup.py --model kev` (or any other) switches back.
Re-run `setup.py --model apple` after updating the Swift helper.

mac-organizer suggests folders and asks. The answer is always no until you say
yes: nothing is created and nothing is started without your approval.

**New to this (an empty Documents folder).** When `./install.sh` (or
`python3 setup.py`) runs in a terminal and `~/Documents` has no folders of
your own, it asks once:

```
Your Documents folder is empty. Create starter folders Work, School, Finance, Health, Personal, Travel? [y/N]
```

Only `y` or `yes` creates them; anything else (or just Enter) does not, and it
is not asked again. Change the names under `[setup] starter_folders` in
`rules.local.toml`.

**Already have a lot of files.** If `~/Downloads` has more than 50 items or
`~/Documents` more than 20 loose files, `./install.sh` tells you and asks
`Load the background sorter now? [y/N]`. Answering no sets up folders and
rules but writes no `launchd` agents, so nothing starts, not even at your next
login; run `./install.sh` again when you are ready. Preview first, then
approve (`python3 setup.py` on its own never writes or removes agents either):

```bash
python3 setup.py
python3 route.py --backlog ~/Downloads ~/Documents
```

Open the report. Besides the usual lines, topics the model keeps seeing may
appear as commented-out suggestions:

```
#NEWFOLDER	<topic>	Taxes	7	return.pdf, w2.pdf
```

Remove the `#` before a `NEWFOLDER` line to accept it; edit only the folder name
column (the third one). Leave the `#` and it is skipped. Then run
`python3 route.py --backlog --apply <report>`. A name that is empty, contains
`/`, starts with `.`, already exists or is nearly the same as an existing
folder creates nothing (a near-duplicate offers the existing folder instead).
Loose files in `~/Documents` are included in the preview; the live sorter never
touches `~/Documents`. To preview what is already in `~/Documents/Misc`:

```bash
python3 route.py --backlog ~/Documents/Misc
```

**Day to day.** When at least three files in `~/Documents/Misc` look like they
belong together you get one notification at most every 24 hours:

> 7 files in Misc look like Taxes. Open Folder Suggestions to review.

Open the **Folder Suggestions** app (in `~/Applications`, or via Spotlight;
it runs `python3 route.py --review-pending`). Clicking the notification also
works where macOS lets terminal-notifier run a click action. Either way you get
a dialog, `Create a "Taxes" folder in Documents?`, with the
buttons `Not now` (asks again after 7 days), `Never suggest this` and
`Create & move` (the default). The folder is created, and the listed files
still in Misc are moved into it, only on `Create & move` (a file that arrived
after the notification waits for a later suggestion). A name that cannot be
used brings the dialog back with the reason on top. If a sort is running, the
answer waits for it; should it still be busy after 15 minutes, the
notification shows the exact command to run instead. An unanswered suggestion
expires after 7 days and counts as `Not now`. With nothing waiting, the app
says "No folder suggestions right now." Without `terminal-notifier` there is no
notification, but the app still works; you can also answer from the terminal:

```bash
python3 route.py --suggestions
python3 route.py --accept-suggestion <topic> --name "<folder name>"   # quote a two-word topic
python3 route.py --decline-suggestion <topic>          # not now
python3 route.py --decline-suggestion <topic> --never  # never suggest this
```

**Subfolders as candidates.** The model can also file into the subfolders of
folders you name in `expand`. Set it in `rules.local.toml`:

```toml
[smart_sort]
expand = ["School", "Work"]
```

The default is `["Academics"]`. Each listed top-level folder contributes its
first-level subfolders.

## What gets moved where

Routing is defined in `rules.toml` (generated from `rules.default.toml`).
Defaults:

| From | What | To |
| --- | --- | --- |
| Screenshots folder | `Screenshot *`, `Screen Recording *` | `~/Media/Screenshots/YYYY-MM/`, renamed `YYYY-MM-DD_HH-MM-SS` |
| `~/Desktop` | `.app` bundles | `~/Downloads/Installers` |
| `~/Desktop` | everything else (after 60s) | `~/Inbox` |
| `~/Downloads`, `~/Inbox` | images (incl. `svg`) | `~/Media/Images` |
| `~/Downloads`, `~/Inbox` | audio | `~/Media/Audio` |
| `~/Downloads`, `~/Inbox` | video | `~/Media/Video` |
| `~/Downloads`, `~/Inbox` | `.md` / `.txt` | `~/Notes/00-Inbox` |
| `~/Downloads`, `~/Inbox` | dmg / pkg | `~/Downloads/Installers` |
| `~/Downloads`, `~/Inbox` | keys and certificates (`pem p12 pfx cer crt asc gpg pgp`) | `~/Documents/Keys` (permissions 700) |
| `~/Downloads`, `~/Inbox` | `.ics` calendar invites | Trash, after 24 hours |
| `~/Downloads`, `~/Inbox` | zip / tar / gz archives containing an installer | `~/Downloads/Installers` |
| `~/Downloads`, `~/Inbox` | other archives, documents (pdf, office, csv, ...) | smart sort (below), else `~/Documents/Misc` |
| `~/Downloads`, `~/Inbox` | code and notebooks (`py ipynb html js json sh ...`) | smart sort, else `~/Documents/Misc` |
| `~/Downloads` only | folders | `.app` bundles to Installers, the rest smart sort, else `~/Documents/Misc` |
| `~/Downloads`, `~/Inbox` | anything else no rule places (`.epub`, `.class`, ...) | `~/Documents/Misc` |

Archives are opened (read-only, never extracted to disk) to see whether they
hold an installer. Anything no rule places goes to `~/Documents/Misc`; an `.ics` younger than a day waits until it can be trashed. Files are never
overwritten (name collisions get a ` -2` suffix); the only things ever deleted
are byte-identical duplicates and old `.ics` files, and both go to the Trash,
not oblivion. Files newer than 60 seconds and partial downloads (`.crdownload`,
`.part`, `.download`, `.tmp`) are skipped. Folders are handled in `~/Downloads`
only.

## Smart sort

For documents, archives, code and folders, a local model reads a sample of the
content (for an archive, the names inside it; for a folder, up to 200 of its
paths and a few documents near its top) and picks the best existing folder. The candidates are the top-level
folders of `~/Documents` (except `Inbox`, `Keys` and `Misc`) plus the folders one level
inside `~/Documents/Academics` if you have one. **It does not create folders on its own** (it can only
*suggest* them, see "Setting up your folders"):
if the model is unsure (confidence below the `threshold`, default 0.6, or 0.4 for decision models), or no
folder fits, the item goes to `~/Documents/Misc` (the rule's `dest`).

Privacy: everything is on-device. `llama-server` is started for each batch,
listens on `127.0.0.1` only, is called with proxies bypassed, and is stopped
when the batch ends (`--reasoning off`, `--offline`). Nothing is sent over the
network, and nothing stays resident between batches.

Settings live in `rules.local.toml`, which is created on install, git-ignored
and never overwritten. Smart sort stays off until you set the model path
(an unset or missing model counts as "model missing": rule fallbacks apply and
you get at most one notice a day):

```toml
[smart_sort]
model_path = "~/models/your-model.gguf"
```

Rules in `rules.local.toml` are evaluated before the shipped ones, so you can
add personal rules there (see the commented example in the file).

### Changing the model

```bash
python3 setup.py --model kev     # default: KEV-4B decision model, 3 GB
python3 setup.py --model qwen    # Qwen3.5-9B chat model, 6.2 GB
python3 setup.py --model apple   # Apple Intelligence, no download
python3 setup.py --model ~/models/other.gguf   # any GGUF chat or decision model
```

This sets `model` under `[smart_sort]` in `rules.local.toml` (`kev`, `qwen`,
`apple` or `custom`; `custom` uses `model_path`). KEV and Qwen are downloaded
into `models_dir` (default `~/models`) the first time, resumably, and checked
against their SHA-256; a file already there is reused, so switching back and
forth downloads nothing. Set `models_dir` first if your models live elsewhere:

```toml
[smart_sort]
models_dir = "~/AI/models"
```

With nothing set, `model` is `kev`. Older settings keep working: `model_path`
alone means `custom`, `backend = "apple"` means `apple`. The next batch uses
the new model. To check that a model behaves, run the opt-in live test,
which starts the real server and classifies a few sample documents:

```bash
MAC_ORGANIZER_LIVE=1 MAC_ORGANIZER_MODEL=~/models/your-model.gguf \
  python3 -m pytest tests/test_classify_live.py -q -s
```

Smaller models are faster; larger ones are more accurate on ambiguous files.

### Decision models (KEV)

A native decision model such as [KEV](https://huggingface.co/ggml-org/Kev-4B-GGUF)
is the default (`setup.py --model kev`); any other decision model works through
`--model <path>` with no extra setting. When `llama-server` reports the model as a
decision model, smart sort asks llama.cpp's `/v1/systemone` endpoint instead of
chatting: the model returns a probability for every candidate folder in one
pass. A folder in `expand` passes its share to its best subfolder, and
`threshold` applies to that probability (not to a confidence the model writes
about itself). Unset, `threshold` is 0.4 for decision models and 0.6 for chat
models. Needs a llama.cpp build with `/v1/systemone` (`brew upgrade
llama.cpp`). ADR 0033 has the measurements behind these defaults.

A decision model cannot write a topic for an unsure item, so it picks one from
a fixed list (or "Other", which gives no topic). Change the list in
`rules.local.toml`:

```toml
[smart_sort]
topics = ["Taxes", "Receipts", "Tuition", "Internships"]
```

The default list is in `classify.py` (`DEFAULT_TOPICS`). A topic needs the same
`threshold` as a folder before it counts toward a suggestion.

## Duplicates

A file that is byte-identical to one already at the destination is moved to the
Trash instead of being stored again (and logged).

## Notifications

You get a notification when the model starts on a batch and a summary when it
ends (also when smart-sorted items moved without the model, e.g. to
Misc). With `terminal-notifier` installed, clicking the summary opens a report
of what went where; without it, mac-organizer falls back to macOS's built-in
`osascript display notification` (not clickable). Batches handled purely by
rules are silent.

Notifications show a folder icon. macOS takes a notification's icon from the
app that sends it, so `./install.sh` makes a copy of `terminal-notifier.app`
with the system folder icon and its own id (`com.mac-organizer.notifier`) at
`~/.local/state/mac-organizer/mac-organizer.app`, ad-hoc signed. It appears as
**mac-organizer** in System Settings → Notifications and asks for permission
once. If the copy cannot be made, notifications come from terminal-notifier
itself (Terminal icon).

"Files are being sorted…" is sent only once the model has started; a run that
sent it always ends with a summary. If the model cannot be started (or its
file is missing), you get at most one notice a day saying files will wait in
Misc, and a model that failed to start is not tried again for 24 hours.
An item the model fails on three sweeps in a row is left where it is until it
changes. `llama-server`'s own output from the last start is in
`~/.local/state/mac-organizer/llama-server.log`.

## Learning from your corrections

If you move a sorted file to a different folder in Finder, mac-organizer
notices (within a 30-day window) and remembers. Similar past corrections are
shown to the model as examples on later runs. "Unsure" verdicts
are cached too, so a file the model could not place is not re-classified on
every sweep; that cache is dropped when the set of candidate folders changes or
you make a new correction. This memory lives in
`~/.local/state/mac-organizer`.

## Disk images

Mounted installer disk images (`.dmg`) are ejected automatically once they have
been mounted for 15 minutes. It is never forced: an image that is busy stays
mounted.

## Cleaning up a backlog

To sort an existing pile in one go, plan first, review, then apply:

```bash
python3 ~/.mac-organizer/route.py --backlog --dry-run ~/Documents/Inbox ~/Downloads
```

This moves nothing and prints the path of a TSV report in
`~/.local/state/mac-organizer/reports/`, one line per proposed action. Open it
and delete any line you do not want (your veto), then:

```bash
python3 ~/.mac-organizer/route.py --backlog --apply ~/.local/state/mac-organizer/reports/backlog-XXXX.tsv
```

Each remaining line is validated again before it runs; malformed lines abort
the apply, and files that changed since the plan was made are skipped.
Vetoed lines for items in `~/Downloads` are remembered: the regular sorting
leaves those items alone until they change.

## Upgrading from v1

Do the first v2 clean-up as a reviewed backlog, with the agents stopped so
nothing moves behind your back:

1. Stop the v1 agents: `./uninstall.sh` (your files and rules stay).
2. Run `python3 setup.py`. It backs up your existing `rules.toml` to
   `rules.toml.v1.bak`, generates the v2 rules and a `rules.local.toml`
   (it writes no `launchd` agents, so nothing starts). Re-apply your own edits
   through `rules.local.toml`.
3. Set `model_path` under `[smart_sort]` in `rules.local.toml`.
4. Plan the backlog, review the report, then apply it:
   `python3 route.py --backlog ~/Documents/Inbox ~/Downloads`, then
   `python3 route.py --backlog --apply <report>` (see "Cleaning up a backlog").
5. Load the agents: `./install.sh`.

## Changing the rules

Edit `~/.mac-organizer/rules.toml` (or add rules to `rules.local.toml`, which
are evaluated first). Each `[[rule]]` has a `source` folder and an `action`:

- `move`: move to `dest`;
- `move_and_timestamp`: move to `dest`, renamed to its date and time;
- `trash`: move to the Trash (no `dest`);
- `smart`: let the model pick a folder in `~/Documents`; `dest` is the
  fallback when it is unsure (`dest = ""`: the item stays where it is);
- `skip`: leave matching items alone (shadows later rules).

Optional filters, all of which must match:

- `ext`: list of extensions; `glob`: a name pattern; `min_age_seconds`;
- `kind`: `"file"` (default) or `"dir"` for folders (folders are handled in
  `~/Downloads`, and `.app` bundles on the Desktop); symlinks never match;
- `name_regex`: a case-insensitive regular expression searched in the name;
- `has_installer`: `true`/`false`, for archives: whether one holds an `.app`,
  `.pkg`, `.dmg`, `.exe` or `.msi`.

Rules are evaluated top to bottom per source folder; the first match wins. A
rule with an unknown `kind` or a `name_regex` that does not compile is
reported when the rules load (naming the rule) and nothing is moved.

Changing the filters or the `dest` of a rule needs no restart — the next run
picks up the changes. **Adding a rule with a new `source` folder does need
`./install.sh` re-run**: the agents watch a fixed set of folders
(`~/Downloads`, `~/Desktop`, `~/Inbox`, and your screenshot folder), so a
folder nothing watches is never visited. `dest` folders may be anywhere under
your home directory; a destination outside `$HOME` is refused and logged.

To preview without moving anything:

```bash
python3 ~/.mac-organizer/route.py --dry-run
```

## Logs

Every move is logged to `~/.local/state/mac-organizer/actions.log`, one line
per action, naming the path the file actually landed on. Agent stdout/stderr
go to `~/.local/state/mac-organizer/com.mac-organizer.*.log`.

Several agents can fire at once, so each run takes an exclusive lock on
`~/.local/state/mac-organizer/route.lock`; a run that finds the lock held
exits immediately (the next trigger or the 10-minute sweep picks the work
up). Destination names are claimed atomically, so even concurrent runs never
overwrite a file — collisions get a ` -2` suffix.

## After changing your screenshot location or upgrading Python

Re-run `./install.sh`. It regenerates the agents and the Folder Suggestions
app (the Python path is baked into both) and, if `rules.toml` does not yet exist, regenerates it with the
new screenshot path. To force `rules.toml` regeneration, delete it first
(your edits will be lost).

## Uninstall

```bash
cd ~/.mac-organizer
./uninstall.sh
```

Removes the `launchd` agents, `~/Applications/Folder Suggestions.app` and the
folder-icon notifier. Your
files, `rules.toml`, `~/Notes`, and logs are left in place.

## Optional Obsidian plugins

The vault ships with core plugins configured (Templates, Daily Notes, Tags).
For faster capture, consider the community plugins **Templater** and
**QuickAdd** — install them from within Obsidian.

## Development

```bash
python3 -m pytest -q
```

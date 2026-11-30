import plistlib
import subprocess
from pathlib import Path

import route
import setup


class _FakeCompleted:
    def __init__(self, stdout):
        self.stdout = stdout


def test_detect_screenshot_dir_reads_defaults(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))

    def fake_run(cmd, capture_output, text, check):
        assert cmd[:2] == ["defaults", "read"]
        return _FakeCompleted(str(tmp_path / "Pictures/Screenshots") + "\n")

    assert setup.detect_screenshot_dir(runner=fake_run) == tmp_path / "Pictures/Screenshots"


def test_detect_screenshot_dir_falls_back_to_desktop(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))

    def fake_run(cmd, capture_output, text, check):
        raise subprocess.CalledProcessError(1, cmd)

    assert setup.detect_screenshot_dir(runner=fake_run) == tmp_path / "Desktop"


def test_make_dirs_creates_only_state_and_keys(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    setup.make_dirs({tmp_path / "Media/Images", tmp_path / "Documents/Keys"})
    assert setup.state_dir().is_dir()
    assert (tmp_path / "Documents/Keys").stat().st_mode & 0o777 == 0o700
    assert not (tmp_path / "Media").exists()  # made by the first move into it


def test_write_rules_substitutes_and_respects_existing(tmp_path):
    default = tmp_path / "rules.default.toml"
    default.write_text('source = "@@SCREENSHOT_DIR@@"\n')
    out = tmp_path / "rules.toml"

    assert setup.write_rules(default, out, Path("/home/me/Pictures/Screenshots")) is True
    assert out.read_text() == 'source = "/home/me/Pictures/Screenshots"\n'

    assert setup.write_rules(default, out, Path("/other")) is False
    assert "/home/me/Pictures/Screenshots" in out.read_text()


def test_install_agents_writes_five_valid_plists(monkeypatch, tmp_path):
    """A custom screenshot folder gets its own agent: 3 sources + shots + sweep."""
    monkeypatch.setenv("HOME", str(tmp_path))
    shots = tmp_path / "Pictures/Screenshots"
    written = setup.install_agents(
        "/opt/homebrew/bin/python3", tmp_path / "repo/route.py", shots
    )
    assert len(written) == 5
    labels = set()
    for path in written:
        assert path.parent == tmp_path / "Library/LaunchAgents"
        data = plistlib.loads(path.read_bytes())
        labels.add(data["Label"])
    assert labels == set(setup.agent_labels(shots))
    assert f"{setup.LABEL_PREFIX}.screenshots" in labels

    sweep = tmp_path / "Library/LaunchAgents/com.mac-organizer.sweep.plist"
    sweep_data = plistlib.loads(sweep.read_bytes())
    assert sweep_data["StartInterval"] == setup.SWEEP_INTERVAL
    assert str(shots) in sweep_data["ProgramArguments"]


def test_install_agents_does_not_duplicate_the_screenshot_dir(monkeypatch, tmp_path):
    """I5: stock Macs report ~/Desktop, which is already a watched source."""
    monkeypatch.setenv("HOME", str(tmp_path))
    desktop = tmp_path / "Desktop"
    written = setup.install_agents(
        "/opt/homebrew/bin/python3", tmp_path / "repo/route.py", desktop
    )

    assert len(written) == 4
    labels = {plistlib.loads(p.read_bytes())["Label"] for p in written}
    assert labels == set(setup.agent_labels(desktop))
    assert f"{setup.LABEL_PREFIX}.screenshots" not in labels

    watch_paths = [
        plistlib.loads(p.read_bytes()).get("WatchPaths", [None])[0] for p in written
    ]
    assert watch_paths.count(str(desktop)) == 1

    sweep_data = plistlib.loads(
        (tmp_path / "Library/LaunchAgents/com.mac-organizer.sweep.plist").read_bytes()
    )
    dirs = sweep_data["ProgramArguments"][2:]
    assert dirs == list(dict.fromkeys(dirs))
    assert dirs.count(str(desktop)) == 1


def test_install_agents_removes_agents_it_no_longer_generates(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    route_py = tmp_path / "repo/route.py"
    setup.install_agents("/usr/bin/python3", route_py, tmp_path / "Pictures/Screenshots")
    stale = tmp_path / "Library/LaunchAgents/com.mac-organizer.screenshots.plist"
    assert stale.exists()

    written = setup.install_agents("/usr/bin/python3", route_py, tmp_path / "Desktop")

    assert not stale.exists()
    assert sorted(
        (tmp_path / "Library/LaunchAgents").glob("com.mac-organizer.*.plist")
    ) == sorted(written)


def test_copy_vault_template_never_overwrites(tmp_path):
    src = tmp_path / "vault-template"
    (src / "_templates").mkdir(parents=True)
    (src / "_templates/daily.md").write_text("TEMPLATE")
    dest = tmp_path / "Notes"
    (dest / "_templates").mkdir(parents=True)
    (dest / "_templates/daily.md").write_text("USER EDIT")

    setup.copy_vault_template(src, dest)

    assert (dest / "_templates/daily.md").read_text() == "USER EDIT"


def test_copy_vault_template_copies_new_files(tmp_path):
    src = tmp_path / "vault-template"
    (src / ".obsidian").mkdir(parents=True)
    (src / ".obsidian/app.json").write_text("{}")
    dest = tmp_path / "Notes"

    setup.copy_vault_template(src, dest)

    assert (dest / ".obsidian/app.json").read_text() == "{}"


def _rules(tmp_path, local=""):
    (tmp_path / "rules.toml").write_text(
        (setup.REPO / "rules.default.toml").read_text().replace("@@SCREENSHOT_DIR@@", "~/Desktop"))
    (tmp_path / "rules.local.toml").write_text(local)
    return route.load_config(tmp_path / "rules.toml", tmp_path / "rules.local.toml").rules


def test_live_dests_default_rules_feed_inbox_notes_and_keys(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    dests = setup.live_dests(_rules(tmp_path), tmp_path / "Desktop")
    for d in ("Inbox", "Notes/00-Inbox", "Documents/Keys", "Documents/Misc", "Media/Images"):
        assert tmp_path / d in dests, d


def test_live_dests_skip_rules_hidden_by_local_overrides(monkeypatch, tmp_path):
    """Local rules that catch everything first leave Inbox, Notes and Media unused."""
    monkeypatch.setenv("HOME", str(tmp_path))
    local = """
[[rule]]
source = "~/Desktop"
action = "move"
dest = "~/Downloads"
min_age_seconds = 60

[[rule]]
source = "~/Desktop"
kind = "dir"
action = "skip"

[[rule]]
source = "~/Downloads"
ext = ["pem"]
action = "move"
dest = "~/Projects/Keys"

[[rule]]
source = "~/Downloads"
kind = "dir"
action = "skip"

[[rule]]
source = "~/Downloads"
action = "move"
dest = "~/Projects/Misc"
"""
    dests = setup.live_dests(_rules(tmp_path, local), tmp_path / "Desktop")
    # young screenshots (under 60s) still hit the shipped rule; made only when one arrives
    assert dests == {tmp_path / "Downloads", tmp_path / "Projects/Keys", tmp_path / "Projects/Misc",
                     tmp_path / "Media/Screenshots"}


def test_live_dests_watch_an_existing_inbox(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "Inbox").mkdir()
    local = '[[rule]]\nsource = "~/Desktop"\naction = "move"\ndest = "~/Downloads"\nmin_age_seconds = 60\n'
    assert tmp_path / "Notes/00-Inbox" in setup.live_dests(_rules(tmp_path, local), tmp_path / "Desktop")


def test_install_agents_without_inbox(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    written = setup.install_agents("/usr/bin/python3", tmp_path / "repo/route.py",
                                   tmp_path / "Desktop", inbox=False)
    labels = {plistlib.loads(p.read_bytes())["Label"] for p in written}
    assert labels == set(setup.agent_labels(tmp_path / "Desktop", inbox=False))
    assert f"{setup.LABEL_PREFIX}.inbox" not in labels and len(written) == 3


def test_migrate_rules_backs_up_v1_file(tmp_path):
    out = tmp_path / "rules.toml"
    out.write_text("# Default routing rules\n[[rule]]\n")
    backup = setup.migrate_rules(out)
    assert backup == tmp_path / "rules.toml.v1.bak"
    assert backup.read_text().startswith("# Default routing rules")
    assert not out.exists()


def test_migrate_rules_leaves_v2_file(tmp_path):
    out = tmp_path / "rules.toml"
    out.write_text("# mac-organizer v2\n[[rule]]\n")
    assert setup.migrate_rules(out) is None
    assert out.exists()
    assert setup.migrate_rules(tmp_path / "absent.toml") is None


def test_write_local_rules_never_overwrites(tmp_path):
    template = tmp_path / "rules.local.default.toml"
    template.write_text("[smart_sort]\n")
    out = tmp_path / "rules.local.toml"
    assert setup.write_local_rules(template, out) is True
    out.write_text("mine\n")
    assert setup.write_local_rules(template, out) is False
    assert out.read_text() == "mine\n"


def test_documents_is_empty_ignores_own_folders(tmp_path):
    docs = tmp_path / "Documents"
    assert setup.documents_is_empty(docs)  # missing folder counts as empty
    for name in ("Misc", "Keys", "Inbox", ".hidden"):
        (docs / name).mkdir(parents=True, exist_ok=True)
    (docs / "loose.txt").write_text("x")
    assert setup.documents_is_empty(docs)
    (docs / "Taxes").mkdir()
    assert not setup.documents_is_empty(docs)


def test_starter_folders_only_on_yes_and_asked_once(tmp_path):
    docs, state = tmp_path / "Documents", tmp_path / "state"
    names = ("Work", "School")
    prompts = []

    def no(prompt):
        prompts.append(prompt)
        return "maybe"

    assert setup.offer_starter_folders(names, docs, state, ask=no, interactive=True) == []
    assert not (docs / "Work").exists()
    assert prompts == [
        "Your Documents folder is empty. Create starter folders Work, School? [y/N] "
    ]
    # asked once: a later yes is never even requested
    assert setup.offer_starter_folders(names, docs, state, ask=lambda p: "y", interactive=True) == []
    assert not (docs / "Work").exists()

    state2 = tmp_path / "state2"
    made = setup.offer_starter_folders(names, docs, state2, ask=lambda p: " YES ", interactive=True)
    assert made == [docs / "Work", docs / "School"]
    assert (docs / "School").is_dir()


def test_starter_eof_is_no_and_nonempty_documents_not_asked(tmp_path):
    docs = tmp_path / "Documents"

    def eof(prompt):
        raise EOFError

    assert setup.offer_starter_folders(("Work",), docs, tmp_path / "s", ask=eof, interactive=True) == []
    assert not (docs / "Work").exists()
    (docs / "Existing").mkdir(parents=True)

    def boom(prompt):
        raise AssertionError("must not ask")

    assert setup.offer_starter_folders(("Work",), docs, tmp_path / "s2", ask=boom, interactive=True) == []


def test_starter_not_asked_when_not_interactive(tmp_path):
    docs, state = tmp_path / "Documents", tmp_path / "state"

    def boom(prompt):
        raise AssertionError("must not ask")

    assert setup.offer_starter_folders(("Work",), docs, state, ask=boom, interactive=False) == []
    assert not (docs / "Work").exists()
    assert not (state / "starter-asked").exists()


def test_starter_names_come_from_config(tmp_path):
    rules = tmp_path / "rules.toml"
    rules.write_text('[setup]\nstarter_folders = ["A", "B"]\n')
    assert setup.starter_names(rules, tmp_path / "rules.local.toml") == ("A", "B")
    import route
    assert setup.starter_names(tmp_path / "missing.toml", None) == route.DEFAULT_STARTER_FOLDERS


def test_starter_prompt_lists_only_valid_names(tmp_path):
    prompts = []
    made = setup.offer_starter_folders(
        ("Work", "a/b", ".hid"), tmp_path / "Documents", tmp_path / "s",
        ask=lambda p: prompts.append(p) or "y", interactive=True,
    )
    assert prompts == ["Your Documents folder is empty. Create starter folders Work? [y/N] "]
    assert made == [tmp_path / "Documents" / "Work"]

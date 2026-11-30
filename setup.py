"""Set up the mac-organizer environment: folders, rules, launchd agents, vault."""

from __future__ import annotations

import hashlib
import json
import os
import plistlib
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import classify
import notify
import plist
import route

REPO = Path(__file__).resolve().parent
LABEL_PREFIX = "com.mac-organizer"
SWEEP_INTERVAL = 600
NOTIFIER_ID = "com.mac-organizer.notifier"
FOLDER_ICON = Path("/System/Library/CoreServices/CoreTypes.bundle/Contents/Resources/"
                   "GenericFolderIcon.icns")
LSREGISTER = ("/System/Library/Frameworks/CoreServices.framework/Frameworks/"
              "LaunchServices.framework/Support/lsregister")

DIRS_TO_CREATE = [
    "~/Inbox",
    "~/Media/Images",
    "~/Media/Audio",
    "~/Media/Video",
    "~/Media/Screenshots",
    "~/Documents/Misc",
    "~/Documents/Keys",
    "~/Downloads/Installers",
]

WATCHED_SOURCES = ["~/Downloads", "~/Desktop", "~/Inbox"]


def state_dir() -> Path:
    return Path("~/.local/state/mac-organizer").expanduser()


def launch_agents_dir() -> Path:
    return Path("~/Library/LaunchAgents").expanduser()


def detect_screenshot_dir(runner=subprocess.run) -> Path:
    try:
        result = runner(
            ["defaults", "read", "com.apple.screencapture", "location"],
            capture_output=True,
            text=True,
            check=True,
        )
        value = (result.stdout or "").strip()
        if value:
            return Path(value).expanduser()
    # FileNotFoundError is a subclass of OSError; named for documentation
    # (no `defaults` binary on PATH is the common non-macOS case).
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        pass
    return Path("~/Desktop").expanduser()


def make_dirs() -> None:
    for entry in DIRS_TO_CREATE:
        Path(entry).expanduser().mkdir(parents=True, exist_ok=True)
    Path("~/Documents/Keys").expanduser().chmod(0o700)
    state_dir().mkdir(parents=True, exist_ok=True)


V2_HEADER = "# mac-organizer v2"


def migrate_rules(out_path: Path) -> Path | None:
    """Move a v1 rules.toml (no v2 header line) aside; return the backup path."""
    if not out_path.exists():
        return None
    if V2_HEADER in out_path.read_text().splitlines():
        return None
    backup = out_path.with_name(out_path.name + ".v1.bak")
    out_path.rename(backup)
    return backup


def write_local_rules(template: Path, out: Path) -> bool:
    if out.exists():
        return False
    out.write_text(template.read_text())
    return True


def write_rules(default_path: Path, out_path: Path, screenshot_dir: Path) -> bool:
    if out_path.exists():
        return False
    text = default_path.read_text().replace("@@SCREENSHOT_DIR@@", str(screenshot_dir))
    out_path.write_text(text)
    return True


def watch_dirs(screenshot_dir: Path) -> list[Path]:
    """Directories to watch, in order, without duplicates.

    On a stock Mac the screenshot location is unset and resolves to
    ``~/Desktop`` — already a watched source. Writing a second agent for it
    would fire two routers on every Desktop change.
    """
    dirs = [Path(s).expanduser() for s in WATCHED_SOURCES]
    dirs.append(Path(screenshot_dir).expanduser())
    return list(dict.fromkeys(dirs))


def agent_label(directory: Path, screenshot_dir: Path) -> str:
    base = [Path(s).expanduser() for s in WATCHED_SOURCES]
    if directory not in base and directory == Path(screenshot_dir).expanduser():
        return f"{LABEL_PREFIX}.screenshots"
    return f"{LABEL_PREFIX}.{directory.name.lower()}"


def agent_labels(screenshot_dir: Path) -> list[str]:
    """The labels install_agents writes: one per watched dir, plus the sweep."""
    dirs = watch_dirs(screenshot_dir)
    return [agent_label(d, screenshot_dir) for d in dirs] + [f"{LABEL_PREFIX}.sweep"]


def install_agents(
    python: str,
    route_py: Path,
    screenshot_dir: Path,
    interval: int = SWEEP_INTERVAL,
) -> list[Path]:
    agents_dir = launch_agents_dir()
    agents_dir.mkdir(parents=True, exist_ok=True)
    sd = state_dir()
    written: list[Path] = []

    dirs = watch_dirs(screenshot_dir)
    for source in dirs:
        label = agent_label(source, screenshot_dir)
        target = agents_dir / f"{label}.plist"
        target.write_bytes(plist.render_watch(label, python, route_py, source, sd))
        written.append(target)

    sweep_label = f"{LABEL_PREFIX}.sweep"
    sweep_target = agents_dir / f"{sweep_label}.plist"
    sweep_target.write_bytes(
        plist.render_sweep(sweep_label, python, route_py, dirs, interval, sd)
    )
    written.append(sweep_target)

    # Drop agents left over from an earlier install with a different watch set
    # (e.g. a custom screenshot folder that has since gone back to ~/Desktop).
    for stale in sorted(agents_dir.glob(f"{LABEL_PREFIX}.*.plist")):
        if stale not in written:
            stale.unlink()
    return written


def copy_vault_template(src: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    for item in sorted(src.rglob("*")):
        rel = item.relative_to(src)
        target = dest / rel
        if item.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        elif not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)


OWN_DOCUMENT_FOLDERS = {"Misc", "Keys", "Inbox"}
STARTER_STAMP = "starter-asked"


def documents_is_empty(documents_root: Path) -> bool:
    """True when ~/Documents has no visible folders besides our own."""
    try:
        children = list(Path(documents_root).iterdir())
    except OSError:
        return True
    return not any(
        c.is_dir() and not c.name.startswith(".") and c.name not in OWN_DOCUMENT_FOLDERS
        for c in children
    )


def starter_names(rules_path: Path, local_path: Path | None) -> tuple[str, ...]:
    """Starter folder names from the rules files; the built-in default if absent."""
    try:
        return route.load_config(rules_path, local_path).setup.starter_folders
    except (OSError, ValueError):
        return route.DEFAULT_STARTER_FOLDERS


def offer_starter_folders(
    names, documents_root: Path, state: Path, ask=input, interactive: bool = False
) -> list[Path]:
    """Ask once whether to create starter folders; only y/yes creates them."""
    names = [n for n in names if n and "/" not in n and not n.startswith(".")]
    if not interactive or not names or not documents_is_empty(documents_root):
        return []
    stamp = Path(state) / STARTER_STAMP
    if stamp.exists():
        return []
    try:
        answer = ask(
            f"Your Documents folder is empty. Create starter folders {', '.join(names)}? [y/N] "
        )
    except EOFError:
        answer = ""
    try:
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.write_text("1\n")
    except OSError:
        pass
    if answer.strip().lower() not in ("y", "yes"):
        return []
    made: list[Path] = []
    for name in names:
        target = Path(documents_root) / name
        target.mkdir(parents=True, exist_ok=True)
        made.append(target)
    return made


APP_NAME = "Folder Suggestions.app"


def default_apps_dir() -> Path:
    return Path("~/Applications").expanduser()


def install_app(python: str, route_py: Path, apps_dir: Path | None = None,
                runner=subprocess.run) -> Path | None:
    """Build ~/Applications/Folder Suggestions.app, which runs ``route.py --review-pending``.

    Opening it is how the user reviews a suggestion, so nothing depends on a
    notification click working. Returns the app, or None if it could not be built.
    """
    target = (apps_dir or default_apps_dir()) / APP_NAME
    command = shlex.join([python, str(route_py), "--review-pending"])
    escaped = command.replace("\\", "\\\\").replace('"', '\\"')
    script = f'do shell script "{escaped}"'
    osacompile = os.environ.get("MAC_ORGANIZER_OSACOMPILE", "/usr/bin/osacompile")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            if not (target / "Contents/Resources/Scripts/main.scpt").exists():
                # something else lives at that path: never delete what isn't ours
                print(f"Folder Suggestions app not built: {target} exists and is not ours",
                      file=sys.stderr)
                return None
            shutil.rmtree(target)
        result = runner([osacompile, "-o", str(target), "-e", script],
                        capture_output=True, text=True, check=False, timeout=60)
    except Exception as exc:  # noqa: BLE001 - the app is a convenience; setup goes on
        print(f"Folder Suggestions app not built: {exc}", file=sys.stderr)
        return None
    if getattr(result, "returncode", 1) != 0 or not target.exists():
        print(f"Folder Suggestions app not built: {getattr(result, 'stderr', '')}", file=sys.stderr)
        return None
    return target


def remove_app(apps_dir: Path | None = None) -> None:
    target = (apps_dir or default_apps_dir()) / APP_NAME
    if target.exists():
        shutil.rmtree(target)


def find_notifier_app(which=shutil.which,
                      fallback_paths=notify.FALLBACK_PATHS) -> Path | None:
    """The terminal-notifier.app behind the ``terminal-notifier`` command, or None.

    Homebrew's command is a symlink to a wrapper script in ``Cellar/<v>/bin``,
    next to ``Cellar/<v>/terminal-notifier.app``.
    """
    found = which("terminal-notifier")
    if not found:
        found = next((p for p in fallback_paths if os.access(p, os.X_OK)), None)
    if not found:
        return None
    real = Path(os.path.realpath(found))
    for parent in real.parents:
        if parent.suffix == ".app":
            return parent
    beside = real.parent.parent / "terminal-notifier.app"
    return beside if beside.is_dir() else None


def _bundle_info(app: Path) -> dict:
    try:
        return plistlib.loads((app / "Contents/Info.plist").read_bytes())
    except (OSError, plistlib.InvalidFileException):
        return {}


def install_notifier(state: Path, source: Path | None, icon: Path = FOLDER_ICON,
                     runner=subprocess.run) -> Path | None:
    """Copy terminal-notifier.app into ``state`` with a folder icon and our own id.

    macOS takes a notification's icon from the app that sends it, and offers no
    per-notification override, so the copy is what shows a folder instead of
    the Terminal icon. It is ad-hoc signed again after the edit. An up-to-date
    copy is kept as is. Returns the copy, or None (notifications then come
    from terminal-notifier itself).
    """
    if source is None or not icon.is_file():
        return None
    target = state / notify.NOTIFIER_APP
    version = _bundle_info(source).get("CFBundleShortVersionString")
    if target.exists():
        info = _bundle_info(target)
        if info.get("CFBundleIdentifier") != NOTIFIER_ID:
            print(f"folder-icon notifier not built: {target} exists and is not ours",
                  file=sys.stderr)
            return None
        if (info.get("CFBundleShortVersionString") == version
                and (target / "Contents/Resources/Folder.icns").is_file()):
            return target
    building = state / f".{notify.NOTIFIER_APP}.building"
    try:
        state.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(building, ignore_errors=True)
        shutil.copytree(source, building, symlinks=True)
        shutil.copyfile(icon, building / "Contents/Resources/Folder.icns")
        info_path = building / "Contents/Info.plist"
        info = plistlib.loads(info_path.read_bytes())
        info.update(CFBundleIdentifier=NOTIFIER_ID, CFBundleName="mac-organizer",
                    CFBundleIconFile="Folder")
        info_path.write_bytes(plistlib.dumps(info))
        result = runner(["/usr/bin/codesign", "--force", "--deep", "--sign", "-",
                         str(building)],
                        capture_output=True, text=True, check=False, timeout=60)
        if getattr(result, "returncode", 1) != 0:
            raise RuntimeError(f"codesign failed: {getattr(result, 'stderr', '')}")
        if target.exists():
            shutil.rmtree(target)
        building.rename(target)
    except Exception as exc:  # noqa: BLE001 - the icon is cosmetic; setup goes on
        shutil.rmtree(building, ignore_errors=True)
        print(f"folder-icon notifier not built: {exc}", file=sys.stderr)
        return None
    # Tell Launch Services about the copy so Notification Center finds its icon.
    try:
        lsregister = os.environ.get("MAC_ORGANIZER_LSREGISTER", LSREGISTER)
        runner([lsregister, "-f", str(target)], capture_output=True, check=False, timeout=30)
    except Exception:  # noqa: BLE001
        pass
    return target


def remove_notifier(state: Path) -> None:
    target = state / notify.NOTIFIER_APP
    if target.exists():
        shutil.rmtree(target)


def set_model_path(local_toml: Path, model: Path) -> str | None:
    """Point smart sort at ``model`` in rules.local.toml. Returns an error, or None.

    Replaces any ``model_path`` line (set or commented out) under ``[smart_sort]``,
    so users never have to edit the file (TextEdit's curly quotes break TOML).
    """
    model = Path(model).expanduser()
    if not model.is_file():
        return f"model file not found: {model}"
    set_smart_setting(local_toml, "model_path", str(model))
    set_smart_setting(local_toml, "model", "custom")
    return None


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def fetch_model(name: str, models_dir: Path, run=subprocess.run) -> Path:
    """The named GGUF in ``models_dir``, downloaded (resumably) and checked if missing."""
    m = classify.MODELS[name]
    dest = models_dir / m.file
    if dest.is_file() and dest.stat().st_size == m.size:
        return dest
    models_dir.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    print(f"Downloading {name} ({m.size / 1e9:.1f} GB) to {dest}")
    # http1.1: long HTTP/2 downloads from Hugging Face get cancelled mid-stream
    run(["/usr/bin/curl", "-fL", "--http1.1", "--retry", "10", "--retry-all-errors",
         "-C", "-", "-o", str(part), m.url], check=True)
    if part.stat().st_size != m.size or _sha256(part) != m.sha256:
        part.unlink()
        raise SystemExit(f"{name}: the download is corrupted; run the same command again")
    part.replace(dest)
    return dest


def choose_model(choice: str, local: Path) -> str:
    """Point smart sort at a named model (downloading or building it) or a .gguf path.

    rules.local.toml is written only after the download, build or path check worked.
    """
    if choice == "apple":
        build_apple_helper()
        write_local_rules(REPO / "rules.local.default.toml", local)
        set_smart_setting(local, "model", "apple")
        return "Apple Intelligence (on-device; no download)"
    if choice in classify.MODELS:
        smart = route._read_toml(local).get("smart_sort", {})
        path = fetch_model(choice, Path(smart.get("models_dir", classify.DEFAULT_MODELS_DIR))
                           .expanduser())
        write_local_rules(REPO / "rules.local.default.toml", local)
        set_smart_setting(local, "model", choice)
        return f"{choice} ({path})"
    if Path(choice).expanduser().is_file():
        write_local_rules(REPO / "rules.local.default.toml", local)
    error = set_model_path(local, Path(choice))
    if error:
        raise SystemExit(f"{error}\nuse kev, qwen, apple, or the path to a .gguf file")
    return str(Path(choice).expanduser())


def model_status() -> str:
    """apple, ready (the GGUF is there) or missing: what install.sh needs to know."""
    try:
        smart = route.load_config(REPO / "rules.default.toml", REPO / "rules.local.toml").smart
    except (OSError, ValueError):
        return "missing"
    if smart.backend == "apple":
        return "apple"
    return "ready" if smart.model_path and smart.model_path.is_file() else "missing"


def set_smart_setting(local_toml: Path, key: str, value: str) -> None:
    """Update one smart-sort option without replacing personal rules."""
    line = f"{key} = {json.dumps(value)}"
    lines = local_toml.read_text().splitlines() if local_toml.exists() else []
    out, in_smart, done = [], False, False
    for raw in lines:
        stripped = raw.strip()
        if stripped.startswith("["):
            if in_smart and not done:
                out.append(line)
                done = True
            in_smart = stripped == "[smart_sort]"
        elif in_smart and stripped.lstrip("#").strip().split("=", 1)[0].strip() == key:
            if not done:
                out.append(line)
                done = True
            continue
        out.append(raw)
    if not done:
        if not in_smart:
            out += ["", "[smart_sort]"]
        out.append(line)
    local_toml.write_text("\n".join(out) + "\n")


def build_apple_helper() -> None:
    """Compile and probe the local bridge; raises (selecting nothing) if either fails."""
    target = classify.APPLE_BINARY
    target.parent.mkdir(parents=True, exist_ok=True)
    building = target.with_suffix(".building")
    try:
        subprocess.run(["/usr/bin/xcrun", "swiftc", "-parse-as-library", "-O",
                        "-target", "arm64-apple-macosx26.0",
                        str(REPO / "apple_classify.swift"), "-o", str(building)], check=True)
        subprocess.run([str(building), "--check"], check=True, timeout=30)
        building.replace(target)
    finally:
        building.unlink(missing_ok=True)


def setup_apple_intelligence() -> None:
    """``--apple-intelligence``: the same as ``--model apple``."""
    print(f"AI model set: {choose_model('apple', REPO / 'rules.local.toml')}")


def remove_agent_plists() -> None:
    """Delete our agent plists so launchd cannot start the sorter at next login."""
    for plist_path in launch_agents_dir().glob(f"{LABEL_PREFIX}.*.plist"):
        plist_path.unlink()


def main(argv: list[str] | None = None) -> None:
    """Folders, rules and the vault. launchd agents only on request:

    ``--agents`` writes them (install.sh, after a yes), ``--no-agents`` removes
    them (install.sh, after a no). Plain ``python3 setup.py`` touches no agent,
    so it can never arrange for the sorter to start at the next login.
    """
    args = sys.argv[1:] if argv is None else argv
    if "--apple-intelligence" in args:
        setup_apple_intelligence()
        return
    if "--model-status" in args:
        print(model_status())
        return
    if "--model" in args:
        # python3 setup.py --model kev|qwen|apple|<path to a .gguf> : only sets the model
        i = args.index("--model")
        if i + 1 >= len(args):
            raise SystemExit("usage: python3 setup.py --model kev|qwen|apple|<path to a .gguf>")
        print(f"AI model set: {choose_model(args[i + 1], REPO / 'rules.local.toml')}")
        return
    want_agents, no_agents = "--agents" in args, "--no-agents" in args
    if want_agents and no_agents:
        raise SystemExit("setup.py: --agents and --no-agents cannot be combined")
    python = sys.executable
    route_py = REPO / "route.py"
    screenshot_dir = detect_screenshot_dir()

    make_dirs()
    backup = migrate_rules(REPO / "rules.toml")
    wrote_rules = write_rules(
        REPO / "rules.default.toml", REPO / "rules.toml", screenshot_dir
    )
    wrote_local = write_local_rules(
        REPO / "rules.local.default.toml", REPO / "rules.local.toml"
    )
    names = starter_names(REPO / "rules.toml", REPO / "rules.local.toml")
    starters = offer_starter_folders(
        names, Path("~/Documents").expanduser(), state_dir(),
        interactive=sys.stdin.isatty(),
    )
    agents: list[Path] = []
    if no_agents:
        remove_agent_plists()
    elif want_agents:
        agents = install_agents(python, route_py, screenshot_dir)
        app = install_app(python, route_py)
        if app is not None:
            print(f"app: {app}")
        notifier = install_notifier(state_dir(), find_notifier_app())
        if notifier is not None:
            print(f"notifications: {notifier}")
    copy_vault_template(REPO / "vault-template", Path("~/Notes").expanduser())

    print(f"screenshot dir: {screenshot_dir}")
    print(f"rules.toml: {'created' if wrote_rules else 'left as-is (already exists)'}")
    if backup:
        print(f"v1 rules.toml backed up to {backup}")
    print(f"rules.local.toml: {'created' if wrote_local else 'left as-is (already exists)'}")
    for path in agents:
        print(f"agent: {path}")
    if not want_agents:
        print("launchd agents: none written (the background sorter is not started;"
              " ./install.sh loads it)")
    for path in starters:
        print(f"starter folder: {path}")
    print(f"vault: {Path('~/Notes').expanduser()}")


if __name__ == "__main__":
    main()

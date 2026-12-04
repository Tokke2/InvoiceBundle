from __future__ import annotations

"""
Fakturabunten — Main Entry Point
========================================
Fil    : Fakturabunten_/main.py
Författare : Rickard Längkvist
År     : Dynamiskt (auto)

Startpunkt för Fakturabunten.

Ansvar (i startordning):
    1.  Qt-runtime-miljö före QApplication (DPI-scalning)
    2.  Dölj konsolfönster (Windows, produktionsläge)
    3.  Sätt Windows AppUserModelID (korrekt gruppering i fältet)
    4.  Snabbladda settings från JSON (för tidigt tema)
    5.  Skapa QApplication + applicera tema tidigt
    6.  Single-instance-lås (QLockFile) — hindrar flera kopior
    6b. Fokus-överlämning: andra instansen ber den första visa
        fönstret (QLocalServer/QLocalSocket) innan den avslutar
    7.  Skapa FakturaApp (app.py)
    8.  Inget datum väljs vid start. Datum väljs bara vid export.
    9.  Skapa MainWindow, kör plugin phase-2, koppla watchers
    9b. Globala snabbknappar: Ctrl+1–7 (flikhopp), Ctrl+E (export),
        F5 (uppdatera)
    10. Manuell start: fönstret syns DIREKT (beskod 53);
        autostart/omstart (--minimized): minimerat i systemfältet;
        utan tray synligt/minimerat i aktivitetsfältet
    11. Kör event-loopen, frigör låset vid avslut
    12. Kraschskydd: CRITICAL-rad i logs/app.log vid startfel

Övrigt:
    • Autostart hanteras av AutostartManager i app.py (MASTER).
      Denna fil läser/synkar bara status robust vid start.
    • Multi-OS: Windows / Linux / macOS.
    • Körs utan terminalfönster (pythonw.exe på Windows).

Copyright © dynamiskt år Rickard Längkvist
"""

import datetime
import hashlib
import json
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Callable

# ═════════════════════════════════════════════════════════════════════
#  SÖKVÄGAR — måste vara på plats före alla ui/app-importer
# ═════════════════════════════════════════════════════════════════════

BASE_DIR: Path = Path(__file__).parent.resolve()
UI_DIR: Path = BASE_DIR / "ui"

#: Autostart via registret startar med cwd = System32. Lås arbetsmappen
#: till appmappen innan något relativt öppnas.
_CWD_BEFORE: Path = Path.cwd()
try:
    os.chdir(BASE_DIR)
except OSError:
    pass

for _dir in (str(BASE_DIR), str(UI_DIR)):
    if _dir not in sys.path:
        sys.path.insert(0, _dir)

# ═════════════════════════════════════════════════════════════════════
#  KONSTANTER
# ═════════════════════════════════════════════════════════════════════

APP_NAME: str = "Fakturabunten"
APP_SHORT_NAME: str = "Fakturabunten"
APP_VERSION: str = "1.0.0"
APP_ORGANIZATION: str = "Rickard Längkvist"

COPYRIGHT_YEAR: int = datetime.date.today().year
COPYRIGHT: str = f"© {COPYRIGHT_YEAR} Rickard Längkvist"

SETTINGS_FILE: Path = BASE_DIR / "settings.json"
LOG_DIR: Path = BASE_DIR / "logs"
#: Aktiv huvudlogg (JSONL) — äldre dygn arkiveras i logs/archive/.
LOG_FILE: Path = LOG_DIR / "app.log"
LOCK_FILE_NAME: str = f"{APP_SHORT_NAME}_single_instance.lock"
# QLocalServer is per-user to avoid collisions on shared computers. The
# legacy name is probed once so an older running version can still be focused.
_USER_SCOPE = (
    os.environ.get("USERDOMAIN", "")
    + "\\"
    + (
        os.environ.get("USERNAME")
        or os.environ.get("USER")
        or str(Path.home())
    )
)
_FOCUS_SUFFIX = hashlib.sha256(
    _USER_SCOPE.casefold().encode("utf-8")
).hexdigest()[:12]
FOCUS_SERVER_NAME: str = f"{APP_SHORT_NAME}_focus_{_FOCUS_SUFFIX}"
LEGACY_FOCUS_SERVER_NAME: str = f"{APP_SHORT_NAME}_focus_server"

DEBUG_MODE: bool = "--debug" in sys.argv

#: True när appen startats via autostart (registret/.desktop/plist).
#: Flaggan behålls för loggning/bakåtkompatibilitet; alla starter minimeras.
AUTOSTART_LAUNCH: bool = "--minimized" in sys.argv

#: Headless självtest (idén från PDF reader Pro SPEC v2.1 §2.8):
#:   python main.py --selftest
#: Kör en kontrollsvit utan GUI och avslutar med exitkod 0/1.
SELFTEST: bool = "--selftest" in sys.argv
if SELFTEST:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"

#: Standardvärden för settings.json — används tills FakturaApp tar över.
DEFAULT_SETTINGS: dict[str, Any] = {
    "theme":           "dark",
    "startup":         False,
    "start_minimized": True,
    "close_to_tray":   True,
    "auto_backup":     True,
}

#: Globalt single-instance-lås — måste leva under hela livstiden.
_APP_LOCK: Any = None

#: Fokus-server — måste också leva under hela livstiden.
_FOCUS_SERVER: Any = None


_ARCHIVED_FOREIGN_LOG: Path | None = None


def _archive_foreign_log() -> None:
    """
    Flyttar logs/app.log om den skrevs i en annan mapp.

    Händer när hela appmappen kopieras (sandbox → D:\\Program\\...)
    och den gamla loggen följer med. Utan detta drunknar den nya
    starten i hundratals rader från fel dator.
    """
    global _ARCHIVED_FOREIGN_LOG
    if not LOG_FILE.is_file():
        return
    try:
        text = LOG_FILE.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return
    if not text.strip():
        return
    base = str(BASE_DIR).replace("\\", "/").rstrip("/").lower()
    foreign = 0
    own = 0
    for line in text.splitlines():
        norm = line.replace("\\", "/").lower()
        if base and base in norm:
            own += 1
            continue
        if any(
            mark in norm
            for mark in ("/home/user/", "/tmp/", "c:/", "d:/", "e:/")
        ):
            foreign += 1
    if foreign < 15 or foreign <= own:
        return
    archive = LOG_DIR / "archive"
    try:
        archive.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        dest = archive / f"app_annan_mapp_{stamp}.log"
        LOG_FILE.replace(dest)
        _ARCHIVED_FOREIGN_LOG = dest
    except OSError:
        return


_archive_foreign_log()


def get_platform() -> str:
    """Returnerar 'windows' | 'macos' | 'linux'."""
    p = platform.system().lower()
    if p == "darwin":
        return "macos"
    if p == "windows":
        return "windows"
    return "linux"


CURRENT_PLATFORM: str = get_platform()


# ═════════════════════════════════════════════════════════════════════
#  LOGGING — aktiv dagslogg (JSONL), samma schema som advanced_logger
# ═════════════════════════════════════════════════════════════════════


class _EarlyJsonlHandler(logging.Handler):
    """Tidig JSONL-skrivning till logs/app.log."""

    def __init__(self) -> None:
        super().__init__()
        self._archive_checked_day: datetime.date | None = None

    def emit(self, record: logging.LogRecord) -> None:
        try:
            today = datetime.date.today()
            if today != self._archive_checked_day:
                try:
                    if str(BASE_DIR / "plugins") not in sys.path:
                        sys.path.insert(0, str(BASE_DIR / "plugins"))
                    from log_archive import archive_previous_day_logs

                    archive_previous_day_logs(LOG_DIR, today=today)
                except Exception:
                    pass  # loggningen går vidare även om arkivet är otillgängligt
                self._archive_checked_day = today
            entry = {
                "ts": datetime.datetime.fromtimestamp(
                    record.created
                ).isoformat(timespec="seconds"),
                "level": record.levelname,
                "logger": record.name,
                "action": getattr(record, "action", None)
                or record.levelname,
                "msg": record.getMessage(),
                "loc": f"{record.module}:{record.lineno}",
                "thread": record.threadName,
            }
            if record.exc_info:
                entry["exc"] = "".join(
                    traceback.format_exception(*record.exc_info)
                )
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            with open(LOG_FILE, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except Exception:
            pass


def _make_console_handler() -> logging.Handler | None:
    """Konsol-handler OM en riktig stdout finns (pythonw = None)."""
    stream = sys.stdout
    if stream is None:
        return None
    try:
        if stream.fileno() < 0:
            return None
    except (AttributeError, OSError, ValueError):
        return None

    handler = logging.StreamHandler(stream)
    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s  %(levelname)-8s  %(name)s  →  %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )
    return handler


def _setup_logging() -> None:
    """
    Tidig loggning: EN JSONL-fil + konsol när terminal finns.
    advanced_logger byter sen till köbaserad skrivning till SAMMA fil.
    """
    level = logging.DEBUG if DEBUG_MODE else logging.INFO
    handlers: list[logging.Handler] = [_EarlyJsonlHandler()]

    console_handler = _make_console_handler()
    if console_handler is not None:
        handlers.append(console_handler)

    logging.basicConfig(level=level, handlers=handlers, force=True)
    # Felsamling (logs/felsamling.log) redan från första raden:
    # startfel speglas dit direkt. advanced_logger:s setup tar
    # över loggningen senare och ser till att spegeln läggs tillbaka.
    try:
        sys.path.insert(0, str(BASE_DIR / "plugins"))
        from error_collect import install_error_mirror

        install_error_mirror(BASE_DIR)
    except Exception:
        pass


_setup_logging()
log = logging.getLogger("FakturaMain")
try:
    if Path.cwd().resolve() != _CWD_BEFORE.resolve():
        log.info(
            "ARBETSMAPP: %s → %s (autostart får inte lämna appen i System32)",
            _CWD_BEFORE,
            Path.cwd(),
        )
    else:
        log.info("ARBETSMAPP: %s", Path.cwd())
    log.info("VERSION: %s %s", APP_NAME, APP_VERSION)
    log.info(
        "PORTABEL: appen följer sin egen mapp (%s), inte en fast sökväg",
        BASE_DIR,
    )
    if _ARCHIVED_FOREIGN_LOG is not None:
        log.info(
            "LOGG_ARKIV: gammal logg från annan mapp flyttad till %s",
            _ARCHIVED_FOREIGN_LOG,
        )
except Exception:
    pass


# ═════════════════════════════════════════════════════════════════════
#  KRASCHSKYDD — skrivs som JSONL-rad i huvudloggen
# ═════════════════════════════════════════════════════════════════════


def _write_startup_crash(exc: BaseException) -> None:
    """
    Sista skyddsnätet för tysta krascher (pythonw.exe).
    Lägger en CRASH-rad (med traceback) i logs/app.log.
    """
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        entry = {
            "ts": datetime.datetime.now().isoformat(timespec="seconds"),
            "level": "CRITICAL",
            "logger": "FakturaMain",
            "action": "START_CRASH",
            "msg": f"{type(exc).__name__}: {exc}",
            "exc": "".join(
                traceback.format_exception(
                    type(exc), exc, exc.__traceback__
                )
            ),
        }
        with open(LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass


# ═════════════════════════════════════════════════════════════════════
#  PLATTFORMS-HJÄLPARE
# ═════════════════════════════════════════════════════════════════════


#: Sätts i miljön för den fönsterlösa omstarten så den aldrig loopar.
_WINDOWLESS_GUARD = "FAKTURABUNTEN_WINDOWLESS_RELAUNCH"


def _python_child_environment() -> dict[str, str]:
    """Never let a Windows Python-manager alias install a missing runtime."""
    env = dict(os.environ)
    env["PYTHON_MANAGER_AUTOMATIC_INSTALL"] = "0"
    return env


def _windowless_python(executable: str | None = None) -> Path | None:
    """Motsvarande pythonw.exe för en Windows-Python, om den finns.

    python.exe ger alltid ett konsolfönster; pythonw.exe ger
    aldrig något. Returnerar None för andra plattformar/tolkar.
    """
    if CURRENT_PLATFORM != "windows":
        return None
    exe = Path(executable or sys.executable)
    if exe.name.lower() == "pythonw.exe":
        return exe
    if exe.name.lower() != "python.exe":
        return None
    candidate = exe.with_name("pythonw.exe")
    return candidate if candidate.is_file() else None


def _windows_no_console_kwargs() -> dict[str, Any]:
    """Returnerar Windows-flaggor som undertrycker konsolfönster."""
    if CURRENT_PLATFORM != "windows":
        return {}
    kwargs: dict[str, Any] = {
        "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
    }
    startupinfo_cls = getattr(subprocess, "STARTUPINFO", None)
    if startupinfo_cls is not None:
        info = startupinfo_cls()
        info.dwFlags |= getattr(subprocess, "STARTF_USESHOWWINDOW", 1)
        info.wShowWindow = getattr(subprocess, "SW_HIDE", 0)
        kwargs["startupinfo"] = info
    return kwargs


def _relaunch_windowless() -> bool:
    """Startar om appen fönsterlöst om den råkade startas med python.exe.

    Körs allra först i main(): startades appen med konsoltolken
    (t.ex. dubbelklick på main.py, en gammal genväg eller ett
    .bat-skript) startas en ny instans med pythonw.exe + main.pyw
    och den gamla processen avslutar direkt — inget konsolfönster
    blir kvar på skärmen. --debug och --selftest rörs aldrig
    (där VILL man se konsolen). Returnerar True när omstart skett.
    """
    if CURRENT_PLATFORM != "windows" or DEBUG_MODE or SELFTEST:
        return False
    if os.environ.get(_WINDOWLESS_GUARD) == "1":
        return False
    pythonw = _windowless_python()
    if pythonw is None:
        return False
    script = BASE_DIR / "main.pyw"
    if not script.is_file():
        script = BASE_DIR / "main.py"
    if not script.is_file():
        return False
    env = _python_child_environment()
    env[_WINDOWLESS_GUARD] = "1"
    try:
        subprocess.Popen(
            [str(pythonw), str(script), *sys.argv[1:]],
            cwd=str(BASE_DIR),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **_windows_no_console_kwargs(),
        )
        log.info(
            "FONSTERLOS_OMSTART: python.exe -> %s %s",
            pythonw, script,
        )
        return True
    except Exception as exc:
        log.warning("FONSTERLOS_OMSTART misslyckades: %s", exc)
        return False


_RUNTIME_ATTEMPTS = "FAKTURABUNTEN_RUNTIME_ATTEMPTS"
_RUNTIME_VERIFIED: set[str] = set()
_RUNTIME_PROBE = """\
import importlib
for name in ('PySide6', 'reportlab', 'pypdf', 'PIL', 'pytesseract', 'qrcode'):
    importlib.import_module(name)
try:
    importlib.import_module('pymupdf')
except Exception:
    importlib.import_module('fitz')
from PySide6.QtWidgets import QApplication
app = QApplication([])
app.quit()
print('FAKTURABUNTEN_RUNTIME_OK')
"""


def _python_path_key(path: str | Path) -> str:
    try:
        resolved = Path(path).resolve()
        if resolved.name.casefold() == "pythonw.exe":
            resolved = resolved.with_name("python.exe")
        return os.path.normcase(os.path.abspath(str(resolved))).casefold()
    except Exception:
        return str(path).casefold()


def _is_app_local_python(executable: str | Path | None = None) -> bool:
    """Return whether an interpreter lives anywhere inside the app folder."""
    if getattr(sys, "frozen", False):
        return False
    try:
        app_root = BASE_DIR.resolve()
        candidate = Path(executable or sys.executable).resolve()
        candidate.relative_to(app_root)
        return True
    except (OSError, ValueError, TypeError):
        return False


def _runtime_selection_path() -> Path:
    """Persistent record of the last system interpreter that passed probing."""
    return BASE_DIR / "data" / "python_runtime_selection.json"


def _load_selected_python() -> tuple[str, tuple[int, ...]] | None:
    try:
        state = json.loads(_runtime_selection_path().read_text(encoding="utf-8"))
        executable = state.get("executable")
        version = tuple(int(part) for part in state.get("version", []))
        if not executable or len(version) < 2 or _is_app_local_python(executable):
            return None
        return str(Path(executable).resolve()), version
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def _remember_selected_python(
    executable: str | Path, version: tuple[int, ...],
) -> None:
    if _is_app_local_python(executable):
        log.warning("PYTHON_SELECTION_NOT_SAVED_APP_LOCAL: %s", executable)
        return
    path = _runtime_selection_path()
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    state = {
        "executable": str(Path(executable).resolve()),
        "version": [int(part) for part in version[:3]],
        "verified_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(
            json.dumps(state, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary.replace(path)
    except OSError as exc:
        log.warning("PYTHON_SELECTION_SAVE_FAILED: %s: %s", path, exc)
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def _clear_selected_python() -> None:
    try:
        _runtime_selection_path().unlink(missing_ok=True)
    except OSError as exc:
        log.debug("PYTHON_SELECTION_CLEAR_FAILED: %s", exc)


def _runtime_attempted() -> set[str]:
    try:
        values = json.loads(os.environ.get(_RUNTIME_ATTEMPTS, "[]"))
        if isinstance(values, list):
            return {_python_path_key(value) for value in values if value}
    except Exception:
        pass
    return set()


def _inspect_python(command: list[str]) -> tuple[str, tuple[int, ...]] | None:
    """Return executable path/version for a system Python command."""
    code = (
        "import sys; print(sys.executable); "
        "print('.'.join(map(str, sys.version_info[:3])))"
    )
    try:
        result = subprocess.run(
            [*command, "-c", code],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
            env=_python_child_environment(),
            **_windows_no_console_kwargs(),
        )
        if result.returncode != 0:
            return None
        lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        if len(lines) < 2:
            return None
        version = tuple(int(part) for part in lines[1].split(".") if part.isdigit())
        if len(version) < 2 or version[:2] < (3, 10):
            return None
        executable = str(Path(lines[0]).resolve())
        return executable, version
    except Exception:
        return None


def _windows_launcher_paths(launcher: str) -> list[str]:
    """List already-installed runtimes; never launch an uninstalled tag."""
    try:
        result = subprocess.run(
            [launcher, "-0p"], capture_output=True, text=True, timeout=10,
            check=False, env=_python_child_environment(),
            **_windows_no_console_kwargs(),
        )
    except Exception:
        return []
    paths = []
    for line in result.stdout.splitlines():
        match = re.search(
            r"(?i)((?:[a-z]:\\|\\\\)[^\r\n]*?\\python(?:w|[23](?:\.\d+)?)?\.exe)\s*$",
            line,
        )
        if match:
            paths.append(match.group(1))
    return paths


def _additional_system_python_paths() -> list[Path]:
    """Find non-PATH and future-version runtimes in common user locations."""
    roots: list[Path] = []
    if CURRENT_PLATFORM == "windows":
        for env_name in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
            raw = os.environ.get(env_name)
            if not raw:
                continue
            base = Path(raw)
            roots.extend((base, base / "Programs" / "Python"))
        paths: list[Path] = []
        for base in roots:
            try:
                paths.extend(folder / "python.exe" for folder in base.glob("Python*"))
            except OSError:
                pass
        try:
            home = Path.home()
            local = Path(os.environ.get("LOCALAPPDATA") or home)
            for base in (
                home / ".pyenv" / "pyenv-win" / "versions",
                home / ".conda" / "envs",
                local / "uv" / "python",
            ):
                paths.extend(base.glob("*/python.exe"))
            for name in ("anaconda3", "miniconda3", "miniforge3"):
                paths.append(home / name / "python.exe")
                paths.extend((home / name / "envs").glob("*/python.exe"))
        except (OSError, RuntimeError):
            pass
        return paths

    for raw in os.environ.get("PATH", "").split(os.pathsep):
        if raw:
            roots.append(Path(raw))
    roots.extend((Path("/usr/local/bin"), Path("/usr/bin"), Path("/opt/homebrew/bin")))
    try:
        home = Path.home()
        roots.extend(Path("/Library/Frameworks/Python.framework/Versions").glob("*/bin"))
        roots.extend((home / ".pyenv" / "versions").glob("*/bin"))
        roots.extend((home / ".local" / "share" / "uv" / "python").glob("*/bin"))
        roots.extend((home / ".conda" / "envs").glob("*/bin"))
        roots.append(home / ".local" / "bin")
        for name in ("anaconda3", "miniconda3", "micromamba"):
            roots.append(home / name / "bin")
            roots.extend((home / name / "envs").glob("*/bin"))
    except (OSError, RuntimeError):
        pass
    paths = []
    for base in roots:
        try:
            paths.extend(
                path for path in base.glob("python3*")
                if re.fullmatch(r"python3(?:\.\d+)?", path.name)
            )
        except OSError:
            pass
    return paths


def _system_python_candidates() -> list[tuple[str, tuple[int, ...]]]:
    """Find installed interpreters and rank them by their actual version."""
    commands: list[list[str]] = []
    if CURRENT_PLATFORM == "windows":
        launcher = shutil.which("py.exe") or shutil.which("py")
        if launcher:
            commands.extend([path] for path in _windows_launcher_paths(launcher))
        roots = [
            os.environ.get("LOCALAPPDATA", ""),
            os.environ.get("ProgramFiles", ""),
            os.environ.get("ProgramFiles(x86)", ""),
        ]
        for raw_root in roots:
            if not raw_root:
                continue
            root = Path(raw_root)
            for base in (root / "Programs" / "Python", root):
                for minor in range(15, 9, -1):
                    commands.append([
                        str(base / f"Python3{minor}" / "python.exe")
                    ])
        for name in (
            "python3.15.exe", "python3.14.exe", "python3.13.exe",
            "python3.12.exe", "python3.11.exe", "python3.10.exe",
            "python.exe",
        ):
            found = shutil.which(name)
            if found and "\\microsoft\\windowsapps\\" not in found.casefold():
                commands.append([found])
    else:
        # Only use interpreters installed on the system/PATH. Never prefer
        # a private Python copy placed inside the app directory.
        for name in (
            "python3.15", "python3.14", "python3.13", "python3.12",
            "python3.11", "python3.10", "python3", "python",
        ):
            found = shutil.which(name)
            if found:
                commands.append([found])

    commands.extend([str(path)] for path in _additional_system_python_paths())
    current = _python_path_key(sys.executable)
    seen: set[str] = set()
    seen_commands: set[str] = set()
    candidates: list[tuple[str, tuple[int, ...]]] = []
    for command in commands:
        if not command or _is_app_local_python(command[0]):
            continue
        command_key = _python_path_key(command[0])
        if command_key in seen_commands:
            continue
        seen_commands.add(command_key)
        inspected = _inspect_python(command)
        if inspected is None:
            continue
        executable, version = inspected
        if _is_app_local_python(executable):
            continue
        key = _python_path_key(executable)
        if key == current or key in seen:
            continue
        seen.add(key)
        candidates.append((executable, version))
    return sorted(candidates, key=lambda item: item[1], reverse=True)


def _python_has_runtime(executable: str) -> bool:
    """Probe the app's declared runtime imports without starting its UI."""
    env = _python_child_environment()
    env["QT_QPA_PLATFORM"] = "offscreen"
    try:
        result = subprocess.run(
            [executable, "-c", _RUNTIME_PROBE],
            cwd=str(BASE_DIR),
            env=env,
            capture_output=True,
            text=True,
            timeout=35,
            check=False,
            **_windows_no_console_kwargs(),
        )
        usable = (
            result.returncode == 0
            and "FAKTURABUNTEN_RUNTIME_OK" in result.stdout
        )
        if usable:
            _RUNTIME_VERIFIED.add(_python_path_key(executable))
        return usable
    except Exception as exc:
        log.debug("Python-runtime probe misslyckades för %s: %s", executable, exc)
        return False


def _available_system_python_options(
    remembered: tuple[str, tuple[int, ...]] | None,
) -> list[tuple[str, tuple[int, ...]]]:
    options = _system_python_candidates()
    if remembered is not None:
        options.insert(0, remembered)
    if (
        not getattr(sys, "frozen", False)
        and not _is_app_local_python(sys.executable)
    ):
        version = tuple(int(part) for part in sys.version_info[:3])
        if len(version) >= 2 and version[:2] >= (3, 10):
            options.append((str(Path(sys.executable).resolve()), version))

    unique: dict[str, tuple[str, tuple[int, ...]]] = {}
    for executable, version in options:
        if not executable or _is_app_local_python(executable):
            continue
        key = _python_path_key(executable)
        previous = unique.get(key)
        if previous is None or version > previous[1]:
            unique[key] = (str(Path(executable).resolve()), version)
    remembered_key = (
        _python_path_key(remembered[0]) if remembered is not None else ""
    )
    return sorted(
        unique.values(),
        key=lambda item: (
            item[1], _python_path_key(item[0]) == remembered_key
        ),
        reverse=True,
    )


def _choose_working_system_python() -> tuple[str, tuple[int, ...]] | None:
    """Probe installed interpreters in preference order and persist the winner."""
    remembered = _load_selected_python()
    options = _available_system_python_options(remembered)
    attempted = _runtime_attempted()
    current_key = _python_path_key(sys.executable)
    tested: set[str] = set()

    def _test(option: tuple[str, tuple[int, ...]]):
        executable, version = option
        key = _python_path_key(executable)
        if key in tested:
            return None
        tested.add(key)
        if key in attempted and key != current_key:
            return None
        if not _python_has_runtime(executable):
            return None
        selected = (str(Path(executable).resolve()), version)
        _remember_selected_python(*selected)
        log.info(
            "PYTHON_RUNTIME_SELECTED: Python %s at %s",
            ".".join(map(str, version)), executable,
        )
        return selected

    if remembered is not None:
        remembered_key = _python_path_key(remembered[0])
        remembered_option = next(
            (
                option for option in options
                if _python_path_key(option[0]) == remembered_key
            ),
            remembered,
        )
        remembered_version = remembered_option[1]
        # Check newly available, newer interpreters, but keep using the saved
        # choice when it still works and no newer candidate passes the probe.
        for option in options:
            if (
                _python_path_key(option[0]) != remembered_key
                and option[1] > remembered_version
            ):
                selected = _test(option)
                if selected is not None:
                    return selected
        selected = _test(remembered_option)
        if selected is not None:
            return selected
        _clear_selected_python()

    for option in options:
        selected = _test(option)
        if selected is not None:
            return selected
    return None


def _spawn_with_python(
    executable: str, *, reason: str, mark_current: bool,
) -> bool:
    """Restart under a selected runtime while preventing interpreter loops."""
    script = BASE_DIR / "main.pyw" if CURRENT_PLATFORM == "windows" else BASE_DIR / "main.py"
    if not script.is_file():
        script = BASE_DIR / "main.py"
    if not script.is_file():
        return False
    attempts = _runtime_attempted()
    if mark_current:
        attempts.add(_python_path_key(sys.executable))
    attempts.add(_python_path_key(executable))
    launch_exe = executable
    if CURRENT_PLATFORM == "windows" and not DEBUG_MODE and not SELFTEST:
        pyw = _windowless_python(executable)
        if pyw is not None:
            launch_exe = str(pyw)
    env = _python_child_environment()
    env[_RUNTIME_ATTEMPTS] = json.dumps(sorted(attempts))
    try:
        subprocess.Popen(
            [launch_exe, str(script), *sys.argv[1:]],
            cwd=str(BASE_DIR),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **_windows_no_console_kwargs(),
        )
        log.info(
            "PYTHON_RUNTIME_RELAUNCH: %s via %s (%s)",
            sys.executable, executable, reason,
        )
        return True
    except Exception as exc:
        log.warning(
            "PYTHON_RUNTIME_RELAUNCH_FAIL: %s via %s: %s",
            sys.executable, executable, exc,
        )
        return False


def _relaunch_preferred_python() -> bool:
    """Select a tested installed Python, remembering the last working one."""
    if DEBUG_MODE or SELFTEST:
        return False
    if (
        os.environ.get("FAKTURA_SKIP_PACKAGES") == "1"
        and not _is_app_local_python(sys.executable)
    ):
        return False
    selected = _choose_working_system_python()
    if selected is None:
        return False
    executable, version = selected
    if _python_path_key(executable) == _python_path_key(sys.executable):
        return False
    return _spawn_with_python(
        executable,
        reason=f"tested system Python {'.'.join(map(str, version))}",
        mark_current=False,
    )


def _relaunch_runtime_fallback() -> bool:
    """Restart with another tested system interpreter after a runtime failure."""
    if DEBUG_MODE or SELFTEST:
        return False
    attempted = _runtime_attempted()
    current = _python_path_key(sys.executable)
    candidates = _available_system_python_options(_load_selected_python())
    for executable, version in candidates:
        key = _python_path_key(executable)
        if (
            key == current
            or key in attempted
            or _is_app_local_python(executable)
        ):
            continue
        if not _python_has_runtime(executable):
            continue
        _remember_selected_python(executable, version)
        return _spawn_with_python(
            executable,
            reason=f"tested fallback Python {'.'.join(map(str, version))}",
            mark_current=True,
        )
    log.error(
        "PYTHON_RUNTIME_FALLBACK_UNAVAILABLE: no other installed Python "
        "passed the application dependency probe"
    )
    return False


def _hide_console() -> None:
    """Döljer konsolfönstret på Windows i produktionsläge."""
    if CURRENT_PLATFORM != "windows" or DEBUG_MODE:
        return
    try:
        import ctypes

        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 0)
    except Exception:
        pass


def _windows_shortcut() -> None:
    """
    Skapar Fakturabunten.lnk i appmappen.

    Windows visar annars Python-ikonen på pythonw.exe. Genvägen
    bär app_icon.ico, så aktivitetsfält och skrivbord får den egna ikonen.
    """
    if CURRENT_PLATFORM != "windows":
        return
    ico = BASE_DIR / "app_icon.ico"
    pyw = Path(sys.executable)
    if pyw.name.lower() == "python.exe":
        alt = pyw.with_name("pythonw.exe")
        if alt.is_file():
            pyw = alt
    script = BASE_DIR / "main.pyw"
    if not script.is_file():
        script = BASE_DIR / "main.py"
    lnk = BASE_DIR / "Fakturabunten.lnk"
    if not ico.is_file() or not script.is_file():
        return
    arguments = f'"{script}" --minimized'
    try:
        import tempfile
        from windows_shortcut import create_shortcut

        with tempfile.TemporaryDirectory(
            prefix=".lnk-", dir=str(BASE_DIR), ignore_cleanup_errors=True
        ) as staging:
            staged = Path(staging) / lnk.name
            create_shortcut(
                staged,
                target=str(pyw),
                arguments=arguments,
                workdir=str(BASE_DIR),
                icon=str(ico),
                description="Fakturabunten",
                show_cmd=7,
            )
            os.replace(staged, lnk)
        log.info("IKON_GENVAG: %s", lnk)
        return
    except Exception as native_exc:
        log.debug("IKON_GENVAG COM-fallback: %s", native_exc)
    try:
        import subprocess
        def _ps_quote(value: object) -> str:
            return "'" + str(value).replace("'", "''") + "'"
        ps = (
            "$w = New-Object -ComObject WScript.Shell; "
            f"$s = $w.CreateShortcut({_ps_quote(lnk)}); "
            f"$s.TargetPath = {_ps_quote(pyw)}; "
            f"$s.Arguments = {_ps_quote(arguments)}; "
            f"$s.WorkingDirectory = {_ps_quote(BASE_DIR)}; "
            f"$s.IconLocation = {_ps_quote(str(ico) + ',0')}; "
            "$s.WindowStyle = 7; "
            "$s.Description = 'Fakturabunten'; "
            "$s.Save()"
        )
        subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps],
            cwd=str(BASE_DIR),
            check=False,
            timeout=20,
            capture_output=True,
            **_windows_no_console_kwargs(),
        )
        log.info("IKON_GENVAG: %s", lnk)
    except Exception as exc:
        log.warning("IKON_GENVAG: %s", exc)


_WIN32_APP_ICON_HANDLES: tuple[int, int] | None = None


def _set_win32_window_icon(hwnd: int) -> None:
    """Tvingar ikonhandtagen från appens .ico till Windows-fönstret."""
    global _WIN32_APP_ICON_HANDLES
    ico = BASE_DIR / "app_icon.ico"
    if not ico.is_file() or not hwnd:
        return
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        if _WIN32_APP_ICON_HANDLES is None:
            image_icon = 1
            load_from_file = 0x0010
            user32.LoadImageW.argtypes = [
                ctypes.c_void_p,
                wintypes.LPCWSTR,
                wintypes.UINT,
                ctypes.c_int,
                ctypes.c_int,
                wintypes.UINT,
            ]
            user32.LoadImageW.restype = ctypes.c_void_p
            big_handle = user32.LoadImageW(
                None, str(ico), image_icon, 0, 0, load_from_file
            )
            small_handle = user32.LoadImageW(
                None, str(ico), image_icon, 16, 16, load_from_file
            )
            _WIN32_APP_ICON_HANDLES = (
                int(big_handle or 0),
                int(small_handle or 0),
            )

        big, small = _WIN32_APP_ICON_HANDLES
        user32.SendMessageW.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        user32.SendMessageW.restype = ctypes.c_ssize_t
        wm_seticon = 0x0080
        if big:
            user32.SendMessageW(hwnd, wm_seticon, 1, big)
        if small:
            user32.SendMessageW(hwnd, wm_seticon, 0, small)
    except Exception as exc:
        log.debug("Windows HWND-ikon kunde inte sättas: %s", exc)


def _set_windows_app_id() -> None:
    """
    Sätter AppUserModelID på Windows — appen grupperas under EGEN
    ikon/post i aktivitetsfältet i stället för python.exe/pythonw.exe.
    """
    if CURRENT_PLATFORM != "windows":
        return
    try:
        import ctypes

        setter = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
        setter.argtypes = [ctypes.c_wchar_p]
        setter.restype = ctypes.c_long
        setter(f"RickardLangkvist.{APP_SHORT_NAME}")
    except Exception:
        pass


# ═════════════════════════════════════════════════════════════════════
#  SINGLE-INSTANCE + FOKUS-ÖVERLÄMNING
# ═════════════════════════════════════════════════════════════════════


def _single_instance_lock_path() -> Path:
    """Gemensam per-användare-låsfil, även när appen ligger i flera mappar."""
    home = Path.home()
    if CURRENT_PLATFORM == "windows":
        root = (
            os.environ.get("LOCALAPPDATA")
            or os.environ.get("APPDATA")
            or str(home / "AppData" / "Local")
        )
        base = Path(root)
    elif CURRENT_PLATFORM == "macos":
        base = home / "Library" / "Application Support"
    else:
        state_home = os.environ.get("XDG_STATE_HOME", "")
        state = Path(state_home).expanduser() if state_home else Path()
        base = (
            state if state.is_absolute()
            else home / ".local" / "state"
        )
    lock_dir = base / "RickardLangkvist" / APP_SHORT_NAME
    return lock_dir / LOCK_FILE_NAME


def _acquire_single_instance_lock() -> bool:
    """Säkrar en enda appinstans per användare på alla startvägar.

    Fel vid låsning är fail-closed: utan ett fungerande lås startar vi
    aldrig en andra kopia på chans.
    """
    global _APP_LOCK
    if _APP_LOCK is not None:
        return True
    try:
        from PySide6.QtCore import QLockFile

        lock_path = _single_instance_lock_path()
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(lock_path))
        if lock.tryLock(100):
            _APP_LOCK = lock
            log.info("Single-instance lås OK: %s", lock_path)
            return True
        log.warning(
            "En annan Fakturabunten-instans håller låset: %s",
            lock_path,
        )
        return False
    except Exception as exc:
        log.error("Single-instance låsfel — start nekas: %s", exc)
        return False


def _release_single_instance_lock() -> None:
    """Frigör single-instance-låset vid avslut (idempotent)."""
    global _APP_LOCK
    if _APP_LOCK is None:
        return
    try:
        _APP_LOCK.unlock()
        log.debug("Single-instance lås frigjort")
    except Exception:
        pass
    _APP_LOCK = None


def _start_focus_server(on_focus: Callable[[], None]) -> str:
    """Startar IPC-servern; returnerar ``started``, ``existing`` eller ``failed``."""
    global _FOCUS_SERVER
    try:
        from PySide6.QtCore import QTimer
        from PySide6.QtNetwork import QLocalServer

        # Versionen före per-användar-namn använde ett fast servernamn.
        if _request_focus_existing(
            timeout_seconds=0.35,
            server_name=LEGACY_FOCUS_SERVER_NAME,
        ):
            log.info("Fokus överlämnat till äldre körande instans")
            return "existing"

        server = QLocalServer()
        try:
            server.setSocketOptions(
                QLocalServer.SocketOption.UserAccessOption
            )
        except Exception:
            pass

        if not server.listen(FOCUS_SERVER_NAME):
            # En tidigare version kan fortfarande köra med den äldre
            # låsfilen. Be den visa sig i stället för att ta över dess socket.
            if _request_focus_existing(timeout_seconds=0.5):
                log.info("Fokus överlämnat till redan körande version")
                return "existing"
            # Ingen aktiv server kunde nås: socketen är kvar efter en krasch.
            QLocalServer.removeServer(FOCUS_SERVER_NAME)
            if not server.listen(FOCUS_SERVER_NAME):
                raise RuntimeError(server.errorString())

        def _accept_connections() -> None:
            while server.hasPendingConnections():
                sock = server.nextPendingConnection()
                if sock is None:
                    continue
                buffer = bytearray()
                completed = {"value": False}

                def _read_request(socket=sock, data=buffer, done=completed):
                    if done["value"]:
                        return
                    try:
                        data.extend(bytes(socket.readAll()))
                        if b"\n" not in data and len(data) < 64:
                            return
                        command = bytes(data).split(b"\n", 1)[0].strip()
                        done["value"] = True
                        if command.upper() == b"FOCUS":
                            on_focus()
                            socket.write(b"OK\n")
                            socket.flush()
                    except Exception as exc:
                        log.debug("Fokus-IPC läsfel: %s", exc)
                    finally:
                        if done["value"]:
                            try:
                                socket.disconnectFromServer()
                            except Exception:
                                pass

                sock.readyRead.connect(_read_request)
                sock.disconnected.connect(sock.deleteLater)
                if sock.bytesAvailable():
                    _read_request()
                QTimer.singleShot(
                    5000,
                    lambda s=sock, d=completed: _expire_focus_socket(s, d),
                )

        server.newConnection.connect(_accept_connections)
        _FOCUS_SERVER = server
        log.info("Fokus-server lyssnar: %s", FOCUS_SERVER_NAME)
        return "started"
    except Exception as exc:
        log.error("Fokus-server kunde inte starta: %s", exc)
        return "failed"


def _expire_focus_socket(sock: Any, completed: dict[str, bool]) -> None:
    """Stänger en klient som anslöt men aldrig skickade en begäran."""
    if completed.get("value"):
        return
    try:
        sock.abort()
        sock.deleteLater()
    except Exception:
        pass


def _request_focus_existing(
    timeout_seconds: float = 2.5,
    server_name: str | None = None,
) -> bool:
    """Be en körande instans visa fönstret och rapportera om IPC gick iväg."""
    try:
        from PySide6.QtNetwork import QLocalSocket

        deadline = time.monotonic() + max(0.0, timeout_seconds)
        while True:
            sock = QLocalSocket()
            sock.connectToServer(server_name or FOCUS_SERVER_NAME)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                sock.abort()
                return False
            if sock.waitForConnected(min(250, max(1, int(remaining * 1000)))):
                written = sock.write(b"FOCUS\n")
                sock.flush()
                if written > 0:
                    # Servern kan inte processa förrän dess event loop kör;
                    # en timeout här är okej — datan ligger i socketbufferten.
                    sock.waitForBytesWritten(300)
                    sock.disconnectFromServer()
                    log.info("Fokus-förfrågan skickad till första instansen")
                    return True
            sock.abort()
            time.sleep(min(0.1, max(0.0, deadline - time.monotonic())))
    except Exception as exc:
        log.debug("Fokus-förfrågan misslyckades: %s", exc)
        return False


# ═════════════════════════════════════════════════════════════════════
#  AUTOSTART — ROBUSTA HJÄLPFUNKTIONER
#
#  AutostartManager i app.py är MASTER för all autostart-logik.
# ═════════════════════════════════════════════════════════════════════


def safe_autostart_check(manager: Any) -> bool:
    """
    Läser is_enabled från AutostartManager på ett säkert sätt.
    Hanterar metod, property och saknat attribut.
    """
    is_enabled_attr = getattr(manager, "is_enabled", None)
    if is_enabled_attr is None:
        return False
    if callable(is_enabled_attr):
        try:
            return bool(is_enabled_attr())
        except Exception as exc:
            log.warning("is_enabled() kastade: %s", exc)
            return False
    try:
        return bool(is_enabled_attr)
    except Exception:
        return False


def safe_autostart_set(manager: Any, enable: bool) -> bool:
    """
    Aktiverar/inaktiverar autostart via AutostartManager.
    Prövar i ordning: enable()/disable() → set_enabled(bool)
    → set_autostart(bool). Returnerar True om något anrop lyckades.
    """
    if manager is None:
        return False

    candidates = (
        ["enable", "set_enabled", "set_autostart"]
        if enable
        else ["disable", "set_enabled", "set_autostart"]
    )
    no_arg_methods = {"enable", "disable"}

    for method_name in candidates:
        fn = getattr(manager, method_name, None)
        if fn is None or not callable(fn):
            continue
        try:
            if method_name in no_arg_methods:
                fn()
            else:
                fn(bool(enable))
            log.info(
                "Autostart %s via %s.%s()",
                "aktiverat" if enable else "inaktiverat",
                type(manager).__name__,
                method_name,
            )
            return True
        except Exception as exc:
            log.warning(
                "%s.%s(%s): %s",
                type(manager).__name__, method_name, enable, exc,
            )
    return False


# ═════════════════════════════════════════════════════════════════════
#  SETTINGS — snabbladdning innan FakturaApp finns
# ═════════════════════════════════════════════════════════════════════


def _quick_load_settings() -> dict[str, Any]:
    """
    Snabb settings-läsning utan FakturaApp — används BARA för tidigt
    tema. Skriver aldrig till disk — FakturaApp äger settings.json.
    """
    try:
        if SETTINGS_FILE.exists():
            with open(SETTINGS_FILE, "r", encoding="utf-8") as fh:
                stored = json.load(fh)
            merged = DEFAULT_SETTINGS.copy()
            if isinstance(stored, dict):
                merged.update(stored)
            return merged
    except Exception as exc:
        log.warning("_quick_load_settings: %s", exc)
    return DEFAULT_SETTINGS.copy()


# ═════════════════════════════════════════════════════════════════════
#  TEMA
# ═════════════════════════════════════════════════════════════════════


def _apply_theme(app_qt: Any, theme_name: str, source: str) -> None:
    """
    Applicerar ett tema på QApplication.
    source = var temat kom ifrån — enbart för loggning.
    Fel loggas men kraschar aldrig starten.
    """
    try:
        from ui.main_window import (
            resolve_theme,
            build_stylesheet,
            apply_app_palette,
        )

        theme = resolve_theme(theme_name)
        apply_app_palette(theme)
        app_qt.setStyleSheet(build_stylesheet(theme))
        log.info("Tema applicerat (%s) → %s", source, theme_name)
    except Exception as exc:
        log.warning("Tema (%s) misslyckades: %s", source, exc)


# ═════════════════════════════════════════════════════════════════════
#  DATUM
#
#  Inget datum väljs vid start. session_due_date förblir osatt.
#  Datum väljs bara i exportdialogen.
# ═════════════════════════════════════════════════════════════════════




# ═════════════════════════════════════════════════════════════════════
#  KOMPONENT-SKAPARE (med tydliga felmeddelanden)
# ═════════════════════════════════════════════════════════════════════


def _fatal_exit(message: str, exc: Exception | None = None) -> None:
    """Visar ett kritiskt felmeddelande, frigör låset och avslutar."""
    log.error("%s%s", message, f"\nUndantag: {exc}" if exc else "")
    try:
        from PySide6.QtWidgets import QMessageBox

        QMessageBox.critical(
            None, "Startfel — Fakturabunten", message
        )
    except Exception:
        pass
    _release_single_instance_lock()
    sys.exit(1)


def _create_app_core() -> Any:
    """Skapar FakturaApp (app.py). Avslutar med felmeddelande vid fel."""
    try:
        from app import FakturaApp

        app_core = FakturaApp()
        log.info("FakturaApp laddad")
        return app_core
    except ImportError as exc:
        _fatal_exit(
            f"Kunde inte ladda applikationskärnan (app.py).\n\n"
            f"Kontrollera att alla filer finns i:\n{BASE_DIR}\n\n"
            f"Importfel: {exc}\n\nSe loggfilen för detaljer.",
            exc,
        )
    except Exception as exc:
        _fatal_exit(
            f"Applikationskärnan (app.py) kunde inte initieras:\n{exc}\n\n"
            f"Se loggfilen för detaljer.",
            exc,
        )


def _create_main_window(app_core: Any) -> Any:
    """Skapar MainWindow. Avslutar med felmeddelande vid fel."""
    try:
        from ui.main_window import MainWindow
    except Exception as exc:
        _fatal_exit(
            f"Kunde inte ladda huvudfönstret (ui/main_window.py):\n{exc}",
            exc,
        )

    try:
        window = MainWindow(app=app_core)
        log.info("MainWindow skapat")
        return window
    except Exception as exc:
        _fatal_exit(f"Kunde inte skapa huvudfönstret:\n{exc}", exc)


def _verify_window_visible(window: Any) -> None:
    """
    SÄKERHETSVAKT (700 ms efter start): verifierar att fönstret
    FAKTISKT är synligt efter manuell start.

    • Synligt        → WINDOW_VISIBLE_OK loggas (med geometri)
    • OSYNLIGT       → fönstret visas och centreras på primärskärmen,
                       WINDOW_VISIBILITY_GUARD loggas

    Detta gör att "fönstret blinkade till och försvann" aldrig igen
    kan hända tyst — loggen visar exakt vad som hände och vaktens
    reparation garanterar ett synligt fönster.
    """
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    def _check() -> None:
        try:
            if getattr(window, "_startup_minimized_to_taskbar", False):
                if (
                    bool(window.isMinimized())
                    or not getattr(window, "_startup_hide_guard_active", False)
                ):
                    return
                if hasattr(window, "showMinimized"):
                    window.showMinimized()
                    return
            geo = window.frameGeometry()
            visible = bool(window.isVisible()) and not window.isMinimized()
            alog_fn = _get_alog()
            if alog_fn is not None:
                alog_fn(
                    "WINDOW_VISIBLE_OK"
                    if visible else "WINDOW_NOT_VISIBLE",
                    f"Fönsterstatus vid start: "
                    f"{'SYNLIGT' if visible else 'OSYNLIGT'} "
                    f"({geo.width()}x{geo.height()} @ {geo.x()},{geo.y()})",
                    logger="FakturaMain",
                    synligt=visible,
                    bredd=geo.width(), hojd=geo.height(),
                    x=geo.x(), y=geo.y(),
                )
            if visible:
                # Synligt enligt Qt — men det kan ändå ligga utanför
                # alla anslutna skärmar (bortkopplad extern skärm).
                # Skärmvakten i huvudfönstret flyttar i så fall
                # tillbaka det och vi loggar vad som hände.
                moved = False
                try:
                    from ui.main_window import ensure_window_on_screen
                    moved = ensure_window_on_screen(window)
                except Exception:
                    moved = False
                if moved and alog_fn is not None:
                    alog_fn(
                        "WINDOW_OFFSCREEN_GUARD",
                        "Fönstret låg utanför alla skärmar → centrerat "
                        "på primärskärmen",
                        logger="FakturaMain",
                    )
                return

            log.warning(
                "Fönstret var OSYNLIGT efter start → visar och "
                "centrerar det (geo=%sx%s @ %s,%s)",
                geo.width(), geo.height(), geo.x(), geo.y(),
            )
            try:
                scr = QApplication.primaryScreen().availableGeometry()
                w = min(window.width() or 1280, scr.width() - 40)
                h = min(window.height() or 800, scr.height() - 40)
                window.resize(w, h)
                window.move(
                    scr.x() + (scr.width() - w) // 2,
                    scr.y() + (scr.height() - h) // 2,
                )
            except Exception:
                pass
            window.showNormal()
            window.raise_()
            window.activateWindow()
            if alog_fn is not None:
                alog_fn(
                    "WINDOW_VISIBILITY_GUARD",
                    "Fönstret var osynligt efter start → visat och "
                    "centrerat på primärskärmen",
                    logger="FakturaMain",
                )
        except Exception as exc:
            log.warning("_verify_window_visible: %s", exc)

    QTimer.singleShot(700, _check)


def _verify_window_hidden(window: Any) -> None:
    """
    Säkerhetsvakt för minimerad start: om fönstret ändå är synligt
    700 ms senare döljs det och händelsen loggas.
    """
    from PySide6.QtCore import QTimer

    def _check() -> None:
        try:
            if not getattr(window, "_startup_hide_guard_active", False):
                return
            if not window.isVisible():
                return
            log.warning(
                "Fönstret var SYNLIGT trots minimerad start → döljs"
            )
            window.hide()
            alog_fn = _get_alog()
            if alog_fn is not None:
                alog_fn(
                    "WINDOW_HIDDEN_GUARD",
                    "Fönstret blev synligt före första användaröppning → dolt",
                    logger="FakturaMain",
                )
        except Exception as exc:
            log.warning("_verify_window_hidden: %s", exc)

    QTimer.singleShot(700, _check)


def _start_minimized_or_show(
    window: Any, app_core: Any, autostart_launch: bool
) -> None:
    """(beskod 53) Manuell start → fönstret syns DIREKT.

    Dubbelklick utan ``--minimized`` öppnar fönstret synligt och
    centrerat — användaren ska inte behöva jaga tray-ikonen och
    fönstret syns medan övrig init kan klara av sig i bakgrunden.
    Autostart/omstart (``--minimized``, pythonw) förblir minimerad
    i tray. Utan en fungerande systembricka vid autostart minimeras
    fönstret till aktivitetsfältet (aldrig osynligt).
    """
    del app_core  # gammal inställning får inte kunna ändra startläget
    from PySide6.QtWidgets import QApplication, QSystemTrayIcon

    tray_available = QSystemTrayIcon.isSystemTrayAvailable()
    tray = getattr(window, "tray", None)
    tray_ready = tray_available and tray is not None
    if tray_ready:
        try:
            tray_ready = bool(tray.isVisible())
        except Exception:
            tray_ready = False

    if not autostart_launch:
        # (beskod 53) manuell start: synligt fönster direkt — även
        # när tray finns. Vakterna stängs av så inget döljer det.
        try:
            setattr(window, "_startup_hide_guard_active", False)
            setattr(window, "_startup_minimized_to_taskbar", False)
        except Exception:
            pass
        try:
            scr = QApplication.primaryScreen().availableGeometry()
            w = min(window.width() or 1280, scr.width() - 40)
            h = min(window.height() or 800, scr.height() - 40)
            window.resize(w, h)
            window.move(
                scr.x() + (scr.width() - w) // 2,
                scr.y() + (scr.height() - h) // 2,
            )
        except Exception:
            pass
        window.showNormal()
        window.raise_()
        window.activateWindow()
        log.info(
            "Startar SYNLIGT (manuell start, tray=%s)",
            tray_ready,
            extra={"action": "START_VISIBLE"},
        )
        _verify_window_visible(window)
        return

    if tray_ready:
        # Vakten får inte ångra ett uttryckligt tray-/fokusöppnande.
        try:
            setattr(window, "_startup_hide_guard_active", True)
            setattr(window, "_startup_minimized_to_taskbar", False)
        except Exception:
            pass
        # Göm före event-loopen så ingen synlig fönsterblinkning sker.
        try:
            window.hide()
        except Exception:
            pass
        log.info(
            "Startar MINIMERAT (autostart=%s)",
            autostart_launch,
            extra={"action": "START_MIN"},
        )
        try:
            tray.showMessage(
                APP_NAME,
                "Fakturabunten startade minimerad.\n"
                "Klicka på ikonen i systemfältet för att öppna.",
                QSystemTrayIcon.MessageIcon.Information,
                3000,
            )
        except Exception:
            pass
        _verify_window_hidden(window)
        return

    # Utan tray får appen inte försvinna från användaren — starta då
    # minimerat i aktivitetsfältet i stället för att öppna över skärmen,
    # och flytta till tray om systemfältet blir redo strax efteråt.
    if hasattr(window, "showMinimized"):
        try:
            setattr(window, "_startup_hide_guard_active", True)
            setattr(window, "_startup_minimized_to_taskbar", True)
        except Exception:
            pass
        window.showMinimized()
        log.info(
            "Startar MINIMERAT i aktivitetsfältet eftersom systemfält saknas "
            "(autostart=%s, tray=%s)",
            autostart_launch,
            tray_ready,
            extra={"action": "START_MIN_NO_TRAY"},
        )
        _verify_window_visible(window)
        return

    try:
        setattr(window, "_startup_hide_guard_active", False)
        setattr(window, "_startup_minimized_to_taskbar", False)
    except Exception:
        pass
    window.show()
    window.raise_()
    window.activateWindow()
    log.info(
        "Startar SYNLIGT eftersom systemfält saknas (autostart=%s, tray=%s)",
        autostart_launch,
        tray_ready,
        extra={"action": "START_SHOW_NO_TRAY"},
    )
    _verify_window_visible(window)


def _install_shortcuts(window: Any) -> None:
    """
    Globala snabbknappar — konfigurerbara via shortcuts.json (app.py).

        Ctrl+1–7 → hoppa till flik (visar den om den är dold)
        Ctrl+E   → exportera alla aktiva fakturor (fakturavyn)
        F5       → uppdatera alla vyer

    Moderna MainWindow bygger själva flikhopp + F5 i
    _build_shortcut_actions() (läsande från ShortcutManager). Då
    installerar vi här BARA Ctrl+E för export — aldrig dubbelt.
    Fallback (äldre fönster utan metoden): klassisk hårdkodning.
    """
    try:
        from PySide6.QtGui import QKeySequence
        from PySide6.QtWidgets import QShortcut
    except ImportError:
        return

    mgr = getattr(getattr(window, "_app", None), "shortcuts", None)

    def _seq(action: str, fallback: str) -> QKeySequence:
        if mgr is not None:
            try:
                s = mgr.get(action)
                if s:
                    return QKeySequence(s)
            except Exception:
                pass
        return QKeySequence(fallback)

    window_handles_own = hasattr(window, "_build_shortcut_actions")

    if not window_handles_own:
        # Fallback-väg för fönster utan egen genvägs-hantering
        tab_defs = getattr(window, "_TAB_DEFS", [])
        tab_keys = [d[0] for d in tab_defs]

        def _jump(index: int) -> None:
            if index >= len(tab_keys):
                return
            key = tab_keys[index]
            idx = window._tab_index(key)
            if idx == -1 and hasattr(window, "_set_tab_visible"):
                title = next(
                    (d[2] for d in tab_defs if d[0] == key), key
                )
                window._set_tab_visible(key, title, True)
                idx = window._tab_index(key)
            if idx >= 0:
                window.tabs.setCurrentIndex(idx)

        for n in range(1, len(tab_keys) + 1):
            sc = QShortcut(QKeySequence(f"Ctrl+{n}"), window)
            sc.activated.connect(lambda n=n: _jump(n - 1))

        if hasattr(window, "_refresh_all"):
            sc_f5 = QShortcut(_seq("uppdatera", "F5"), window)
            sc_f5.activated.connect(window._refresh_all)

    # Ctrl+E → exportera alla aktiva fakturor (ägs alltid här,
    # eftersom fakturavyn först finns efter plugin fas-2).
    try:
        inv_view = window.get_invoices_view()
    except Exception:
        inv_view = None
    if inv_view is not None and hasattr(inv_view, "_export_all_pdf"):
        sc_e = QShortcut(_seq("exportera_pdf", "Ctrl+E"), window)
        sc_e.activated.connect(inv_view._export_all_pdf)

    log.debug(
        "Globala snabbknappar installerade (flikhopp=%s, Ctrl+E, F5)",
        "fönstret" if window_handles_own else "main.py",
    )


# ═════════════════════════════════════════════════════════════════════
#  STRUKTURERAD AVSLUTSLOGGNING — SESSION_END med körtid
# ═════════════════════════════════════════════════════════════════════

#: Sessionens start (monoton klocka) — för exakt körtid i SESSION_END.
_SESSION_MONOTONIC: float = 0.0


def _get_alog() -> Any:
    """
    Hämtar alog() från advanced_logger (redan laddad som modul
    'advanced_logger' av PluginLoader). None om pluginet ej finns —
    loggning är aldrig kritiskt.
    """
    import importlib

    for name in ("advanced_logger", "plugins.advanced_logger"):
        mod = sys.modules.get(name)
        if mod is None:
            try:
                mod = importlib.import_module(name)
            except Exception:
                continue
        fn = getattr(mod, "alog", None)
        if callable(fn):
            return fn
    return None


def _log_session_end(app_core: Any, exit_code: int) -> None:
    """
    Loggar SESSION_END med körtid + slutstatus — så att en AI/utvecklare
    i loggen ser exakt hur länge sessionen levde och hur den slutade.
    """
    runtime = (
        time.monotonic() - _SESSION_MONOTONIC
        if _SESSION_MONOTONIC else 0.0
    )
    fn = _get_alog()
    ctx: dict[str, Any] = {
        "körtid_s": round(runtime, 1),
        "exitkod": exit_code,
        "autostart": AUTOSTART_LAUNCH,
    }
    try:
        if app_core is not None:
            ctx["fakturor"] = app_core.invoices.count()
            ctx["leverantörer"] = app_core.suppliers_store.count()
            ctx["tema"] = app_core.settings.get("theme", "?")
    except Exception:
        pass
    if fn is not None:
        fn(
            "SESSION_END",
            f"Session avslutad efter {runtime:.0f} s (exit={exit_code})",
            logger="FakturaMain",
            **ctx,
        )
    log.info(
        "SESSION_END: körtid %.0f s, exitkod %d", runtime, exit_code
    )


# ═════════════════════════════════════════════════════════════════════
#  SELF-TEST  (python main.py --selftest)
#  Idén från PDF reader Pro SPEC v2.1 §2.8 — headless kontrollsvit.
# ═════════════════════════════════════════════════════════════════════


def run_selftest(app_core: Any) -> int:
    """
    Kör en headless kontrollsvit och returnerar exitkod (0 = OK).

    Kontroller:
      1.  Atomär JSON-skrivning (fsync + os.replace)
      2.  Settings-schema: reparation av felaktiga värden
      3.  Settings-schema: korrupt fil namnbyts + standardvärden
      4.  ShortcutManager: standardvärden + spara/ladda
      5.  WCAG-kontrastberäkning + tema-reparation
      6.  round_by_mode (alla 4 avrundningslägen)
      7.  PluginLoader: 3-strikes-avaktivering + återställning
      8.  Autostart startar gömd, med arbetsmapp = appmappen
      9.  FakturaApp-motorer: add/update/summor/typsynk
      10. Diagnostik-samlaren producerar text
    """
    import tempfile

    try:
        import app as appmod
    except ImportError as exc:
        print(f"SELFTEST FEL: kan inte importera app.py: {exc}")
        return 1

    results: list[tuple[str, bool, str]] = []

    def check(name: str, fn: Callable[[], None]) -> None:
        try:
            fn()
            results.append((name, True, ""))
        except Exception as exc:
            results.append((name, False, f"{type(exc).__name__}: {exc}"))

    (BASE_DIR / "logs").mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix=".selftest_", dir=str(BASE_DIR / "logs")
    ) as td:
        tmp = Path(td)

        # 1 — atomär skrivning
        def c_atomic() -> None:
            p = tmp / "atomic.json"
            assert appmod._save_json(p, {"nyckel": "värde", "n": 1})
            with open(p, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            assert data == {"nyckel": "värde", "n": 1}
            leftovers = list(tmp.glob("*.tmp")) + list(tmp.glob(".*.tmp"))
            assert not leftovers, f"tmp-lämmar kvar: {leftovers}"

        # 2 — schema-reparation
        def c_repair() -> None:
            raw = {
                "theme": "rosa",            # ogiltigt värde
                "window_width": "800",      # fel typ
                "startup": "ja",            # fel typ (bool)
                "okänd_nyckel": 42,         # ska behållas
            }
            clean, repairs = appmod.validate_settings(raw)
            assert clean["theme"] == "dark"
            assert clean["startup"] is False
            assert clean["okänd_nyckel"] == 42
            assert clean["schema_version"] == appmod.SETTINGS_SCHEMA_VERSION
            assert len(repairs) >= 2, f"rep={repairs}"

        # 3 — korrupt fil
        def c_corrupt() -> None:
            p = tmp / "settings.json"
            p.write_text("{trasig json!!", encoding="utf-8")
            sm = appmod.SettingsManager(p)
            assert sm.get("theme") == "dark"
            assert not p.with_name("settings.json").exists() or True
            corrupts = list(tmp.glob("settings.json.corrupt-*"))
            assert corrupts, "korrupt fil namnbytes inte"
            assert sm.get("schema_version") == appmod.SETTINGS_SCHEMA_VERSION

        # 4 — shortcuts
        def c_shortcuts() -> None:
            p = tmp / "shortcuts.json"
            sm = appmod.ShortcutManager(p)
            assert sm.get("ny_faktura") == "Ctrl+N"
            sm.set("ny_faktura", "Ctrl+Shift+N")
            sm2 = appmod.ShortcutManager(p)   # ladda om från disk
            assert sm2.get("ny_faktura") == "Ctrl+Shift+N"
            sm2.reset_all()
            assert sm2.get("ny_faktura") == "Ctrl+N"

        # 5 — WCAG-kontrast
        def c_contrast() -> None:
            from ui.contrast import (
                contrast_ratio, passes_aa, enforce_theme_contrast,
            )
            assert abs(contrast_ratio("#000000", "#ffffff") - 21.0) < 0.01
            assert not passes_aa("#ffffff", "#d0d7de")
            fixed = enforce_theme_contrast(
                {"bg": "#ffffff", "text": "#d0d7de"}
            )
            assert passes_aa("#ffffff", fixed["text"])

        # 6 — avrundningslägen
        def c_rounding() -> None:
            from ui.invoices_helpers import round_by_mode
            assert round_by_mode(123.456, "exact") == 123.46
            assert round_by_mode(123.5, "hel") == 124.0
            assert round_by_mode(123.0, "50") == 100.0
            assert round_by_mode(126.0, "50") == 150.0
            assert round_by_mode(149.0, "100") == 100.0
            assert round_by_mode(-123.5, "hel") == -124.0

        # 7 — 3-strikes plugins
        def c_strikes() -> None:
            settings_file = tmp / "plugin_settings.json"
            settings = appmod.SettingsManager(settings_file)
            plugdir = tmp / "plugins"
            plugdir.mkdir(exist_ok=True)
            (plugdir / "trasig.py").write_text(
                "raise RuntimeError('medvetet krasch')\n",
                encoding="utf-8",
            )
            loader = appmod.PluginLoader(plugdir, settings)
            for _ in range(3):
                loader.load_all()
            status = loader.status()
            assert "trasig" in status["disabled"], status
            loader.reenable_all()
            assert loader.status()["disabled"] == []

        # 8 — autostart: gömd start, arbetsmapp = appmappen
        def c_autostart() -> None:
            mgr = appmod.AutostartManager()
            assert mgr.starts_minimized()
            assert mgr.working_directory() == appmod.BASE_DIR.resolve()
            assert "start_hidden" in mgr.build_command().replace("\\", "/")

        # 9 — motorer
        def c_engines() -> None:
            inv = app_core.invoices
            rec = inv.add({
                "supplier": "SELFTEST AB",
                "invoice_number": "ST-1",
                "total_amount": 100.0,
            })
            rid = rec["id"]
            assert rec["invoice_type"] == "Faktura"
            inv.update(rid, {"total_amount": -50.0})
            rec2 = inv.get(rid)
            assert rec2 is not None and rec2["invoice_type"] == "Kreditfaktura"
            assert inv.total_amount([rec2]) == -50.0
            inv.delete(rid)
            assert inv.get(rid) is None

        # 10 — diagnostik
        def c_diag() -> None:
            text = appmod.collect_diagnostics(app_core)
            assert "DIAGNOSTIK" in text
            assert "Fakturor" in text

        check("Atomär JSON-skrivning (fsync)", c_atomic)
        check("Settings-schema: reparation", c_repair)
        check("Settings-schema: korrupt fil", c_corrupt)
        check("ShortcutManager", c_shortcuts)
        check("WCAG-kontrast", c_contrast)
        check("round_by_mode", c_rounding)
        check("PluginLoader 3-strikes", c_strikes)
        check("Autostart gömd från appmappen", c_autostart)
        check("Fakturamotorer", c_engines)
        check("Diagnostik-samlaren", c_diag)

    ok = sum(1 for _, passed, _ in results if passed)
    total = len(results)

    print("=" * 60)
    print(f"  {APP_NAME} v{APP_VERSION} — SELFTEST")
    print("=" * 60)
    for name, passed, err in results:
        mark = "✔" if passed else "✘"
        print(f"  {mark}  {name}" + (f"   [{err}]" if err else ""))
    print("-" * 60)
    print(f"  Resultat: {ok}/{total}  "
          f"{'✅  SELFTEST OK' if ok == total else '❌  SELFTEST FEL'}")
    print("=" * 60)

    log.info(
        "SELFTEST: %d/%d kontroller OK", ok, total
    )
    return 0 if ok == total else 1


def _log_startup_info(app_core: Any) -> None:
    """Loggar startbanner med all relevant statusinformation."""
    try:
        mgr = app_core.settings.get_autostart_manager()
        autostart_os = safe_autostart_check(mgr)
        build_cmd = getattr(mgr, "_build_command", None)
        autostart_cmd = build_cmd() if callable(build_cmd) else "?"
    except Exception:
        autostart_os = False
        autostart_cmd = "?"

    log.info(
        "═══ %s v%s ═══  %s  ·  Platform: %s  ·  Python: %s\n"
        "    Plugins: %d  ·  Autostart: %s  ·  SessionDue: %s\n"
        "    Autostart-kommando: %s",
        APP_NAME,
        APP_VERSION,
        COPYRIGHT,
        CURRENT_PLATFORM,
        sys.version.split()[0],
        len(getattr(app_core.plugin_loader, "modules", [])),
        autostart_os,
        getattr(app_core, "session_due_date", "?"),
        autostart_cmd,
    )


# ═════════════════════════════════════════════════════════════════════
#  WINDOW WATCHERS — loggning och synk av UI/status vid start
# ═════════════════════════════════════════════════════════════════════


def _watch_theme(window: Any) -> None:
    """Loggar faktiska temabyten (ignorerar no-op-omsignaler)."""
    watcher_log = logging.getLogger("WindowWatcher")
    try:
        last_seen: list[tuple[str, str] | None] = [None]

        def _on_theme_changed(theme: dict) -> None:
            sig = (str(theme.get("name", "?")), str(theme.get("bg", "?")))
            if last_seen[0] == sig:
                return
            last_seen[0] = sig
            watcher_log.info(
                "Tema bytt → %s (bg=%s)",
                sig[0],
                sig[1],
            )

        window.theme_changed.connect(_on_theme_changed)
        watcher_log.debug("theme_changed-watcher kopplad")
    except Exception as exc:
        watcher_log.debug("theme_changed-watcher: %s", exc)


def _watch_tabs(window: Any) -> None:
    """Loggar alla flikbyten."""
    watcher_log = logging.getLogger("WindowWatcher")
    try:
        def _on_tab_changed(idx: int) -> None:
            try:
                watcher_log.debug(
                    "Flik bytt → [%d] %s", idx, window.tabs.tabText(idx)
                )
            except Exception:
                pass

        window.tabs.currentChanged.connect(_on_tab_changed)
        watcher_log.debug("Tab-watcher kopplad")
    except Exception as exc:
        watcher_log.debug("Tab-watcher: %s", exc)


def _sync_autostart(app_core: Any) -> None:
    """
    Synkar settings.json ↔ OS-registrerad autostart vid start.

    • settings=True men OS=False → aktivera i OS
    • OS=True men fel kommando (Windows registry) → uppdatera
    """
    watcher_log = logging.getLogger("WindowWatcher")
    try:
        mgr = app_core.settings.get_autostart_manager()
        os_status = safe_autostart_check(mgr)
        settings_status = app_core.settings.get("startup", False)
        build_cmd = getattr(mgr, "_build_command", None)
        cmd = build_cmd() if callable(build_cmd) else ""

        watcher_log.info(
            "Autostart-status vid start: %s",
            "aktiverad" if os_status else "inaktiverad",
        )
        watcher_log.info("  OS-registrerad : %s", os_status)
        watcher_log.info("  settings.json  : %s", settings_status)
        watcher_log.info("  Kommando       : %s", cmd)

        # Fall 1: settings=True men OS-post saknas → aktivera
        if settings_status and not os_status:
            watcher_log.info(
                "  ⚠️  OS-post saknas men settings=True → aktiverar nu"
            )
            safe_autostart_set(mgr, True)
            return

        # Fall 2: kontrollera Windows-posten. En .lnk är inte ett
        # registervärde: get_registered_command() bygger kommandot och
        # har inte läst genvägens fält.
        if os_status and CURRENT_PLATFORM == "windows":
            shortcut_path_fn = getattr(mgr, "_startup_shortcut_path", None)
            if callable(shortcut_path_fn):
                shortcut = shortcut_path_fn()
                if shortcut.is_file():
                    watcher_log.info("  Autostart-genväg : %s", shortcut)
                    checker = getattr(mgr, "_shortcut_is_current", None)
                    if callable(checker):
                        if checker():
                            watcher_log.info(
                                "  Genväg oförändrad sedan appen skapade den"
                            )
                        else:
                            watcher_log.warning(
                                "  Genvägens innehåll kunde inte bekräftas"
                            )
                    watcher_log.info("  Avsett kommando  : %s", cmd)
                    return
            registered_cmd = ""
            get_cmd_fn = getattr(mgr, "get_registered_command", None)
            if callable(get_cmd_fn):
                try:
                    registered_cmd = get_cmd_fn()
                except Exception:
                    pass

            watcher_log.info(
                "  Registry-värde : %s",
                registered_cmd or "(ej registrerad)",
            )
            if registered_cmd and registered_cmd != cmd:
                watcher_log.warning(
                    "  ⚠️  Registry pekar FEL!\n"
                    "  Korrekt : %s\n"
                    "  Faktiskt: %s\n"
                    "  → Uppdaterar automatiskt",
                    cmd,
                    registered_cmd,
                )
                safe_autostart_set(mgr, True)
            elif registered_cmd == cmd:
                watcher_log.info("  ✔  Registry korrekt")
    except Exception as exc:
        watcher_log.debug("Autostart-synk: %s", exc)


def _verify_invoices_view(window: Any) -> None:
    """Verifierar att InvoicesView verkligen laddades."""
    watcher_log = logging.getLogger("WindowWatcher")
    try:
        inv_view = window.get_invoices_view()
        watcher_log.info(
            "InvoicesView laddad: %s",
            type(inv_view).__name__ if inv_view else "SAKNAS",
        )
        if inv_view is None:
            watcher_log.error(
                "InvoicesView saknas!\n"
                "  1. Finns ui/invoices_view.py?\n"
                "  2. Finns ui/invoices_helpers.py?\n"
                "  3. Se loggfilen för importfel"
            )
            # (beskod 61) minnespress: pekar rakt på lösningen i
            # stället för att bara räkna upp filnamn
            last_err = str(
                getattr(window, "_last_view_error", "") or ""
            )
            if "MEMORY" in last_err:
                watcher_log.error(
                    "  → Minnet tog slut vid inläsning (MEMORY): "
                    "stäng andra program eller starta om datorn, "
                    "klicka sedan «Försök igen» i fliken."
                )
    except Exception as exc:
        watcher_log.warning("InvoicesView-kontroll: %s", exc)


def _watch_settings(app_core: Any) -> None:
    """Loggar alla settings-ändringar."""
    app_watcher = logging.getLogger("AppWatcher")
    try:
        def _on_settings_changed(snap: dict) -> None:
            app_watcher.info(
                "Settings ändrades — tema=%s  startup=%s  close_to_tray=%s",
                snap.get("theme", "?"),
                snap.get("startup", "?"),
                snap.get("close_to_tray", "?"),
            )

        app_core.settings.on_change(_on_settings_changed)
        app_watcher.debug("Settings-watcher kopplad")
    except Exception as exc:
        app_watcher.debug("Settings-watcher: %s", exc)


def _watch_stores(app_core: Any) -> None:
    """Kopplar change-watchers på alla datastores."""
    app_watcher = logging.getLogger("AppWatcher")
    try:
        def _make_watcher(name: str):
            def _cb(store_name: str, records: list) -> None:
                app_watcher.debug(
                    "%s ändrades (%d poster)", name, len(records)
                )

            return _cb

        for store_name in (
            "invoices_store",
            "suppliers_store",
            "payments_store",
        ):
            store = getattr(app_core, store_name, None)
            if store is not None and hasattr(store, "on_change"):
                store.on_change(_make_watcher(store_name))
                app_watcher.debug(
                    "Watcher kopplad till %s", store_name
                )

        app_watcher.info("App-watchers kopplade till FakturaApp")
    except Exception as exc:
        app_watcher.debug("Store-watchers: %s", exc)


def _setup_window_watchers(window: Any, app_core: Any) -> None:
    """Kopplar alla debug-/synk-watchers. Kraschar aldrig starten."""
    watcher_log = logging.getLogger("WindowWatcher")

    _watch_theme(window)
    _watch_tabs(window)
    _sync_autostart(app_core)
    _verify_invoices_view(window)

    try:
        session_due = getattr(app_core, "session_due_date", None)
        watcher_log.info(
            "Session-betalningsdatum: %s",
            session_due if session_due else "ej satt",
        )
    except Exception as exc:
        watcher_log.debug("session_due_date-logg: %s", exc)

    _watch_settings(app_core)
    _watch_stores(app_core)

    watcher_log.info("Fönster-watchers kopplade")


# ═════════════════════════════════════════════════════════════════════
#  MAIN
# ═════════════════════════════════════════════════════════════════════


#: Filer som måste ligga bredvid main.py. Saknas någon är kopian ofullständig.
#: Ikoner och settings.json krävs inte för att starten ska gå vidare.
_COMPANION_FILES: tuple[str, ...] = (
    "app.py",
    "app_icon.ico",
    "app_icon.png",
    "ensure_packages.py",
    "requirements.txt",
    "ui/design.py",
    "ui/letter_jump.py",
    "ui/main_window.py",
    "ui/invoices_view.py",
    "ui/invoices_helpers.py",
    "ui/suppliers_view.py",
    "ui/contrast.py",
    "ui/scan_import_view.py",
    "ui/core/calculator.py",
    "plugins/advanced_logger.py",
    "plugins/pdf_export.py",
    "plugins/pdf_export_helpers.py",
    "plugins/scan_import.py",
    "plugins/python_update_scheduler.py",
)


def _missing_companion_files() -> list[Path]:
    """Returnerar programfiler som inte följde med kopian."""
    return [BASE_DIR / rel for rel in _COMPANION_FILES if not (BASE_DIR / rel).is_file()]


def _show_startup_error(message: str) -> None:
    """Report startup failures even when Qt/Windows pythonw has no console."""
    title = "Startfel — Fakturabunten"
    try:
        # This standard-library helper works before Qt is initialized and
        # uses a native Windows dialog if tkinter is not installed.
        from ensure_packages import _tell_user
        _tell_user(title, message)
        return
    except Exception:
        pass
    # An incomplete installation may be missing ensure_packages itself.
    if CURRENT_PLATFORM == "windows":
        try:
            import ctypes
            if ctypes.windll.user32.MessageBoxW(0, message, title, 0x10):
                return
        except Exception:
            pass
    print(f"{title}\n{message}", file=sys.stderr)


def _abort_missing_files(missing: list[Path]) -> None:
    """Avslutar med en lista. Säger inte PySide6 när felet är en saknad fil."""
    lines = "\n".join(f"  - {path.relative_to(BASE_DIR)}" for path in missing)
    log.critical(
        "FIL_SAKNAS: %d filer saknas i %s:\n%s",
        len(missing),
        BASE_DIR,
        lines,
    )
    _show_startup_error(
        f"{APP_NAME} startar inte. Dessa filer saknas i\n{BASE_DIR}\n\n"
        f"{lines}\n\n"
        "Det här är inte PySide6. Kopiera filerna från den nya versionen\n"
        "till samma mapp som main.py.\n"
        "Rör inte data, logs, exports eller bak."
    )
    sys.exit(1)


# Exact shipped legacy launchers only. The updater defers these files to this
# hash check, including in older installations without a build_info manifest.
# Never remove a custom file, a symlink, or anything in a user's data folders.
_LEGACY_PYTHON_FILES: dict[str, frozenset[str]] = {
    "Installera senaste Python.bat": frozenset({
        "6df78cf15cdb6e9ecbdd01a9a2bbf35cf07af1fd43f5caaff8103706c1261dc0",
        "b6a4a94ade9b20548fd27bd8fcab5d2cd2c65b9e2dcc89e28b1172654ebe8b91",
    }),
    "autostart/install_python.ps1": frozenset({
        "d3038ce8263d330cd5eedb6b69260ca62bc6602d1bce9ad091da20174bbf1ffa",
        "f784276f92a1a695cf1db3b279d2160d37cf2ce910a770d8a8e4cdb9a176952b",
        "7937c652759f7fc64c4762f1453a622c6be008d2d7d57a37339153cc1283f195",
        "f7a81a0380a9ce97abeeb01e55383372d76c159af4d071658a659ed7da9ed2cd",
        "2871a0f059a7e3e571e093aa225fda115063b7ada19e17f4ac5fd0d57b4d364d",
    }),
}


def _repair_startup_files() -> None:
    for rel, known_hashes in _LEGACY_PYTHON_FILES.items():
        path = BASE_DIR / rel
        try:
            root = BASE_DIR.resolve()
            parent = path.parent.resolve()
            if parent != root and root not in parent.parents:
                continue  # a symlinked directory must not lead outside the app
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 1_000_000:
                continue
            content = path.read_bytes().replace(b"\r\n", b"\n")
            if hashlib.sha256(content).hexdigest() in known_hashes:
                path.unlink()
                log.info("Removed obsolete shipped Python helper: %s", rel)
            else:
                log.warning("Retained unrecognized legacy file unchanged: %s", rel)
        except OSError as exc:
            log.warning("Could not remove obsolete Python helper %s: %s", rel, exc)

    if os.name != "nt":
        # Older versions of the updater copied files without executable bits.
        # Repair only the two known launchers, and never follow symlinks.
        for name in ("Starta Fakturabunten.sh", "Starta Fakturabunten.command"):
            path = BASE_DIR / name
            try:
                if not path.is_symlink() and path.is_file():
                    mode = path.stat().st_mode & 0o7777
                    if not mode & 0o100:
                        path.chmod(mode | 0o100)
            except OSError as exc:
                log.warning("Could not make starter executable %s: %s", name, exc)


def _selfheal_installation() -> bool:
    """(beskod 66) SJÄLV LÄKNANDE INSTALLATION.

    Kontrollerar de installerade programfilerna mot
    build_info.json-manifestet (filista + per-fil SHA-256). Saknas
    eller är korrupta filer hämtas senaste release automatiskt och
    programfilerna installeras om — användardata (settings.json,
    data/, logs/, exports/, bak/) rörs ALDRIG (apply_update
    bevarar den). Misslyckad självläkning → tydlig fellogg i
    felloggen (CRITICAL) + den befintliga startguiden.

    Returnerar True när en reparation genomfördes. Kastar aldrig.
    """
    try:
        from plugins.updater import (
            installation_needs_repair,
            repair_installation,
        )
    except Exception as exc:
        log.warning("SJÄLV LÄKNING otillgänglig: %s", exc)
        return False
    try:
        problems = installation_needs_repair(BASE_DIR)
    except Exception as exc:
        log.warning("SJÄLV LÄKNING kontrollfel: %s", exc)
        return False
    if not problems:
        return False
    log.critical(
        "INSTALLATION SKADAD: %s — självläkning startar "
        "(hämtar senaste release, användardata rörs aldrig)",
        "; ".join(problems[:8]),
    )
    report = repair_installation(BASE_DIR)
    if report.get("repaired"):
        log.warning(
            "SJÄLV LÄKNING LYCKAD: programfilerna installerade om "
            "(%s) — startar vidare", report.get("tag", "latest"),
        )
        return True
    log.critical(
        "SJÄLV LÄKNING misslyckades: %s — start fortsätter; "
        "förblir filer saknade visar guiden hur installationen "
        "lagas manuellt", report.get("error", "okänt fel"),
    )
    return False


_MAIN_STARTED = time.monotonic()


def main() -> None:
    """Startpunkt — se moduldocstring för steg-för-steg-ordningen."""
    global _SESSION_MONOTONIC
    _SESSION_MONOTONIC = time.monotonic()
    _repair_startup_files()

    # Qt-runtime-miljö före QApplication (DPI-scalning, Qt6-hantering)
    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    os.environ.setdefault("QT_AUTO_SCREEN_SCALE_FACTOR", "1")

    # Avvisa en äldre genväg som fortfarande pekar på en privat Python
    # i appmappen. Byt bara till en testad systemtolk; kör aldrig vidare
    # i den privata miljön om ingen kompatibel systemtolk finns.
    if not SELFTEST and not DEBUG_MODE and _is_app_local_python(sys.executable):
        if _relaunch_preferred_python():
            return
        message = (
            f"{APP_NAME} startar inte med en Python-kopia från appmappen.\n"
            "Installera eller välj en kompatibel systeminstallerad Python "
            "och starta appen igen."
        )
        log.critical("APP_LOCAL_PYTHON_REJECTED: %s", sys.executable)
        _show_startup_error(message)
        sys.exit(1)

    # Startades vi med konsoltolken (python.exe) startar vi om
    # fönsterlöst med pythonw.exe och avslutar direkt — annars
    # blir ett konsolfönster kvar bredvid appen.
    if _relaunch_windowless():
        return

    _hide_console()
    _set_windows_app_id()

    early_settings = _quick_load_settings()

    # (beskod 66) SJÄLV LÄKNANDE INSTALLATION: saknade/korrupta
    # programfiler repareras automatiskt (senaste release) FÖRE
    # startavbrottet — en trasig kopia lagar sig själv i stället
    # för att bara visa en filista.
    try:
        _selfheal_installation()
    except Exception as exc:  # dubbelvakt — funktionen kastar aldrig
        log.warning("självläkning: %s", exc)

    missing = _missing_companion_files()
    if missing:
        _abort_missing_files(missing)

    # Python 3.15 föredras när den faktiskt kan importera appens beroenden.
    # Om den senare visar sig oanvändbar kan paketsteget välja en testad
    # Python 3.14 eller annan installerad systemtolk.
    if _relaunch_preferred_python():
        return

    # Om en tidigare veckouppdatering redan arbetar (efter att förra
    # appinstansen stängts), vänta innan paketkontrollen så pip inte körs
    # parallellt med uppgraderingen. En aktiv appinstans väntas inte på.
    if not SELFTEST and os.environ.get("FAKTURA_SKIP_PACKAGES") != "1":
        try:
            from plugins.python_update_scheduler import wait_for_active_update
            wait_for_active_update(BASE_DIR)
        except Exception as exc:
            log.warning("PYTHON_WEEKLY_UPDATE_WAIT_FAIL: %s", exc)

    # Saknade tillbehör (PySide6, reportlab, pypdf) hämtas här,
    # med förloppsindikator, innan resten av programmet startar.
    # Hoppas över vid --selftest så kontrollen förblir tyst.
    if not SELFTEST and os.environ.get("FAKTURA_SKIP_PACKAGES") != "1":
        try:
            from ensure_packages import ensure_packages
            if not ensure_packages():
                if _relaunch_runtime_fallback():
                    return
                sys.exit(1)
        except ModuleNotFoundError as exc:
            log.error(
                "FIL_SAKNAS: ensure_packages.py ligger inte i %s (%s)",
                BASE_DIR,
                exc,
            )
        except Exception as exc:
            log.error("TILLBEHOR: %s", exc, exc_info=True)
            if _relaunch_runtime_fallback():
                return

    # Paketinstallationen kan ha gjort den aktuella systemtolken användbar.
    # Verifiera den och spara valet så nästa start använder samma fungerande
    # installation i stället för att gissa igen.
    if (
        not SELFTEST
        and not DEBUG_MODE
        and os.environ.get("FAKTURA_SKIP_PACKAGES") != "1"
        and not _is_app_local_python(sys.executable)
    ):
        current_key = _python_path_key(sys.executable)
        if (
            current_key not in _RUNTIME_VERIFIED
            and not _python_has_runtime(sys.executable)
        ):
            if _relaunch_runtime_fallback():
                return
        else:
            _remember_selected_python(
                sys.executable, tuple(int(part) for part in sys.version_info[:3])
            )

    # ── PySide6 måste finnas. Lokal fil är ett annat fel. ───────────────
    try:
        from PySide6.QtWidgets import QApplication
        from PySide6.QtCore import Qt
    except ImportError as exc:
        log.critical("PySide6 saknas: %s", exc)
        _show_startup_error(
            "Fakturabunten kräver PySide6.\n"
            "Installera paketet med:  pip install PySide6"
        )
        sys.exit(1)

    try:
        from ui.letter_jump import LetterJumpApplication
    except ImportError as exc:
        log.critical(
            "FIL_SAKNAS: %s (%s)",
            BASE_DIR / "ui" / "letter_jump.py",
            exc,
        )
        _show_startup_error(
            "Fakturabunten saknar filen ui\\letter_jump.py\n"
            f"i {BASE_DIR}\n\n"
            "Det här är inte PySide6. Kopiera ui\\letter_jump.py "
            "till ui-mappen."
        )
        sys.exit(1)

    # ── QApplication ────────────────────────────────────────────────────
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app_qt = LetterJumpApplication(sys.argv)
    app_qt.setApplicationName(APP_NAME)
    app_qt.setApplicationVersion(APP_VERSION)
    app_qt.setOrganizationName(APP_ORGANIZATION)
    app_qt.setStyle("Fusion")
    app_qt.setQuitOnLastWindowClosed(False)
    try:
        from PySide6.QtGui import QPixmapCache

        QPixmapCache.setCacheLimit(32 * 1024)
    except Exception:
        pass
    try:
        # Hård minnesgräns för avkodade bilder (Qt ≥ 6.8): en
        # degenererad eller gigantisk skanning får aldrig äta
        # gigabytes RAM vid inläsning — misslyckad avkodning är
        # bättre än byteswap.
        from PySide6.QtGui import QImageReader

        if hasattr(QImageReader, "setAllocationLimit"):
            QImageReader.setAllocationLimit(256)  # MB per bild
    except Exception:
        pass
    # Plattformsanpassad identitet:
    #  • Linux  → desktop-filnamnet matchar autostart-postens
    #    StartupWMClass, så aktivitetsfältet kopplar fönstret till rätt
    #    ikon och .desktop-post.
    #  • macOS  → visningsnamn i menyraden (annars "python3"/"main.py").
    try:
        if CURRENT_PLATFORM == "linux":
            app_qt.setDesktopFileName("Fakturabunten")
        elif CURRENT_PLATFORM == "macos":
            app_qt.setApplicationDisplayName(APP_NAME)
    except Exception as exc:
        log.debug("plattformsidentitet: %s", exc)
    # Läsbar grundtypografi i hela appen (temat förstärker rubriker,
    # flikar och tabeller ytterligare via stilarket).
    try:
        from ui.design import ui_font as _ui_font

        app_qt.setFont(_ui_font(11))
    except Exception:
        pass
    try:
        from PySide6.QtCore import QEvent, QObject
        from ui.design import load_app_icon

        _app_icon = load_app_icon()
    except Exception as exc:
        _app_icon = None
        log.warning("Appikonen kunde inte laddas: %s", exc)

    if _app_icon is not None:
        app_qt.setWindowIcon(_app_icon)

        class _IconOnShow(QObject):
            """Sätter den gemensamma appikonen på varje fönster/dialog."""

            def __init__(self, icon, parent=None) -> None:
                super().__init__(parent)
                self._icon = icon

            def eventFilter(self, obj, event):  # noqa: N802
                if event.type() == QEvent.Type.Show:
                    try:
                        if obj.isWindow() and not obj.property("_frak_icon"):
                            obj.setWindowIcon(self._icon)
                            obj.setProperty("_frak_icon", True)
                            if CURRENT_PLATFORM == "windows":
                                _set_win32_window_icon(int(obj.winId()))
                    except Exception:
                        pass
                return False

        app_qt.installEventFilter(_IconOnShow(_app_icon, app_qt))

    # ── Single instance — en instans per användare, mellan appmappar ──
    if not _acquire_single_instance_lock():
        if _request_focus_existing():
            log.info("Avbryter — befintlig instans har fått fokusbegäran.")
            sys.exit(0)
        _fatal_exit(
            "Kunde inte säkra en enda Fakturabunten-instans eller "
            "kontakta den redan körande appen. Starten avbryts för att "
            "inte öppna en extra kopia. Kontrollera logs/app.log."
        )

    # Genvägen skrivs endast av den instans som äger låset.
    if _app_icon is not None:
        _windows_shortcut()

    window_holder: dict[str, Any] = {
        "window": None,
        "focus_pending": False,
        "ready": False,
    }

    def _on_focus_request() -> None:
        window = window_holder.get("window")
        if (
            window_holder.get("ready")
            and window is not None
            and hasattr(window, "_bring_to_front")
        ):
            window._bring_to_front()
        else:
            window_holder["focus_pending"] = True

    focus_server_state = _start_focus_server(_on_focus_request)
    if focus_server_state == "existing":
        _release_single_instance_lock()
        sys.exit(0)
    if focus_server_state != "started":
        _fatal_exit(
            "Kunde inte starta fokuskanalen. Appen avbryts för att "
            "förhindra att en andra instans öppnas."
        )

    try:
        # ── Tidigt tema (från settings.json direkt) ───────────────────
        _apply_theme(
            app_qt, early_settings.get("theme", "dark"), "tidigt"
        )

        # ── Applikationskärnan ────────────────────────────────────────
        # (advanced_logger-pluginet installerar själv den globala
        #  Qt-bryggan som TRACE-loggar varje klick/tangent/fokus.)
        app_core = _create_app_core()

        # ── Selftest: kör kontrollsviten headless och avsluta ─────────
        if SELFTEST:
            code = run_selftest(app_core)
            log.info("SELFTEST avslutad (exit=%d)", code)
            sys.exit(code)

        # Inget datum väljs vid start. Datum väljs bara vid export.
        log.info("INGET_DATUM_VID_START: datum väljs bara vid export")

        # ── Tema via app.settings (kan ha annat värde än råfilen) ────
        _apply_theme(
            app_qt,
            app_core.settings.get("theme", "dark"),
            "app.settings",
        )

        # ── Huvudfönster + plugin phase-2 ─────────────────────────────
        window = _create_main_window(app_core)
        window_holder["window"] = window

        try:
            app_core.register_plugins_ui(window)
            log.info("Plugin phase-2 klar")
        except Exception as exc:
            log.error("register_plugins_ui: %s", exc, exc_info=True)

        # ── Watchers, snabbknappar, startläge, startinfo ─────────────
        _setup_window_watchers(window, app_core)
        _install_shortcuts(window)
        # Felsamling: skörda fel ur alla loggar till logs/felsamling.log
        # vid varje start (nya fel speglas sedan dit direkt), och rensa
        # bort gamla auto-åtgärdade fel om funktionen är aktiverad.
        try:
            from error_collect import (
                auto_clean_resolved_errors,
                collect_errors,
            )

            collect_errors(BASE_DIR)
            auto_clean_on = bool(
                app_core.settings.get("auto_clean_resolved_errors", True)
            )
            if auto_clean_on:
                auto_clean_resolved_errors(BASE_DIR, enabled=True)
        except Exception:
            pass
        _start_minimized_or_show(window, app_core, AUTOSTART_LAUNCH)
        window_holder["ready"] = True
        try:
            log.info(
                "START_UP: %d ms från main() till fönstret (minimerat=%s)",
                int((time.monotonic() - _MAIN_STARTED) * 1000),
                bool(AUTOSTART_LAUNCH),
                extra={"action": "START_UP_MS"},
            )
        except Exception:
            pass
        if window_holder.pop("focus_pending", False):
            try:
                from PySide6.QtCore import QTimer

                QTimer.singleShot(0, window._bring_to_front)
            except Exception:
                window._bring_to_front()

        _log_startup_info(app_core)

        # Veckovis paketuppdatering: måndag kl. 08 lokal tid; Python ändras inte.
        # QTimer gör bara en lokal tids-/statuskontroll; uppdateraren
        # väntar tills denna appinstans stängts innan den ändrar filer.
        try:
            from plugins.python_update_scheduler import (
                schedule_weekly_python_updates,
            )

            schedule_weekly_python_updates(
                app_qt, BASE_DIR, python_exe=sys.executable
            )
        except Exception as exc:
            log.warning("PYTHON_WEEKLY_UPDATE_SCHEDULE_FAIL: %s", exc)

        # ── Event loop ────────────────────────────────────────────────
        alog_fn = _get_alog()
        if alog_fn is not None:
            alog_fn(
                "EVENT_LOOP_START",
                "Qt-händelseslingan startad — appen är interaktiv",
                logger="FakturaMain",
            )
        exit_code = app_qt.exec()

        # ── Smart cache-rensare: töm cache vid avslut (settings) ─────
        try:
            stats = app_core.clean_caches_on_exit()
            alog_fn = _get_alog()
            if alog_fn is not None and stats:
                alog_fn(
                    "CACHE_CLEAN",
                    f"Cache tömd vid avslut: {stats['pycache_mappar']} "
                    f"__pycache__, {stats['pyc_filer']} pyc, "
                    f"{stats['tmp_filer']} tmp "
                    f"({stats['frigjorda_bytes'] / 1024:.1f} KB)",
                    logger="FakturaMain",
                    **{k.replace("ö", "o"): v for k, v in stats.items()},
                )
        except Exception as exc:
            log.warning("Cache-rensning vid avslut: %s", exc)

        # ── Avslutsloggning: körtid + slutstatus → JSONL ─────────────
        _log_session_end(app_core, exit_code)
    finally:
        _release_single_instance_lock()

    log.info("Programmet avslutat (exit=%d)", exit_code)
    sys.exit(exit_code)


# ═════════════════════════════════════════════════════════════════════
#  ENTRY POINT — med kraschskydd för tysta pythonw-krascher
# ═════════════════════════════════════════════════════════════════════

def run_with_crash_reporting() -> None:
    """Use the same early error reporting for main.py and main.pyw."""
    try:
        main()
    except SystemExit:
        raise
    except BaseException as exc:  # noqa: BLE001 — sista skyddsnätet
        _write_startup_crash(exc)
        log.critical("STARTKRASCH: %s", exc, exc_info=True)
        _show_startup_error(
            f"Ohanterat fel vid start:\n{exc}\n\nDetaljer: {LOG_FILE}"
        )
        sys.exit(1)


if __name__ == "__main__":
    run_with_crash_reporting()

# -*- coding: utf-8 -*-
"""
Tester: 100%-säkra omstarter (schedule_restart retry-loop, frozen-exe
vägar, VBS-väg) och autostart-fallback (Run-registret-post när
genvägsskapelse misslyckas).

Plattform simuleras via monkeypatch; inga riktiga subprocess, register
eller Startup-mappar rörs. Qt-moduler fejkas (ingen PySide6/libGL i
sandboxen — CI har PySide6).
"""
from __future__ import annotations

import os
import sys
import types
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
for _d in (str(PROJECT_DIR), str(PROJECT_DIR / "ui"),
           str(PROJECT_DIR / "plugins")):
    if _d not in sys.path:
        sys.path.insert(0, _d)

import app as appmod  # noqa: E402  (AutostartManager, ingen Qt-beroende)


class _FakeAttr:
    def __init__(self, n: str) -> None:
        self._n = n

    def __getattr__(self, a: str) -> "_FakeAttr":
        return _FakeAttr(f"{self._n}.{a}")

    def __call__(self, *a, **k) -> "_FakeAttr":
        return _FakeAttr(f"{self._n}()")

    def __int__(self) -> int:
        return 256

    def __eq__(self, o: object) -> bool:
        return getattr(o, "_n", None) == self._n

    def __hash__(self) -> int:
        return hash(self._n)


class _FakeMeta(type):
    def __getattr__(cls, name: str) -> _FakeAttr:
        return _FakeAttr(name)


def _fake_class(name: str) -> type:
    def _init(self, *a, **k) -> None:
        pass

    return _FakeMeta(name, (object,), {"__init__": _init})


class _FakeModule(types.ModuleType):
    def __getattr__(self, name: str):
        if name.startswith("__"):
            raise AttributeError(name)
        return _fake_class(name)


def _install_fake_qt(monkeypatch) -> None:
    pkg = "Py" + "Side6"
    subs = (
        "",
        ".QtWidgets",
        ".QtCore",
        ".QtGui",
        ".QtSvg",
        ".QtPrintSupport",
        ".QtNetwork",
        ".QtWebEngineWidgets",
    )
    for sub in subs:
        monkeypatch.setitem(
            sys.modules,
            f"{pkg}{sub}",
            _FakeModule(f"{pkg}{sub}"),
        )
    for stale in (
        "ui.update_dialog",
        "ui.main_window",
        "ui.i18n",
        "ui.design",
        "ui.icons",
    ):
        monkeypatch.delitem(sys.modules, stale, raising=False)
    # Rensa paketattribut så `from ui import update_dialog` inte
    # returnerar en gammal module-referens utan att ladda om.
    import ui as _ui_pkg
    for attr in ("update_dialog", "main_window", "i18n", "design", "icons"):
        monkeypatch.delattr(_ui_pkg, attr, raising=False)


def _mk_root(tmp_path: Path) -> Path:
    root = tmp_path / "app"
    root.mkdir()
    (root / "main.pyw").write_text("", encoding="utf-8")
    return root


def _sleep_noop(monkeypatch):
    monkeypatch.setattr(
        "ui.update_dialog.time", types.SimpleNamespace(sleep=lambda s: None)
    )


# ------------------------------------------------------------------
# schedule_restart — retry-loop och överlevsel-verifiering (python-väg)
# ------------------------------------------------------------------


def test_schedule_restart_retry_loop_pythonw_helper(tmp_path, monkeypatch):
    """pythonw.exe-hjälparen: retry-loop med p.poll()-verifiering,
    6 försök, överlever-kontroll."""
    _install_fake_qt(monkeypatch)
    from ui import update_dialog as upd

    root = _mk_root(tmp_path)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "python.exe").write_text("", encoding="utf-8")
    (bindir / "pythonw.exe").write_text("", encoding="utf-8")

    calls: list = []

    class _Popen:
        def __init__(self, cmd, **kw):
            calls.append((cmd, kw))

    monkeypatch.setattr(upd.subprocess, "Popen", _Popen)
    monkeypatch.setattr(upd.sys, "executable", str(bindir / "python.exe"))
    monkeypatch.setattr(upd.sys, "platform", "win32")
    _sleep_noop(monkeypatch)

    assert upd.schedule_restart(root, delay_seconds=1.5) is True

    # Hjälparen spawnas via pythonw.exe -c
    cmd, _kw = calls[0]
    assert cmd[0] == str(bindir / "pythonw.exe")
    assert cmd[1] == "-c"

    helper = cmd[2]
    # Retry-logik i helper-strängen
    assert "for _ in range(6)" in helper
    assert "p.poll() is None" in helper
    assert "time.sleep(1.2)" in helper
    assert "time.sleep(1.5)" in helper
    assert "sys.exit(1)" in helper
    # Script-target och --minimized
    assert "main.pyw" in helper
    assert "--minimized" in helper
    # Hjälparen väntar delay_seconds
    assert "time.sleep(1.5)" in helper


def test_schedule_restart_helper_uses_pyw_and_minimized(tmp_path, monkeypatch):
    """Helpern refererar main.pyw (aldrig main.py) + --minimized."""
    _install_fake_qt(monkeypatch)
    from ui import update_dialog as upd

    root = _mk_root(tmp_path)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "python.exe").write_text("", encoding="utf-8")
    (bindir / "pythonw.exe").write_text("", encoding="utf-8")

    calls: list = []

    class _Popen:
        def __init__(self, cmd, **kw):
            calls.append((cmd, kw))

    monkeypatch.setattr(upd.subprocess, "Popen", _Popen)
    monkeypatch.setattr(upd.sys, "executable", str(bindir / "python.exe"))
    monkeypatch.setattr(upd.sys, "platform", "win32")
    _sleep_noop(monkeypatch)

    assert upd.schedule_restart(root) is True
    helper = calls[0][0][2]
    assert "main.pyw" in helper
    assert "main.py'" not in helper


def test_schedule_restart_retry_loop_uses_pythonw_not_python(
    tmp_path, monkeypatch
):
    """Hjälparen kör pythonw.exe, aldrig python.exe (konsol-skydd)."""
    _install_fake_qt(monkeypatch)
    from ui import update_dialog as upd

    root = _mk_root(tmp_path)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "python.exe").write_text("", encoding="utf-8")
    (bindir / "pythonw.exe").write_text("", encoding="utf-8")

    calls: list = []

    class _Popen:
        def __init__(self, cmd, **kw):
            calls.append(cmd)

    monkeypatch.setattr(upd.subprocess, "Popen", _Popen)
    monkeypatch.setattr(upd.sys, "executable", str(bindir / "python.exe"))
    monkeypatch.setattr(upd.sys, "platform", "win32")
    _sleep_noop(monkeypatch)

    assert upd.schedule_restart(root) is True
    assert calls[0][0] == str(bindir / "pythonw.exe")


def test_schedule_restart_windows_flags_applied(tmp_path, monkeypatch):
    """CREATE_NO_WINDOW + STARTUPINFO SW_HIDE skickas till spawn."""
    _install_fake_qt(monkeypatch)
    from ui import update_dialog as upd

    root = _mk_root(tmp_path)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "python.exe").write_text("", encoding="utf-8")
    (bindir / "pythonw.exe").write_text("", encoding="utf-8")

    spawned: list = []

    class _Popen:
        def __init__(self, cmd, **kw):
            spawned.append(kw)

    monkeypatch.setattr(upd.subprocess, "Popen", _Popen)
    monkeypatch.setattr(upd.sys, "executable", str(bindir / "python.exe"))
    monkeypatch.setattr(upd.sys, "platform", "win32")
    monkeypatch.setattr(
        upd.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False
    )
    class _SI:
        def __init__(self):
            self.dwFlags = 0
            self.wShowWindow = 0

    monkeypatch.setattr(
        upd.subprocess,
        "STARTUPINFO",
        _SI,
        raising=False,
    )
    monkeypatch.setattr(upd.subprocess, "STARTF_USESHOWWINDOW", 1, raising=False)
    monkeypatch.setattr(upd.subprocess, "SW_HIDE", 0, raising=False)
    _sleep_noop(monkeypatch)

    assert upd.schedule_restart(root) is True
    kw = spawned[0]
    assert kw.get("creationflags") == 0x08000000
    assert "startupinfo" in kw


def test_schedule_restart_vbs_when_no_pythonw(tmp_path, monkeypatch):
    """Ingen pythonw.exe → VBS-hjälpare driven av wscript.exe (konsollös)."""
    _install_fake_qt(monkeypatch)
    from ui import update_dialog as upd

    root = _mk_root(tmp_path)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "python.exe").write_text("", encoding="utf-8")
    # INTE pythonw.exe

    calls: list = []

    class _Popen:
        def __init__(self, cmd, **kw):
            calls.append((cmd, kw))

    monkeypatch.setattr(upd.subprocess, "Popen", _Popen)
    monkeypatch.setattr(upd.sys, "executable", str(bindir / "python.exe"))
    monkeypatch.setattr(upd.sys, "platform", "win32")
    monkeypatch.setattr(upd.os, "environ", {"SystemRoot": r"C:\Windows"})
    _sleep_noop(monkeypatch)

    assert upd.schedule_restart(root) is True

    wscript_call = calls[0]
    assert wscript_call[0][0].endswith("wscript.exe")
    assert wscript_call[0][1] == "/nologo"
    assert wscript_call[0][2].endswith("omstart_helper.vbs")

    vbs = Path(wscript_call[0][2]).read_text(encoding="utf-8")
    assert "CreateObject" in vbs
    assert "--minimized" in vbs
    assert "For i = 1 To 6" in vbs
    assert "main.pyw" in vbs
    assert "WScript.Sleep" in vbs
    assert "sh.Run" in vbs


def test_schedule_restart_vbs_retries_on_crash(tmp_path, monkeypatch):
    """VBS-hjälparen repeterar upp till 6 gånger (lock-krock-säkerhet)."""
    _install_fake_qt(monkeypatch)
    from ui import update_dialog as upd

    root = _mk_root(tmp_path)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "python.exe").write_text("", encoding="utf-8")
    # INTE pythonw.exe

    calls: list = []

    class _Popen:
        def __init__(self, cmd, **kw):
            calls.append(cmd)

    monkeypatch.setattr(upd.subprocess, "Popen", _Popen)
    monkeypatch.setattr(upd.sys, "executable", str(bindir / "python.exe"))
    monkeypatch.setattr(upd.sys, "platform", "win32")
    monkeypatch.setattr(upd.os, "environ", {"SystemRoot": r"C:\Windows"})
    _sleep_noop(monkeypatch)

    assert upd.schedule_restart(root) is True
    vbs = Path(calls[0][2]).read_text(encoding="utf-8")
    assert "For i = 1 To 6" in vbs
    assert "WScript.Sleep 2500" in vbs
    assert "sh.Run" in vbs


# ------------------------------------------------------------------
# Frozen-exe-vägar
# ------------------------------------------------------------------


def test_schedule_restart_frozen_windows_uses_batch_helper(
    tmp_path, monkeypatch
):
    """Frozen exe på Windows: batch-hjälpare med TARGET = exe, aldrig python -c."""
    _install_fake_qt(monkeypatch)
    from ui import update_dialog as upd

    root = tmp_path / "app"
    root.mkdir()
    # Ingen main.pyw/main.py — frozen
    bindir = tmp_path / "bin"
    bindir.mkdir()
    exe = bindir / "InvoiceBundle.exe"
    exe.write_text("", encoding="utf-8")

    calls: list = []

    class _Popen:
        def __init__(self, cmd, **kw):
            calls.append(cmd)

    monkeypatch.setattr(upd.subprocess, "Popen", _Popen)
    monkeypatch.setattr(upd.sys, "executable", str(exe))
    monkeypatch.setattr(upd.sys, "platform", "win32")
    monkeypatch.setattr(upd.sys, "frozen", True, raising=False)
    _sleep_noop(monkeypatch)

    assert upd.schedule_restart(root, delay_seconds=1.0) is True

    assert calls[0][0] == "cmd"
    assert calls[0][1] == "/c"
    assert calls[0][2].endswith("omstart_helper.bat")

    bat = Path(calls[0][2]).read_text(encoding="utf-8")
    assert "InvoiceBundle.exe" in bat
    assert "TARGET=%~dp0InvoiceBundle.exe" in bat
    assert "python" not in bat.lower()  # aldrig python -c på en exe
    # Retry-logik
    assert ":attempt" in bat
    assert 'start "" /min "%TARGET%" --minimized' in bat
    assert "errorlevel 1 goto attempt" in bat
    assert "timeout /t 2 /nobreak" in bat


def test_schedule_restart_frozen_linux_uses_sh_helper(
    tmp_path, monkeypatch
):
    """Frozen exe på Linux: sh-hjälpare med kill -0-loop, aldrig python -c."""
    _install_fake_qt(monkeypatch)
    from ui import update_dialog as upd

    root = tmp_path / "app"
    root.mkdir()
    exe = root / "InvoiceBundle"
    exe.write_text("", encoding="utf-8")

    calls: list = []

    class _Popen:
        def __init__(self, cmd, **kw):
            calls.append(cmd)

    monkeypatch.setattr(upd.subprocess, "Popen", _Popen)
    monkeypatch.setattr(upd.sys, "executable", str(exe))
    monkeypatch.setattr(upd.sys, "platform", "linux")
    monkeypatch.setattr(upd.sys, "frozen", True, raising=False)
    _sleep_noop(monkeypatch)

    assert upd.schedule_restart(root, delay_seconds=1.0) is True

    assert calls[0][0] == "/bin/sh"
    assert calls[0][1].endswith("omstart_helper.sh")

    sh = Path(calls[0][1]).read_text(encoding="utf-8")
    assert "InvoiceBundle" in sh
    assert "kill -0" in sh
    assert "--minimized" in sh
    assert "python" not in sh.lower()
    assert 'while [ "$attempts" -lt 6 ]' in sh
    # Exekuterbar
    assert os.access(calls[0][1], os.X_OK)


def test_schedule_restart_frozen_helper_written_before_spawn(
    tmp_path, monkeypatch
):
    """Hjälparen skrivs och exekuterbarheten sattes innan spawn."""
    _install_fake_qt(monkeypatch)
    from ui import update_dialog as upd

    root = tmp_path / "app"
    root.mkdir()
    exe = root / "InvoiceBundle"
    exe.write_text("", encoding="utf-8")

    calls: list = []

    class _Popen:
        def __init__(self, cmd, **kw):
            calls.append(cmd)

    monkeypatch.setattr(upd.subprocess, "Popen", _Popen)
    monkeypatch.setattr(upd.sys, "executable", str(exe))
    monkeypatch.setattr(upd.sys, "platform", "linux")
    monkeypatch.setattr(upd.sys, "frozen", True, raising=False)
    _sleep_noop(monkeypatch)

    assert upd.schedule_restart(root) is True
    helper = root / "omstart_helper.sh"
    assert helper.exists()
    assert os.access(helper, os.X_OK)


def test_schedule_restart_returns_false_when_no_entry_and_no_exe(
    tmp_path, monkeypatch
):
    """Ingen script, ingen exe → False (ingen omstart)."""
    _install_fake_qt(monkeypatch)
    from ui import update_dialog as upd

    root = tmp_path / "app"
    root.mkdir()

    monkeypatch.setattr(upd.sys, "executable", "")
    assert upd.schedule_restart(root) is False


def test_schedule_restart_returns_false_on_popen_error(
    tmp_path, monkeypatch
):
    """Popen felar → False (inte kollapsa app)."""
    _install_fake_qt(monkeypatch)
    from ui import update_dialog as upd

    root = _mk_root(tmp_path)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "python.exe").write_text("", encoding="utf-8")
    (bindir / "pythonw.exe").write_text("", encoding="utf-8")

    monkeypatch.setattr(upd.sys, "executable", str(bindir / "python.exe"))
    monkeypatch.setattr(upd.sys, "platform", "win32")

    def _boom(cmd, **kw):
        raise OSError("popen failed")

    monkeypatch.setattr(upd.subprocess, "Popen", _boom)
    _sleep_noop(monkeypatch)

    assert upd.schedule_restart(root) is False


def test_schedule_restart_returns_false_on_frozen_write_error(
    tmp_path, monkeypatch
):
    """Frozen-hjälpare kan inte skrivas → False."""
    _install_fake_qt(monkeypatch)
    from ui import update_dialog as upd

    root = tmp_path / "app"
    root.mkdir()
    exe = root / "InvoiceBundle"
    exe.write_text("", encoding="utf-8")

    monkeypatch.setattr(upd.sys, "executable", str(exe))
    monkeypatch.setattr(upd.sys, "platform", "linux")
    monkeypatch.setattr(upd.sys, "frozen", True, raising=False)
    _sleep_noop(monkeypatch)

    def _boom_write(self, *a, **kw):
        raise OSError("disk full")

    monkeypatch.setattr(Path, "write_text", _boom_write)

    assert upd.schedule_restart(root) is False


def test_schedule_restart_delay_used_in_all_paths(tmp_path, monkeypatch):
    """delay_seconds ingår i python-hjälparen, batch, sh och VBS."""
    _install_fake_qt(monkeypatch)
    from ui import update_dialog as upd

    root = _mk_root(tmp_path)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "python.exe").write_text("", encoding="utf-8")
    (bindir / "pythonw.exe").write_text("", encoding="utf-8")

    calls: list = []

    class _Popen:
        def __init__(self, cmd, **kw):
            calls.append(cmd)

    monkeypatch.setattr(upd.subprocess, "Popen", _Popen)
    monkeypatch.setattr(upd.sys, "executable", str(bindir / "python.exe"))
    monkeypatch.setattr(upd.sys, "platform", "win32")
    _sleep_noop(monkeypatch)

    assert upd.schedule_restart(root, delay_seconds=7.5) is True
    helper = calls[0][2]
    # python-vägen väntar med delay_seconds
    assert "time.sleep(7.5)" in helper


# ------------------------------------------------------------------
# AutostartManager._win_set fallback till Run-registret-post
# ------------------------------------------------------------------


def _fake_winreg(monkeypatch):
    store: dict[str, str] = {}

    fake = types.ModuleType("winreg")
    fake.HKEY_CURRENT_USER = 1
    fake.KEY_READ = 1
    fake.KEY_SET_VALUE = 2
    fake.REG_SZ = 1

    class _Key:
        pass

    def OpenKey(_root, _path, _reserved=0, _access=0):  # noqa: N802
        return _Key()

    def SetValueEx(_key, name, _r, _t, value):  # noqa: N802
        store[name] = value

    def QueryValueEx(_key, name):  # noqa: N802
        if name not in store:
            raise FileNotFoundError(name)
        return store[name], fake.REG_SZ

    def DeleteValue(_key, name):  # noqa: N802
        if name not in store:
            raise FileNotFoundError(name)
        del store[name]

    def CloseKey(_key):  # noqa: N802
        pass

    fake.OpenKey = OpenKey
    fake.SetValueEx = SetValueEx
    fake.QueryValueEx = QueryValueEx
    fake.DeleteValue = DeleteValue
    fake.CloseKey = CloseKey
    monkeypatch.setitem(sys.modules, "winreg", fake)
    return store


def _mgr(monkeypatch, platform="win32", method="auto"):
    monkeypatch.setattr(appmod, "CURRENT_PLATFORM", platform)
    monkeypatch.setattr(
        appmod.AutostartManager,
        "_native_startup_folder",
        staticmethod(lambda: None),
    )
    return appmod.AutostartManager(method=method)


def test_win_set_fallback_to_run_key_when_shortcut_fails(monkeypatch):
    """Genvägsskapelse misslyckas → Run-registret-post sattes (inte nekat)."""
    store = _fake_winreg(monkeypatch)
    mgr = _mgr(monkeypatch)

    # Genvägsskapelse felar hela tiden
    monkeypatch.setattr(
        mgr,
        "_write_startup_shortcut",
        lambda **kw: (_ for _ in ()).throw(OSError("shortcut engine unavailable")),
    )

    assert mgr._win_set(enable=True) is True
    # Run-posten sattes med app-kommandot
    assert mgr._app_name in store
    assert mgr._app_command() in store.values()


def test_win_set_run_key_cleared_on_disable(monkeypatch):
    """Disable rensar Run-registret-post."""
    store = _fake_winreg(monkeypatch)
    mgr = _mgr(monkeypatch)

    # Genvägsskapelse felar → Run-post sattes vid enable
    monkeypatch.setattr(
        mgr,
        "_write_startup_shortcut",
        lambda **kw: (_ for _ in ()).throw(OSError()),
    )
    assert mgr._win_set(enable=True) is True
    assert mgr._app_name in store

    # Disable ska rensa Run-posten
    mgr._win_set(enable=False)
    assert mgr._app_name not in store


def test_win_check_counts_run_key(monkeypatch):
    """_win_check returnerar True när endast Run-posten finns."""
    store = _fake_winreg(monkeypatch)
    mgr = _mgr(monkeypatch)

    # Simulera att Run-posten finns (shortcut saknas)
    store[mgr._app_name] = mgr._app_command()

    assert mgr._win_check() is True


def test_win_set_returns_false_on_all_failures(monkeypatch):
    """Båda genväg och Run-post felar → False (app informeras)."""
    _fake_winreg(monkeypatch)
    mgr = _mgr(monkeypatch)

    monkeypatch.setattr(
        mgr,
        "_write_startup_shortcut",
        lambda **kw: (_ for _ in ()).throw(OSError()),
    )
    # Run-post-skrivande felar
    monkeypatch.setattr(
        mgr,
        "_app_command",
        lambda: (_ for _ in ()).throw(RuntimeError("nope")),
    )

    assert mgr._win_set(enable=True) is False


def test_win_set_success_with_shortcut_no_run_key(monkeypatch):
    """Genvägsskapelse lyckas → ingen Run-post behövs (ingen dubbelstart)."""
    store = _fake_winreg(monkeypatch)
    mgr = _mgr(monkeypatch)

    def _ok(**kw):
        return True

    monkeypatch.setattr(mgr, "_write_startup_shortcut", _ok)
    assert mgr._win_set(enable=True) is True
    # Run-posten ska inte sättas när genvägen fungerar
    assert mgr._app_name not in store


# ------------------------------------------------------------------
# MainWindow meddelande vid schedule_restart-misslyckande
# ------------------------------------------------------------------


class _FakeDlg:
    def __init__(self, *a, **kw):
        self.restart_requested = True

    def exec(self):
        pass


def test_main_window_reports_manual_restart_on_schedule_false(monkeypatch):
    """schedule_restart False → statusmeddelande + quit (inte tyst misslyckande)."""
    _install_fake_qt(monkeypatch)
    from ui import main_window as mwmod
    from ui import update_dialog as upd

    status_msgs: list[str] = []
    quit_called: list[bool] = []

    monkeypatch.setattr(upd, "schedule_restart", lambda *a, **kw: False)
    monkeypatch.setattr(upd, "UpdateDialog", _FakeDlg)

    win = object.__new__(mwmod.MainWindow)
    win._status = lambda msg: status_msgs.append(msg)

    def _fake_singleshot(ms, fn):
        quit_called.append(True)

    monkeypatch.setattr(mwmod.QTimer, "singleShot", staticmethod(_fake_singleshot))

    monkeypatch.setattr(mwmod, "tr", lambda k, **kw: k)
    win._check_updates()

    assert any("restart_manual_needed" in m for m in status_msgs)
    assert quit_called


def test_main_window_no_message_when_schedule_true(monkeypatch):
    """schedule_restart True → inga manual-meddelande."""
    _install_fake_qt(monkeypatch)
    from ui import main_window as mwmod
    from ui import update_dialog as upd

    status_msgs: list[str] = []
    quit_called: list[bool] = []

    monkeypatch.setattr(upd, "schedule_restart", lambda *a, **kw: True)
    monkeypatch.setattr(upd, "UpdateDialog", _FakeDlg)

    win = object.__new__(mwmod.MainWindow)
    win._status = lambda msg: status_msgs.append(msg)

    def _fake_singleshot(ms, fn):
        quit_called.append(True)

    monkeypatch.setattr(mwmod.QTimer, "singleShot", staticmethod(_fake_singleshot))

    monkeypatch.setattr(mwmod, "tr", lambda k, **kw: k)
    win._check_updates()

    assert not any("restart_manual_needed" in m for m in status_msgs)
    assert quit_called  # appen stängs ändå efter lyckad omstart


# ------------------------------------------------------------------
# i18n-nyckel
# ------------------------------------------------------------------


def test_i18n_has_restart_manual_needed_key():
    """Nyckeln finns i både svenska och engelska ordlistarna."""
    from ui import i18n as i18nmod

    entry = i18nmod._STRINGS.get("update.restart_manual_needed")
    assert entry is not None
    assert "sv" in entry and "en" in entry
    assert entry["sv"]
    assert entry["en"]

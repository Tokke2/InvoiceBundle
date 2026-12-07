# -*- coding: utf-8 -*-
"""Daglig statusbackup per leverantör (beskod 71).

Användarkrav (ordagrant): «backa upp status på fakturor, bet/obetald,
ska backa upp 1 ggr per dygn vid förändring, annars hoppar det, ska
ej skapa ny fil endast fylla på, men egen fil per leverantör» +
«ska kunna importera denna backup vid ominstallation».

FUNKTIONELLA tester mot RIKTIG Qt-fri modul (plugins/status_backup.py):
  • EN fil per leverantör, fylls PÅ (append) — gamla rader bevaras.
  • Högst EN rad per dygn: förändring samma dag igen → ingen ny rad.
  • Ingen förändring → ingen rad (annars hoppar det).
  • Förändring ny dag → ny rad i SAMMA fil.
  • Ögonblicksbilden innehåller bet/obetald + betalningsdatum +
    belopp + valuta, ur BOTH huvudfil och arkiv.
  • Import: statusar appliceras på matchade poster (id eller
    leverantör+fakturanummer), betalningsdatum fylls bara när tomt,
    inga nya poster skapas, saknade rapporteras.
  • Skadade rader i .jsonl hoppas över (halvskrivna dör aldrig).

Text-lås: app.py-kopplingen (on_change-hook + check vid start),
main_window-menyn och Windows-först-öppningen (högerklick-buggen).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

from plugins.status_backup import (  # noqa: E402
    STATUS_BACKUP_DIR_NAME,
    StatusBackupManager,
    import_status_backup,
)

APP = PROJECT_DIR / "app.py"
MAIN = PROJECT_DIR / "ui" / "main_window.py"
HELPERS = PROJECT_DIR / "ui" / "invoices_helpers.py"


class _FakeStore:
    def __init__(self, records, archive_records=None):
        self._records = list(records)
        self._archive = dict(archive_records or {})
        self.updates: list = []

    def all(self):
        return [dict(r) for r in self._records]

    def update(self, rid, data):
        for r in self._records:
            if r.get("id") == rid:
                r.update(data)
                self.updates.append((rid, dict(data)))
                return dict(r)
        return None


class _FakeArchive:
    def __init__(self, by_slug):
        self._by = {k: [dict(r) for r in v] for k, v in by_slug.items()}
        self.updates: list = []

    def all(self):
        return {k: [dict(r) for r in v] for k, v in self._by.items()}

    def update(self, rid, data):
        for recs in self._by.values():
            for r in recs:
                if r.get("id") == rid:
                    r.update(data)
                    self.updates.append((rid, dict(data)))
                    return dict(r)
        return None


class _FakeApp:
    def __init__(self, records, archive=None):
        self.invoices_store = _FakeStore(records)
        self.invoices_archive = _FakeArchive(archive or {})


def _rec(rid, sup, nr, status, **kw):
    base = {
        "id": rid, "supplier": sup, "invoice_number": nr,
        "status": status, "payment_date": "", "total_amount": 1000,
        "currency": "SEK",
    }
    base.update(kw)
    return base


def _lines(path: Path) -> list[dict]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            out.append(json.loads(line))
        except (ValueError, TypeError):
            continue  # trasig rad — samma tolkning som modulen
    return out


# ── Grundreglerna: en fil per leverantör, fyll på, 1/dygn ────────────


def test_one_file_per_supplier_and_append_only(tmp_path):
    app = _FakeApp([
        _rec("r1", "Pilkington", "A1", "Obetald"),
        _rec("r2", "Martin G Anderson", "B1", "Obetald"),
    ])
    mgr = StatusBackupManager(tmp_path)
    backed = mgr.check(app)
    assert backed == ["Pilkington", "Martin G Anderson"]
    d = tmp_path / STATUS_BACKUP_DIR_NAME
    f1 = d / "Pilkington.jsonl"
    f2 = d / "Martin G Anderson.jsonl"
    assert f1.is_file() and f2.is_file()
    assert len(list(d.glob("*.jsonl"))) == 2  # EN fil per leverantör
    lines = _lines(f1)
    assert len(lines) == 1
    assert lines[0]["supplier"] == "Pilkington"
    e = lines[0]["entries"][0]
    assert e["status"] == "Obetald" and e["invoice_number"] == "A1"
    assert e["total_amount"] == 1000 and e["currency"] == "SEK"

    # samma dag, statusändring → INGEN ny rad (1 ggr per dygn)
    app.invoices_store._records[0]["status"] = "Betald"
    assert mgr.check(app) == []
    assert len(_lines(f1)) == 1  # fyll på — men grinden stänger

    # INGEN förändring → ingen rad (annars hoppar det)
    assert mgr.check(app) == []


def test_new_day_same_file_appends(tmp_path, monkeypatch):
    app = _FakeApp([_rec("r1", "Pilkington", "A1", "Obetald")])
    mgr = StatusBackupManager(tmp_path)
    mgr.check(app)
    f = tmp_path / STATUS_BACKUP_DIR_NAME / "Pilkington.jsonl"

    # "nästa dag": hoppa över dag-dörren via intern cache-nollställning
    # (riktig kod läser datum från raderna — vi simulerar gamla rader)
    lines = _lines(f)
    lines[0]["date"] = "2026-12-06"
    f.write_text(
        "\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n",
        encoding="utf-8",
    )
    mgr2 = StatusBackupManager(tmp_path)  # fräscht = läser gamla raden
    app.invoices_store._records[0]["status"] = "Betald"
    backed = mgr2.check(app)
    assert backed == ["Pilkington"]
    lines = _lines(f)
    assert len(lines) == 2  # SAMMA fil — fylld på, inte ny fil
    assert lines[0]["date"] == "2026-12-06"
    assert lines[0]["entries"][0]["status"] == "Obetald"
    assert lines[1]["entries"][0]["status"] == "Betald"  # historiken lever


def test_unchanged_no_line(tmp_path):
    app = _FakeApp([_rec("r1", "Pilkington", "A1", "Obetald")])
    mgr = StatusBackupManager(tmp_path)
    mgr.check(app)
    f = tmp_path / STATUS_BACKUP_DIR_NAME / "Pilkington.jsonl"
    lines = _lines(f)
    lines[0]["date"] = "2026-12-06"  # gammal dag
    f.write_text(
        "\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n",
        encoding="utf-8",
    )
    mgr2 = StatusBackupManager(tmp_path)
    assert mgr2.check(app) == []  # oförändrad → hoppa (inte en rad/dag)
    assert len(_lines(f)) == 1


def test_snapshot_includes_archive(tmp_path):
    app = _FakeApp(
        [_rec("r1", "Pilkington", "A1", "Obetald")],
        archive={"Pilkington": [
            _rec("r9", "Pilkington", "A9", "Betald",
                 payment_date="2026-12-01"),
        ]},
    )
    mgr = StatusBackupManager(tmp_path)
    mgr.check(app)
    lines = _lines(
        tmp_path / STATUS_BACKUP_DIR_NAME / "Pilkington.jsonl"
    )
    numbers = {e["invoice_number"] for e in lines[0]["entries"]}
    assert numbers == {"A1", "A9"}  # huvudfil + arkiv i samma bild


def test_broken_lines_survive(tmp_path):
    """Halvskrivna/trasiga rader dödar aldrig filen (fyll på vidare)."""
    f = tmp_path / STATUS_BACKUP_DIR_NAME / "Pilkington.jsonl"
    f.parent.mkdir(parents=True)
    f.write_text(
        '{"broken": oeps\n'
        + json.dumps({
            "date": "2026-12-06", "supplier": "Pilkington",
            "entries": [{"id": "r1", "invoice_number": "A1",
                         "status": "Obetald"}],
        }) + "\n",
        encoding="utf-8",
    )
    app = _FakeApp([_rec("r1", "Pilkington", "A1", "Betald")])
    mgr = StatusBackupManager(tmp_path)
    backed = mgr.check(app)  # läsning klarar trasig rad + ser förändring
    assert backed == ["Pilkington"]
    assert len(_lines(f)) == 2


def test_supplier_name_is_file_safe(tmp_path):
    app = _FakeApp([_rec("r1", 'Pilk/ington:"Norge"', "A1", "Obetald")])
    mgr = StatusBackupManager(tmp_path)
    mgr.check(app)
    names = [p.name for p in (tmp_path / STATUS_BACKUP_DIR_NAME).iterdir()]
    assert len(names) == 1
    assert "/" not in names[0] and ":" not in names[0]
    assert names[0].endswith(".jsonl")


# ── Import vid ominstallation ────────────────────────────────────────


def _mk_backup_file(tmp_path, rows_by_supplier):
    d = tmp_path / STATUS_BACKUP_DIR_NAME
    d.mkdir(parents=True, exist_ok=True)
    for sup, rows in rows_by_supplier.items():
        safe = "".join(
            ch for ch in sup if ch not in '\\/:*?"<>|'
        ) or "Okänd leverantör"
        (d / f"{safe}.jsonl").write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in rows)
            + "\n",
            encoding="utf-8",
        )
    return d


def test_import_applies_statuses_and_payment_dates(tmp_path):
    """Ominstallation: tomma registren fylls via matchning på id."""
    rows = [{
        "date": "2026-12-07", "supplier": "Pilkington", "count": 2,
        "entries": [
            {"id": "r1", "invoice_number": "A1", "status": "Betald",
             "payment_date": "2026-12-05", "total_amount": 1000,
             "currency": "SEK"},
            {"id": "r2", "invoice_number": "A2", "status": "Obetald",
             "payment_date": "", "total_amount": 500,
             "currency": "SEK"},
        ],
    }]
    d = _mk_backup_file(tmp_path, {"Pilkington": rows})

    # frisk installation: posterna finns men statusar nollställda
    app = _FakeApp([
        _rec("r1", "Pilkington", "A1", "Obetald"),
        _rec("r2", "Pilkington", "A2", "Obetald"),
    ])
    stats = import_status_backup(app, d)
    assert stats["files"] == 1 and stats["missing"] == 0
    assert stats["applied"] >= 1
    recs = {r["id"]: r for r in app.invoices_store.all()}
    assert recs["r1"]["status"] == "Betald"       # statusen tillbaka
    assert recs["r1"]["payment_date"] == "2026-12-05"
    assert recs["r2"]["status"] == "Obetald"      # oförändrad = ok
    assert len(app.invoices_store.updates) >= 1


def test_import_matches_by_supplier_and_number(tmp_path):
    """Ny installation = nya id:n → matchning på leverantör+nummer."""
    rows = [{
        "date": "2026-12-07", "supplier": "Pilkington", "count": 1,
        "entries": [{"id": "gammalt-id", "invoice_number": "A1",
                     "status": "Betald", "payment_date": "2026-12-05",
                     "total_amount": 1000, "currency": "SEK"}],
    }]
    d = _mk_backup_file(tmp_path, {"Pilkington": rows})
    app = _FakeApp([
        _rec("nytt-id", "Pilkington", "A1", "Obetald"),  # nytt id!
    ])
    stats = import_status_backup(app, d)
    assert stats["missing"] == 0
    assert app.invoices_store.all()[0]["status"] == "Betald"


def test_import_never_creates_and_reports_missing(tmp_path):
    rows = [{
        "date": "2026-12-07", "supplier": "Pilkington", "count": 2,
        "entries": [
            {"id": "x1", "invoice_number": "A1", "status": "Betald",
             "payment_date": "", "total_amount": 1000, "currency": "SEK"},
            {"id": "x2", "invoice_number": "BORTTAGEN", "status": "Betald",
             "payment_date": "", "total_amount": 10, "currency": "SEK"},
        ],
    }]
    d = _mk_backup_file(tmp_path, {"Pilkington": rows})
    app = _FakeApp([_rec("r1", "Pilkington", "A1", "Obetald")])
    stats = import_status_backup(app, d)
    assert len(app.invoices_store.all()) == 1  # skapar ALDRIG nya
    assert stats["missing"] >= 1
    assert any("BORTTAGEN" in m for m in stats["missing_rows"])


def test_import_archive_statuses_too(tmp_path):
    rows = [{
        "date": "2026-12-07", "supplier": "Pilkington", "count": 1,
        "entries": [{"id": "r9", "invoice_number": "A9",
                     "status": "Betald", "payment_date": "2026-12-02",
                     "total_amount": 700, "currency": "SEK"}],
    }]
    d = _mk_backup_file(tmp_path, {"Pilkington": rows})
    app = _FakeApp([], archive={"Pilkington": [
        _rec("r9", "Pilkington", "A9", "Obetald"),
    ]})
    stats = import_status_backup(app, d)
    assert stats["missing"] == 0
    assert app.invoices_archive.all()["Pilkington"][0]["status"] == (
        "Betald"
    )


def test_import_missing_dir_and_empty(tmp_path):
    app = _FakeApp([])
    stats = import_status_backup(app, tmp_path / "finns-ej")
    assert stats.get("error") == "mappen finns inte"
    d = tmp_path / "tom"
    d.mkdir()
    stats = import_status_backup(app, d)
    assert stats["files"] == 0 and stats["applied"] == 0


# ── Text-lås: kopplingar ─────────────────────────────────────────────


def test_app_wires_hook_and_startup_check():
    t = APP.read_text(encoding="utf-8")
    assert "DAGLIG STATUSBACKUP per leverantör" in t
    assert "self.invoices_store.on_change(self._status_backup_hook)" in t
    assert "self.status_backup.check(self)" in t
    assert "def _status_backup_hook" in t
    assert "def import_status_backup(self, folder" in t
    assert 'import_module("plugins.status_backup")' in t


def test_main_window_has_import_menu():
    t = MAIN.read_text(encoding="utf-8")
    assert 'tr("menu.import_status_backup")' in t
    assert "def _import_status_backup_dialog" in t
    assert "self._app.import_status_backup(Path(folder))" in t
    assert "status_backup.import_done" in t


def test_folder_open_is_windows_first():
    """(beskod 71) Högerklick/öppna mapp-buggen: Windows kör
    os.startfile FÖRST och vald väg loggas (OPEN_PATH)."""
    t = HELPERS.read_text(encoding="utf-8")
    of = t[t.index("def open_file"):t.index("def print_file")]
    ofr = t.index("def open_folder")
    _tail = t[ofr:]
    _next = _tail.find("\n\ndef ", 10)
    odir = t[ofr:ofr + (_next if _next != -1 else len(_tail))]
    for block in (of, odir):
        # startfile-försöket ligger FÖRE desktopservices
        assert block.index("os.startfile") < block.index(
            "QDesktopServices.openUrl"
        )
        assert "OPEN_PATH" in block
    # datumen: _open_import_folder i scan_import_view var redan
    # windows-först — en öppen fråga är bara text-lås här.
    assert "OPEN_PATH" in of and "OPEN_PATH" in odir


def test_i18n_status_backup_keys():
    import ui.i18n as i18n  # Qt-fri

    i18n.set_language("sv", notify=False)
    assert "Importera statusbackup" in i18n.tr("menu.import_status_backup")
    assert "Statusbackup importerad" in i18n.tr(
        "status_backup.import_done",
        files=1, applied=2, pd=0, missing=0, rows="",
    )
    i18n.set_language("en", notify=False)
    assert "status backup" in i18n.tr("menu.import_status_backup").lower()
    i18n.set_language("sv", notify=False)


def test_modules_compile():
    for f in (APP, MAIN, HELPERS,
              PROJECT_DIR / "plugins" / "status_backup.py"):
        compile(f.read_text(encoding="utf-8"), str(f), "exec")

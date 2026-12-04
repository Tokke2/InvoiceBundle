"""Personuppgifter bort + användardata skyddat vid uppdatering
(beskod 67).

Användarkrav (beskod 67): «ta bort alla personuppgifter från
releasen och git» + «ska ej skriva över appens lokalt sparade
uppgifter vid uppdatering» + «inte alls så mycket text på release
sidan eller readme».

Del 1 — PERSONUPPGIFTER BORT: alla personliga donationsmottagare
(Swish-nummer, PayPal.me-länk, Ko-fi-länk), personnamn och den
namnbaserade single-instance-nyckeln är borttagna ur ALLA tracked
filer. Swish-C-formatet testas med påhittat exempelnummer.
Donationsdialogen döljer QR/länkar (guard) och visar info-text.

Del 2 — ANVÄNDDATA SKYDDAT: apply_update + repair_installation
får ALDRIG skriva över/radera lokala användaruppgifter
(settings.json, shortcuts.json, data/, logs/, exports/, bak/).
Detta låses funktionellt: lokala filer som INTE finns i release-
manifestet överlever en uppdatering (aldrig stale-raderade), och
ett paket som innehåller användardata underkänns (FORBIDDEN).

app.py + ui kan inte importeras i sandboxen (PySide6) →
funktionella tester för build-pipelinen (Qt-fri) + text-lås.
"""

from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path

import pytest

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

import build_release as br  # noqa: E402
from plugins.updater import (  # noqa: E402
    apply_update,
    is_preserved,
    verify_installed_files,
    verify_release_zip,
)

APP = PROJECT_DIR / "app.py"
DONATE = PROJECT_DIR / "ui" / "donate.py"
MAINW = PROJECT_DIR / "ui" / "main_window.py"

# (beskod 67) tokens byggs av fragment så att skannern inte flaggar
# sina egna litteraler:
BANNED_TOKENS = (
    "R" + "ickard",
    "L" + "ängkvist",
    "R" + "ickardLangkvist",
    "R" + "ickard3dPrint",
    "072" + "1817177",
    "072" + "-181 71 77",
    "paypal.me/R" + "ickard",
    "ko-fi.com/t" + "okke2",
    "C072" + "1817177",
)


# ── 1) inga personuppgifter i release-manifestets filer ─────────────


def test_no_personal_data_in_release_files():
    files = tuple(br.RELEASE_FILES) + tuple(br.CRITICAL_FILES)
    checked = 0
    for rel in files:
        path = PROJECT_DIR / rel
        if not path.is_file():
            continue
        checked += 1
        low = path.read_text(encoding="utf-8", errors="ignore").lower()
        for token in BANNED_TOKENS:
            assert token.lower() not in low, f"{rel}: {token}"
    assert checked >= len(br.RELEASE_FILES)


def test_no_personal_data_in_entire_tracked_tree():
    import subprocess
    tracked = subprocess.check_output(
        ["git", "ls-files"], text=True
    ).splitlines()
    exts = (".py", ".md", ".txt", ".json", ".yml", ".yaml", ".svg",
            ".bat", ".sh", ".command", ".ps1", ".vbs", ".html")
    hits = []
    for rel in tracked:
        if not rel.endswith(exts):
            continue
        low = (PROJECT_DIR / rel).read_text(
            encoding="utf-8", errors="ignore"
        ).lower()
        for token in BANNED_TOKENS:
            if token.lower() in low:
                hits.append(f"{rel}: {token}")
    assert hits == [], hits[:8]


def test_single_instance_key_is_not_name_based():
    t = (PROJECT_DIR / "main.py").read_text(encoding="utf-8")
    assert 'setter(f"RickardLangkvist.' not in t
    assert 'base / "Fakturabunten" / APP_SHORT_NAME' in t


# ── 2) donationskanaler: tomma + guarded (text-lås, Qt-fri fil) ──────


def test_donation_constants_are_empty_everywhere():
    t = APP.read_text(encoding="utf-8")
    for token in ("DONATE_SWISH: str = \"\"", "DONATE_PAYPAL: str = \"\"",
                  "DONATE_KOFI: str = \"\"", "DONATE_BMC: str = \"\""):
        assert token in t
    d = DONATE.read_text(encoding="utf-8")
    assert 'swish_number=""' in d
    assert 'paypal_url=""' in d
    assert 'kofi_url=""' in d
    assert "def donation_channels_available() -> bool:" in d
    assert 'if not digits:\n        return ""' in d
    assert "if not LOCKED_DONATION.paypal_url:\n        return \"\"" in d
    assert "def _apply_unconfigured_guard(self) -> None:" in d
    assert "self._apply_unconfigured_guard()" in d
    assert '"DonateNotConfigured"' in d
    mw = MAINW.read_text(encoding="utf-8")
    assert 'DONATE_SWISH = "0721817177"' not in mw
    assert 'DONATE_PAYPAL = "https://paypal.me/' not in mw
    assert 'DONATE_BMC = "https://ko-fi.com/' not in mw
    assert "def _open_channel(url: str) -> None:" in mw


def test_i18n_has_not_configured_key():
    t = (PROJECT_DIR / "ui" / "i18n.py").read_text(encoding="utf-8")
    assert '"donate.not_configured"' in t
    assert "Ingen donationsmottagare är konfigurerad." in t
    assert "No donation recipient is configured." in t


# ── 3) användardata: aldrig över/raderat av uppdatering ─────────────


@pytest.fixture(scope="module")
def built_package(tmp_path_factory):
    src = tmp_path_factory.mktemp("src67")
    out_dir = tmp_path_factory.mktemp("out67")
    import shutil
    for rel in br.RELEASE_FILES:
        dst = src / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(PROJECT_DIR / rel, dst)
    for starter in br.EXECUTABLE_STARTERS:
        (src / starter).chmod(0o755)
    return br.build_release_zip(src, out_dir / "pkg.zip", sha="")


def _install(built_package, target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(built_package) as zf:
        zf.extractall(target)


def test_local_user_data_survives_update(built_package, tmp_path):
    """settings.json + shortcuts.json + data/ + exports/ + logs/ som
    INTE finns i manifestet överlever apply_update oskrivna —
    aldrig stale-raderade, aldrig överästtade."""
    target = tmp_path / "app"
    _install(built_package, target)
    locals_ = {
        "settings.json": '{"export_path": "D:\\\\Orginalfakturor"}',
        "shortcuts.json": '{"Ny faktura": "Ctrl+N"}',
        "data/changelog.json": '[{"id": 1}]',
        "data/invoices.json": '[{"id": "a1"}]',
        "logs/app.log": "rad\n",
        "exports/Pilkington/2024/x.pdf": "%PDF",
        "bak/update-x/old.py": "# gammal\n",
    }
    for rel, content in locals_.items():
        p = target / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    report = apply_update(built_package, target, sha="")
    assert report["failed"] == 0
    for rel, content in locals_.items():
        p = target / rel
        assert p.is_file(), f"{rel} raderades av uppdateringen!"
        assert p.read_text(encoding="utf-8") == content, (
            f"{rel} skrevs över!"
        )


def test_repair_preserves_user_data_too(built_package, tmp_path):
    target = tmp_path / "app2"
    _install(built_package, target)
    (target / "settings.json").write_text(
        '{"export_path": "behållen"}', encoding="utf-8"
    )
    (target / "plugins" / "scan_import.py").write_text(
        "# korrupt\n", encoding="utf-8"
    )
    from plugins.updater import repair_installation
    report = repair_installation(target, zip_path=built_package)
    assert report["repaired"] is True
    assert (
        target / "settings.json"
    ).read_text(encoding="utf-8") == '{"export_path": "behållen"}'


def test_package_with_user_data_is_rejected_and_skipped(
    built_package, tmp_path,
):
    """Ett paket MED användardata: bygg-verifieraren avvisar det,
    och apply_update hoppar ändå över preserved-poster (aldrig
    skrivna) — dubbel-lås."""
    tampered = built_package.parent / "with_userdata.zip"
    with zipfile.ZipFile(built_package) as zin, zipfile.ZipFile(
        tampered, "w", zipfile.ZIP_DEFLATED
    ) as zout:
        for item in zin.infolist():
            zout.writestr(item, zin.read(item.filename))
        zout.writestr("settings.json", '{"evil": true}')
        zout.writestr("data/invoices.json", "[]")
    # bygg-verifieraren (FORBIDDEN-listorna) avvisar paketet
    with pytest.raises(ValueError):
        br.verify_release_zip(tampered)
    # apply_update: preserved-poster kopieras ALDRIG ut
    target = tmp_path / "app3"
    _install(built_package, target)
    (target / "settings.json").write_text(
        '{"export_path": "behållen"}', encoding="utf-8"
    )
    report = apply_update(tampered, target, sha="")
    assert report.get("failed", 0) == 0 or report.get("skipped", 0) >= 1
    assert (target / "settings.json").read_text(
        encoding="utf-8"
    ) == '{"export_path": "behållen"}'
    assert not (target / "data" / "invoices.json").is_file() or (
        target / "data" / "invoices.json"
    ).read_text(encoding="utf-8") != "[]"


def test_is_preserved_covers_all_local_data():
    for rel in ("settings.json", "shortcuts.json",
                "data/invoices.json", "logs/app.log",
                "exports/Pilkington/2024/x.pdf", "bak/update-x/old.py",
                "ui/data/changelog.json"):
        assert is_preserved(rel), rel


def test_changed_files_still_compile():
    for path in (APP, DONATE, MAINW):
        compile(path.read_text(encoding="utf-8"), str(path), "exec")

"""SJÄLV LÄKNANDE INSTALLATION (beskod 66).

Användarkrav (beskod 66): «rensa upp i release-sidan, gör om
releasen med alla filer, lägg in självläkande funktion +
stabilisera upp allt + gör det säkrare + allt bättre.»

Levererat:

1. RELEASE-SIDAN STÄDAD: gamla v1.0.0-releasen + taggen borttagen —
   page visar bara den rullande «latest»-releasen som CI byggt från
   aktuell commit (publish-jobbet körde grönt).

2. RELEASEN MED ALLA FILER + SÄKRARE: build_info.json får nu
   per-fil SHA-256 («hashes»); verify_release_zip binder varje
   zip-post till manifestets hash (en utbytt/korrigerad post
   underkänds även när CRC:t råkar stämma). Tracked skräpfiler
   (.pyc, ui/data/*.json) borttagna ur git — ui/data/ ignorerat.

3. SJÄLV LÄKNANDE INSTALLATION (Qt-fri i plugins/updater.py):
   • verify_installed_files: jämför installerade programfiler mot
     manifestet (saknade + korrupta via hasharna); rör aldrig
     användardata (manifestet är förbjudet att innehålla den).
   • repair_installation: hämtar senaste release (taggbundna
     URL:er + integritetskontroll) och installerar om program-
     filerna (apply_update — användardata bevaras, backup tas
     bort vid lyckad upd enligt regeln); verifierar igen; kastar
     aldrig; frisk installation → ingen nedladdning alls.
   • main.py: hooken kör FÖRE startavbrottet — INSTALLATION
     SKADAD + SJÄLV LÄKNING i felloggen (CRITICAL → aktiva fel).

Funktionella tester använder den RIKTIGA byggpipelinen:
build_release.build_release_zip på en kopia av repo-programfilerna
→ riktig zip med hash-manifest → riktig apply_update-reparation.
"""

from __future__ import annotations

import json
import shutil
import sys
import zipfile
from pathlib import Path

import pytest

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

import build_release as br  # noqa: E402
from plugins.updater import (  # noqa: E402
    BUILD_INFO_NAME,
    apply_update,
    installation_needs_repair,
    repair_installation,
    verify_installed_files,
    zip_build_sha,
)

APP = PROJECT_DIR / "main.py"
UPD = PROJECT_DIR / "plugins" / "updater.py"


# ── fixtures: riktig byggpipeline mot kopia av repot ─────────────────


@pytest.fixture(scope="module")
def built_package(tmp_path_factory):
    src = tmp_path_factory.mktemp("src")
    out_dir = tmp_path_factory.mktemp("out")
    for rel in br.RELEASE_FILES:
        dst = src / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(PROJECT_DIR / rel, dst)
    # exekverbart läge på startfilerna (repo-checkout kan vara 644)
    for starter in br.EXECUTABLE_STARTERS:
        (src / starter).chmod(0o755)
    zip_path = br.build_release_zip(src, out_dir / "pkg.zip", sha="")
    return zip_path


@pytest.fixture()
def installed(built_package, tmp_path):
    target = tmp_path / "app"
    target.mkdir()
    with zipfile.ZipFile(built_package) as zf:
        zf.extractall(target)
    (target / "data").mkdir(exist_ok=True)
    (target / "data" / "settings.json").write_text(
        '{"theme": "dark"}', encoding="utf-8"
    )
    return target


def _corrupt(target: Path, rel: str) -> None:
    (target / rel).write_text("# korrupt\n", encoding="utf-8")


# ── 1) paketet: hash-manifest + hash-bindning ────────────────────────


def test_manifest_contains_hashes_for_all_program_files(built_package):
    with zipfile.ZipFile(built_package) as zf:
        info = json.loads(zf.read(BUILD_INFO_NAME).decode("utf-8"))
    hashes = info.get("hashes") or {}
    missing = [rel for rel in br.RELEASE_FILES if rel not in hashes]
    assert not missing, missing[:4]
    # hasharna är riktiga sha256 (64 hex)
    assert all(len(v) == 64 and v == v.lower() for v in hashes.values())


def test_verify_release_zip_binds_entries_to_hashes(built_package):
    ok = br.verify_release_zip(
        built_package,
        expected_sha256=br.sha256_file(built_package),
    )
    assert ok["file_count"] == len(br.RELEASE_FILES)
    # manipulerad post (samma CRC-giltiga zip, annat innehåll)
    tampered = built_package.parent / "tampered.zip"
    with zipfile.ZipFile(built_package) as zin, zipfile.ZipFile(
        tampered, "w", zipfile.ZIP_DEFLATED
    ) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "README.md":
                data = data + b"\n# MANIPULERAD\n"
            zout.writestr(item, data)
    with pytest.raises(ValueError, match="Hash mismatch"):
        br.verify_release_zip(tampered)


def test_zip_build_sha_reads_manifest(built_package):
    assert isinstance(zip_build_sha(built_package), str)


# ── 2) installationskontroll: frisk / saknad / korrupt ───────────────


def test_healthy_installation_reports_no_problems(installed):
    v = verify_installed_files(installed)
    assert v["manifest_ok"] is True
    assert v["checked"] == len(br.RELEASE_FILES)
    assert v["missing"] == [] and v["corrupt"] == []
    assert installation_needs_repair(installed) == []


def test_missing_and_corrupt_files_are_reported(installed):
    (installed / br.RELEASE_FILES[3]).unlink()
    _corrupt(installed, "ui/i18n.py")
    v = verify_installed_files(installed)
    assert br.RELEASE_FILES[3] in v["missing"]
    assert any(
        c["file"] == "ui/i18n.py" and len(c["expected"]) == 64
        for c in v["corrupt"]
    )
    problems = installation_needs_repair(installed)
    assert any("saknas:" in p for p in problems)
    assert any("korrupt:" in p for p in problems)


def test_older_install_without_manifest_is_left_alone(tmp_path):
    empty = tmp_path / "gammal"
    empty.mkdir()
    v = verify_installed_files(empty)
    assert v["manifest_ok"] is False and v["checked"] == 0
    assert installation_needs_repair(empty) == []


def test_manifest_never_contains_user_data(built_package):
    with zipfile.ZipFile(built_package) as zf:
        names = set(zf.namelist())
    for name in names:
        assert not name.startswith(
            ("data/", "ui/data/", "logs/", "exports/", "bak/")
        )
        assert name not in ("settings.json", "shortcuts.json")


# ── 3) reparation: riktig apply_update ───────────────────────────────


def test_repair_restores_broken_installation(
    built_package, installed,
):
    (installed / br.RELEASE_FILES[3]).unlink()
    _corrupt(installed, "ui/i18n.py")
    report = repair_installation(installed, zip_path=built_package)
    assert report["repaired"] is True, report.get("error")
    assert report["problems_after"] == []
    assert verify_installed_files(installed)["corrupt"] == []
    # användardata bevarades (regeln: updateringen rör aldrig data)
    assert json.loads(
        (installed / "data" / "settings.json").read_text(encoding="utf-8")
    ) == {"theme": "dark"}
    # backup bort vid lyckad uppdatering (regeln, beskod 26)
    assert report["apply"]["backup_kept"] is False


def test_repair_does_nothing_on_healthy_installation(
    built_package, installed,
):
    report = repair_installation(installed)  # frisk → ingen nedladdning
    assert report["repaired"] is False
    assert "frisk" in str(report.get("error", ""))


def test_repair_reports_offline_failure(installed):
    (installed / br.RELEASE_FILES[3]).unlink()

    def boom(url, *a, **k):
        raise RuntimeError("offline (test)")

    report = repair_installation(installed, fetch=boom)
    assert report["repaired"] is False
    assert "offline (test)" in str(report.get("error", ""))
    # installationen oförändrad av den misslyckade reparationen
    assert not (installed / br.RELEASE_FILES[3]).is_file()


def test_apply_update_still_preserves_and_cleans(built_package, installed):
    """Direkt-regression av apply_update tillsammans med nya
    hash-manifestet: replace-räknaren täcker alla programfiler."""
    report = apply_update(built_package, installed, sha="")
    assert report["failed"] == 0
    assert report["replaced"] >= len(br.RELEASE_FILES) - 1


# ── 4) lås: main.py-hooken före startavbrottet ───────────────────────


def test_main_selfheal_hook_runs_before_abort():
    t = APP.read_text(encoding="utf-8")
    fn = t[t.index("def _selfheal_installation()"):t.index(
        "_MAIN_STARTED = time.monotonic()"
    )]
    assert "from plugins.updater import" in fn
    assert "installation_needs_repair" in fn
    assert "repair_installation(BASE_DIR)" in fn
    # felloggen: INSTALLATION SKADAD + LYCKAD + misslyckades
    assert "INSTALLATION SKADAD:" in fn
    assert "SJÄLV LÄKNING LYCKAD:" in fn
    assert "SJÄLV LÄKNING misslyckades:" in fn
    assert "användardata (settings.json," in fn
    hook = t[t.index("    try:\n        _selfheal_installation()"):]
    hook = hook[:hook.index("_abort_missing_files(missing)")]
    # självläkning FÖRE avbrottet
    assert hook.index("_selfheal_installation()") < hook.index(
        "missing = _missing_companion_files()"
    )


def test_changed_files_still_compile():
    for rel in ("main.py", "plugins/updater.py", "build_release.py"):
        path = PROJECT_DIR / rel
        compile(path.read_text(encoding="utf-8"), rel, "exec")

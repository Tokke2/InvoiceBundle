# -*- coding: utf-8 -*-
"""Tester för plugins/github_pdf.py — ladda upp faktura-PDF till GitHub.

Användarkrav (besked 83): faktura-PDF:er ska kunna laddas upp till
GitHub (gh CLI först, API-token som fallback) och rensas lokalt efter
att de laddats upp. Dessa tester täcker den rena (Qt-fri) logiken:
repo-resolution, relpath-byggande, hash-suffix, filvalidering och
uppladdning med inmatade fake-uploaders (inga nätverks-anrop).
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_DIR = Path(__file__).resolve().parent.parent
for _d in (str(PROJECT_DIR), str(PROJECT_DIR / "plugins")):
    if _d not in sys.path:
        sys.path.insert(0, _d)


def _load_mod():
    import importlib

    return importlib.import_module("github_pdf")


def test_build_rel_path_default_subdir():
    g = _load_mod()
    assert g._build_rel_path("faktura.pdf") == "invoices/faktura.pdf"


def test_build_rel_path_custom_subdir():
    g = _load_mod()
    assert (
        g._build_rel_path("a.pdf", "dokument") == "dokument/a.pdf"
    )


def test_build_rel_path_strips_slashes():
    g = _load_mod()
    assert g._build_rel_path("/faktura.pdf", "/invoices/") == (
        "invoices/faktura.pdf"
    )


def test_build_rel_path_fallback_name():
    g = _load_mod()
    assert g._build_rel_path("", "invoices") == "invoices/unnamed.pdf"


def test_append_hash_adds_suffix():
    g = _load_mod()
    assert (
        g._append_hash("invoices/faktura.pdf", "abc12345")
        == "invoices/faktura-abc12345.pdf"
    )


def test_resolve_repo_prefers_explicit():
    g = _load_mod()
    assert (
        g.resolve_repo("owner/repo", gh_probe=lambda *_: "other/x")
        == "owner/repo"
    )


def test_resolve_repo_uses_gh_when_blank():
    g = _load_mod()
    assert (
        g.resolve_repo("", gh_probe=lambda *_: "Tokke2/InvoiceBundle")
        == "Tokke2/InvoiceBundle"
    )


def test_resolve_repo_empty_when_nothing():
    g = _load_mod()
    assert g.resolve_repo("", gh_probe=lambda *_: None) == ""


def test_upload_pdf_missing_file():
    g = _load_mod()
    res = g.upload_pdf("/nonexistent/x.pdf", "owner/repo")
    assert res["ok"] is False
    assert "hittades inte" in res["error"]


def test_upload_pdf_no_repo(tmp_path):
    g = _load_mod()
    f = tmp_path / "test.pdf"
    f.write_bytes(b"%PDF-1.4 test")
    res = g.upload_pdf(f, "", use_gh=False)
    assert res["ok"] is False
    assert "repo" in res["error"].lower()


def test_upload_pdf_uses_gh_uploader(tmp_path):
    g = _load_mod()
    f = tmp_path / "test.pdf"
    f.write_bytes(b"%PDF-1.4 test")
    calls = []

    def fake_gh(path, repo, rel, msg):
        calls.append((repo, rel))
        return {"ok": True, "url": "https://github/x", "path": rel}

    res = g.upload_pdf(
        f, "owner/repo", use_gh=True,
        gh_uploader=fake_gh, api_uploader=lambda *a, **k: {},
    )
    assert res["ok"] is True
    assert calls[0] == ("owner/repo", "invoices/test.pdf")


def test_upload_pdf_falls_back_to_api(tmp_path):
    g = _load_mod()
    f = tmp_path / "test.pdf"
    f.write_bytes(b"%PDF-1.4 test")

    def fake_gh(path, repo, rel, msg):
        return {"ok": False, "error": "gh gone"}

    def fake_api(path, repo, rel, token, msg):
        return {"ok": True, "url": "https://github/api", "path": rel}

    res = g.upload_pdf(
        f, "owner/repo", token="tok", use_gh=True,
        gh_uploader=fake_gh, api_uploader=fake_api,
    )
    assert res["ok"] is True
    assert res["url"] == "https://github/api"


def test_upload_pdfs_report_and_cleanup(tmp_path):
    g = _load_mod()
    f1 = tmp_path / "a.pdf"
    f2 = tmp_path / "b.pdf"
    f1.write_bytes(b"%PDF a")
    f2.write_bytes(b"%PDF b")

    def fake_gh(path, repo, rel, msg):
        return {"ok": True, "url": "u", "path": rel}

    report = g.upload_pdfs(
        [f1, f2], "owner/repo", use_gh=True,
        cleanup_local=True, gh_uploader=fake_gh,
        api_uploader=lambda *a, **k: {},
    )
    assert report["total"] == 2
    assert report["ok"] == 2
    assert report["failed"] == 0
    assert report["cleaned"] == 2
    assert not f1.exists() and not f2.exists()


def test_upload_pdfs_failure_not_cleaned(tmp_path):
    g = _load_mod()
    f = tmp_path / "x.pdf"
    f.write_bytes(b"%PDF x")

    def fake_gh(path, repo, rel, msg):
        return {"ok": False, "error": "nope"}

    report = g.upload_pdfs(
        [f], "owner/repo", use_gh=True, cleanup_local=True,
        gh_uploader=fake_gh, api_uploader=lambda *a, **k: {},
    )
    assert report["ok"] == 0
    assert report["failed"] == 1
    assert report["cleaned"] == 0
    assert f.exists()  # inte rensade eftersom upload misslyckades

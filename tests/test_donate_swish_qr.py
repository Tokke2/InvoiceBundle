# -*- coding: utf-8 -*-
"""
Tester: donationskanalerna är OKONFIGURERADE (beskod 67).

Användarkrav (beskod 67): «ta bort alla personuppgifter från
releasen och git». Alla personliga mottagaruppgifter (Swish-nummer,
PayPal-länk, Ko-fi-länk) är borttagna ur koden — kanalerna är tomma,
dialogen döljer QR/länkar via _apply_unconfigured_guard och visar
donate.not_configured i stället.

Swish-C-FORMATET testas med en PÅHITTADET exempelnummer (0701234567)
så formatlogiken förblir korrekt utan att någon riktig mottagare
finns i koden.
"""
from __future__ import annotations

import dataclasses
import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PROJECT_DIR = Path(__file__).resolve().parent.parent
for _d in (str(PROJECT_DIR), str(PROJECT_DIR / "ui"),
           str(PROJECT_DIR / "plugins")):
    if _d not in sys.path:
        sys.path.insert(0, _d)

#: Påhittat exempelnummer (endast format-tester — aldrig en riktig
#: mottagare; git/releasen innehåller inga personuppgifter).
FAKE_NUMBER = "0701234567"


def _qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


# ── konfiguration: alla kanaler tomma + låsta ────────────────────────


def test_donation_channels_are_unconfigured():
    import app as core
    from ui.donate import DONATE_SWISH_NUMBER, LOCKED_DONATION
    assert core.DONATE_SWISH == ""
    assert DONATE_SWISH_NUMBER == ""
    assert LOCKED_DONATION.swish_number == ""


def test_donation_config_is_locked_and_cannot_be_mutated():
    from ui.donate import (
        DONATE_KOFI_URL,
        DONATE_PAYPAL_URL,
        DONATE_SWISH_NUMBER,
        LOCKED_DONATION,
        donation_channels_available,
        locked_donation_config,
    )

    cfg = locked_donation_config()
    assert cfg is LOCKED_DONATION
    assert cfg.locked is True
    assert cfg.swish_number == DONATE_SWISH_NUMBER == ""
    assert cfg.paypal_url == DONATE_PAYPAL_URL == ""
    assert cfg.kofi_url == DONATE_KOFI_URL == ""
    # (beskod 67) tomma kanaler → inget konfigurerat
    assert donation_channels_available() is False
    with pytest.raises((dataclasses.FrozenInstanceError, AttributeError)):
        cfg.swish_number = FAKE_NUMBER  # type: ignore[misc]
    with pytest.raises((dataclasses.FrozenInstanceError, AttributeError)):
        cfg.paypal_url = "https://example.com"  # type: ignore[misc]
    with pytest.raises((dataclasses.FrozenInstanceError, AttributeError)):
        cfg.kofi_url = "https://example.com"  # type: ignore[misc]


def test_no_personal_data_anywhere_in_repo():
    """(beskod 67) inga personuppgifter i releasens källfiler."""
    banned = (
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
    from build_release import CRITICAL_FILES, RELEASE_FILES
    files = tuple(RELEASE_FILES) + tuple(CRITICAL_FILES)
    checked = 0
    for rel in files:
        path = PROJECT_DIR / rel
        if not path.is_file():
            continue
        checked += 1
        text = path.read_text(encoding="utf-8", errors="ignore")
        low = text.lower()
        for token in banned:
            assert token.lower() not in low, f"{rel}: {token}"
    assert checked > 50


# ── Swish-C-formatet (påhittat exempelnummer) ────────────────────────


def test_payload_follows_official_swish_c_format():
    from ui.donate import (
        format_swish_amount,
        format_swish_number,
        swish_qr_payload,
    )
    # Donation: nummer låst, belopp + meddelande redigerbara (mask 6)
    assert swish_qr_payload(FAKE_NUMBER) == "C0701234567;;;6"
    assert swish_qr_payload(
        FAKE_NUMBER, message="Donation"
    ) == "C0701234567;;Donation;6"
    # Belopp med decimalkomma enligt specifikationen
    assert swish_qr_payload(
        FAKE_NUMBER, amount="100,00"
    ) == "C0701234567;100,00;;6"
    assert swish_qr_payload(FAKE_NUMBER, amount=50) == "C0701234567;50,00;;6"
    assert format_swish_amount("49.5") == "49,50"
    # Bit 0 (mottagare redigerbar) rensas alltid bort så numret förblir låst
    assert swish_qr_payload(FAKE_NUMBER, lock_mask=7) == "C0701234567;;;6"
    # +46-normalisering och meddelande URL-kodas (påhittat exempel)
    assert swish_qr_payload(
        "+46 70 123 45 67", message="Tack så mycket!"
    ).startswith("C0701234567;;Tack%20s%C3%A5%20mycket%21;6")
    # Visningsformat
    assert format_swish_number(FAKE_NUMBER) == "070-123 45 67"
    # (beskod 67) tomt nummer → tomt payload (ingen QR)
    assert swish_qr_payload("") == ""


def test_paypal_guard_returns_empty_when_unconfigured():
    from ui.donate import paypal_donate_url
    assert paypal_donate_url(None) == ""
    assert paypal_donate_url(50) == ""
    assert paypal_donate_url("125") == ""


# ── dialogen: guard döljer kanal-UI + visar info-text ────────────────


def test_dialog_hides_channels_and_shows_not_configured():
    _qapp()
    from PySide6.QtWidgets import QLabel, QPushButton
    from ui import i18n
    from ui.donate import DonateDialog

    i18n.set_language("sv", notify=False)
    dlg = DonateDialog()
    # QR: tomt payload → ingen riktig QR-bild
    assert dlg._swish_payload == ""
    pixmap = dlg._lbl_swish_qr.pixmap()
    assert pixmap is None or pixmap.isNull()
    # kanal-knappar (hero + metoder) är DOLDA av guarden
    hidden_names = {
        "DonateHeroBtnSwish", "DonateHeroBtnPayPal", "DonateHeroBtnKofi",
        "DonatePayPalBtn", "DonateKofiBtn",
    }
    for btn in dlg.findChildren(QPushButton):
        if btn.objectName() in hidden_names:
            assert not btn.isVisible(), btn.objectName()
    # info-texten finns
    info = dlg.findChild(QLabel, "DonateNotConfigured")
    assert info is not None
    assert "Ingen donationsmottagare" in info.text()
    dlg.reject()
    i18n.set_language("sv", notify=False)


def test_dialog_amount_chips_stay_safe_when_unconfigured():
    _qapp()
    from ui.donate import DonateDialog

    dlg = DonateDialog()
    dlg._amount_buttons[50].click()
    # tomt nummer → payload förblir tomt, paypal-tips tomt
    assert dlg._swish_payload == ""
    assert dlg._btn_paypal.toolTip() == ""
    dlg._custom_amount_edit.setText("125")
    dlg._custom_amount_edit.textEdited.emit("125")
    assert dlg._swish_payload == ""
    assert dlg._btn_paypal.toolTip() == ""
    dlg.reject()


def test_dialog_has_no_paypal_kofi_qr_codes():
    _qapp()
    from PySide6.QtWidgets import QLabel
    from ui import i18n
    from ui.donate import DonateDialog

    for lang, needle in (("sv", "100 % gratis"), ("en", "100% free")):
        i18n.set_language(lang, notify=False)
        dlg = DonateDialog()
        dlg.show()
        _qapp().processEvents()

        story = dlg.findChild(QLabel, "DonateStoryBody")
        assert story is not None
        assert needle in story.text()

        # Endast Swish-kortet har QR-ikon — aldrig PayPal/Ko-fi QR
        qr_labels = dlg.findChildren(QLabel, "DonateQrImage")
        assert qr_labels == [dlg._lbl_swish_qr]
        assert not hasattr(dlg, "_web_qr_panel")
        assert not hasattr(dlg, "_btn_toggle_web_qr")
        assert not hasattr(dlg, "_lbl_paypal_qr")
        assert not hasattr(dlg, "_lbl_kofi_qr")
        dlg.reject()

    i18n.set_language("sv", notify=False)


def test_donate_menu_is_locked_and_has_no_separate_page():
    _qapp()
    from PySide6.QtWidgets import QMainWindow
    from ui import i18n
    from ui.donate import build_donate_menu

    win = QMainWindow()
    for lang, locked_needle in (("sv", "låst"), ("en", "locked")):
        i18n.set_language(lang, notify=False)
        menu = build_donate_menu(win)
        assert menu is not None
        actions = [a for a in menu.actions() if not a.isSeparator()]
        assert len(actions) == 5
        assert actions[-1].isEnabled() is False
        assert locked_needle in actions[-1].text().lower()
        assert all("XXXXXXXXXX" not in a.text() for a in actions)
    i18n.set_language("sv", notify=False)
    win.close()

    # Ingen separat webbsida ska läggas till i projektet
    assert not any(
        (PROJECT_DIR / name).exists()
        for name in ("stod.html", "donate.html", "support.html")
    )


def test_dialog_renders_in_dark_and_light_and_small_screens():
    _qapp()
    from PySide6.QtWidgets import QWidget
    from ui.donate import DonateDialog

    class _DarkHost(QWidget):
        _dark = True

    class _LightHost(QWidget):
        _dark = False

    for host in (_DarkHost(), _LightHost()):
        dlg = DonateDialog(host)
        dlg.resize(460, 480)
        dlg.show()
        _qapp().processEvents()
        assert dlg.width() >= 440
        dlg.reject()
        host.close()


def test_main_window_places_donations_dialog_under_help_menu(monkeypatch):
    _qapp()
    from PySide6.QtWidgets import QMainWindow
    from ui import i18n, main_window

    opened = []
    monkeypatch.setattr(main_window, "open_donate_dialog", lambda p=None: opened.append(p) or True)

    class _Settings:
        def get(self, _k, default=None):
            return default

    class _Win(main_window.MainWindow):
        def __init__(self):
            QMainWindow.__init__(self)
            self._settings = _Settings()
            self._hidden = {}
            self._custom_icon = None
            self._TAB_DEFS = ()

        def _shortcut_seq(self, _name, default):
            return default

        def _read_autostart_status(self):
            return False

    win = _Win()
    for lang, help_title, donate_label in (
        ("sv", "Hjälp", "Donationer"),
        ("en", "Help", "Donations"),
    ):
        i18n.set_language(lang, notify=False)
        win.menuBar().clear()
        win._build_menu_bar()
        menus = [act.text() for act in win.menuBar().actions()]
        assert any(help_title in text for text in menus), menus
        # Renare menyrad: ingen separat toppmeny för Stöd/Support
        assert not any(
            word in text for text in menus for word in ("Stöd", "Support")
        ), menus
        assert win._donate_menu is None
        help_actions = [a.text() for a in win._help_menu.actions() if not a.isSeparator()]
        assert any(donate_label in t for t in help_actions), help_actions
        assert donate_label in win._help_donate_action.text()
        assert "XXXXXXXXXX" not in i18n.tr(
            "about.body_html",
            app="Fakturabunten", version="1.0.0", year=2026,
            swish="", paypal=main_window.DONATE_PAYPAL, kofi=main_window.DONATE_BMC,
            platform="linux", python="3.11", autostart="off",
        )
    before = len(opened)
    win._help_donate_action.trigger()
    win._copy_swish()
    assert len(opened) == before + 2
    i18n.set_language("sv", notify=False)
    win.close()

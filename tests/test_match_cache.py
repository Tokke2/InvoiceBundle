# -*- coding: utf-8 -*-
"""Tester för matchningscachen: _fold_text är cacheat.

Användarkrav: bättre matchning. _fold_text kallas extremt ofta
(per supplier × per faktura) och är en ren funktion — en lru_cache
ger speedup utan att ändra beteende. Dessa tester verifierar att
cachen inte bryter matchningslogiken.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "plugins"))

import scan_import as si


def test_fold_text_basic():
    assert si._fold_text("Saint-Gobain Autover") == \
        "saint gobain autover"
    assert si._fold_text("AB Martin G. Anderson") == \
        "ab martin g anderson"


def test_fold_text_accents():
    assert si._fold_text("Ångslöjd") == "angslojd"
    assert si._fold_text("Bröd & Kavli") == "brod och kavli"


def test_fold_text_cache_consistent():
    """Cachen måste ge samma resultat som utan cache."""
    samples = [
        "Pilkington Sverige AB", "Pilkigton", "Nordlys Energi",
        "Ångslöjd AB", "Bröd & Kavli AB", "", None,
    ]
    first = [si._fold_text(s) for s in samples]
    second = [si._fold_text(s) for s in samples]
    assert first == second


def test_fold_text_cache_hits():
    """Upprepad kal på samma text返回ar cacheat (hitata)."""
    # Nollställ cachen för ett kontrollerat räkning.
    si._fold_text_cached.cache_clear()
    s = "Saint-Gobain Automotive AB"
    a = si._fold_text(s)
    info = si._fold_text_cached.cache_info()
    hits_before = info.hits
    si._fold_text(s)
    si._fold_text(s)
    info = si._fold_text_cached.cache_info()
    assert info.hits > hits_before


def test_name_tokens_uses_cache():
    assert si._name_tokens("AB Martin G. Anderson") == \
        ["martin", "g", "anderson"]  # "ab" är drop-token

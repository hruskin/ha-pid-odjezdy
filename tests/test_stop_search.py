"""Testy hledání zastávek (bez Home Assistanta)."""
import importlib.util
import sys
from pathlib import Path

_PATH = Path(__file__).parents[1] / "custom_components/pid_odjezdy/stop_search.py"
_spec = importlib.util.spec_from_file_location("stop_search", _PATH)
ss = importlib.util.module_from_spec(_spec)
sys.modules["stop_search"] = ss
_spec.loader.exec_module(ss)

NAMES = ["Budějovická", "Budějovické náměstí", "Praha,Budějovická", "Křížkový Újezdec",
         "Nádraží Holešovice", "Flora", "Florenc", "Na Florenci", "Újezd"]


def test_normalize_strips_diacritics_and_punctuation():
    assert ss.normalize("Praha,Budějovická") == "praha budejovicka"
    assert ss.normalize("  Křížkový   Újezdec ") == "krizkovy ujezdec"


def test_prefix_without_diacritics():
    assert ss.search_stops(NAMES, "budě")[:2] == ["Budějovická", "Budějovické náměstí"]
    assert "Praha,Budějovická" in ss.search_stops(NAMES, "budejovicka")


def test_exact_match_first():
    assert ss.search_stops(NAMES, "flora")[0] == "Flora"


def test_all_words_must_match():
    assert ss.search_stops(NAMES, "ujezd kriz") == ["Křížkový Újezdec"]


def test_word_prefix_before_substring():
    out = ss.search_stops(NAMES, "ujezd")
    assert out[0] == "Újezd" and out.index("Křížkový Újezdec") > 0


def test_empty_query():
    assert ss.search_stops(NAMES, "  ") == []


def test_limit():
    assert len(ss.search_stops(NAMES * 3, "a", limit=3)) == 3

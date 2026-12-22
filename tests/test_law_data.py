import pytest

from backend.hallucination_guard import guard_response
from backend.indian_law_kb import lookup_section


@pytest.mark.parametrize("old, new", [
    ("IPC 302", "103(1)"), ("IPC 325", "117(2)"), ("IPC 326", "118(2)"), ("IPC 376", "64"),
    ("IPC 420", "318(4)"), ("IPC 463", "336(1)"), ("IPC 468", "336(3)"), ("IPC 471", "340(2)"),
    ("CrPC 154", "173"), ("CrPC 436", "478"), ("CrPC 437", "480"), ("CrPC 438", "482"),
])
def test_old_sections_map_to_the_right_new_ones(old, new):
    assert lookup_section(old)["new_law"]["section"] == new


def test_new_sections_map_back():
    assert lookup_section("BNS 118")["old_law"]["section"] == "326"
    assert lookup_section("BNS 318(4)")["old_law"]["section"] == "420"
    assert lookup_section("Section 173 BNSS")["old_law"]["section"] == "154"
    assert lookup_section("BNSS 478")["old_law"]["section"] == "436"


def test_punishments_the_bns_changed():
    breach = lookup_section("IPC 406")
    assert "3 years" in breach["punishment"]
    assert "5 years" in breach["new_law"]["punishment"]
    assert "7 years" in lookup_section("BNS 308")["punishment"]


@pytest.mark.parametrize("citation", ["Section 118(2) BNS", "Section 478 of the BNSS", "BNSS 173", "Section 376(2) IPC", "IPC 420"])
def test_real_citations_get_no_warning(citation):
    assert "could not be" not in guard_response(citation, "")


@pytest.mark.parametrize("citation", ["Section 999 IPC", "BNS 339"])
def test_unknown_citations_get_a_warning(citation):
    assert "could not be" in guard_response(citation, "")

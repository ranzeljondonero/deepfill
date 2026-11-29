import pytest

from deepfill import clean, spam


@pytest.mark.parametrize("raw,email,expected", [
    ("DR. ROBERT J.", "bob.hale@x.example", "Bob"),       # title + initial stripped, nickname from email
    ("Robert", "robert@x.example", "Robert"),
    ('Robert "Robbie" Smith', "", "Robbie"),              # quoted nickname wins
    ("SAMANTHA", "sam.cole@x.example", "Sam"),
    ("mary-jane", "", "Mary-Jane"),
    ("J.", "", ""),                                       # nothing usable
])
def test_first_name(raw, email, expected):
    assert clean.first_name(raw, email) == expected


@pytest.mark.parametrize("raw,expected", [
    ("BRIGHTPATH COMMERCIAL CLEANING SERVICES, LLC", "Brightpath"),
    ("The Old Mill Cleaners", "Old Mill"),
    ("Northgate Hygiene Pty Ltd", "Northgate"),
    ("Acme Cleaning | Office Cleaning in Leeds", "Acme"),
    ("ABC Cleaning Ltd", "ABC"),                           # short acronyms stay upper case
    ("Cleaning Services Ltd", "Cleaning Services"),        # never trim a name down to nothing
])
def test_company_short(raw, expected):
    descriptors = ["commercial cleaning services", "cleaning services", "cleaners", "cleaning", "hygiene"]
    assert clean.company_short(raw, descriptors) == expected


@pytest.mark.parametrize("raw,expected", [
    ("Greater Dallas Metropolitan Area", "Dallas"),
    ("Leeds, West Yorkshire", "Leeds"),
    ("Suite 400, 12 Main Street", ""),
    ("BRISTOL", "Bristol"),
])
def test_clean_area(raw, expected):
    assert clean.clean_area(raw) == expected


def test_spam_hits_finds_words_inside_values():
    assert spam.spam_hits("Capital Cleaning") == ["capital"]
    assert spam.spam_hits("CashFlowPros") == ["cash"]
    assert spam.spam_hits("Gold Coast", ) == ["gold"]
    assert spam.spam_hits("Brightpath") == []
    assert spam.spam_hits("Acme", extra={"acme"}) == ["acme"]


def test_currency_and_caps():
    assert spam.has_currency("a $1.2M job")
    assert not spam.has_currency("a 1.2M job")
    assert clean.shouty("SERVPRO team") == ["SERVPRO"]
    assert clean.shouty("ABC team") == []
    assert clean.has_legal_suffix("Acme Ltd")
    assert not clean.has_legal_suffix("Acme")

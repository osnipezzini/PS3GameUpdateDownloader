import pytest

from ps3gud.domain.versions import is_newer, parse_version


def test_parse_version_strips_leading_zeros():
    assert parse_version("01.05") == (1, 5)


def test_parse_version_ignores_surrounding_whitespace():
    assert parse_version("  01.00\n") == (1, 0)


def test_parse_version_multi_component():
    assert parse_version("1.2.3") == (1, 2, 3)


@pytest.mark.parametrize("bad", ["", "   ", "abc", "1..2", "1.x", ".1", "1.", "-1.0", "1.0a"])
def test_parse_version_rejects_garbage(bad):
    with pytest.raises(ValueError):
        parse_version(bad)


def test_is_newer_when_nothing_installed():
    assert is_newer("01.00", None) is True


def test_is_newer_greater_version():
    assert is_newer("01.10", "01.05") is True


def test_is_newer_equal_is_not_newer():
    assert is_newer("01.05", "01.05") is False


def test_is_newer_older_is_not_newer():
    assert is_newer("01.00", "01.05") is False


def test_is_newer_compares_numerically_not_lexically():
    assert is_newer("01.10", "01.9") is True


def test_is_newer_missing_components_count_as_zero():
    assert is_newer("1.0", "1.0.0") is False
    assert is_newer("1.0.1", "1.0") is True

import pytest
from market.common import BusinessError, integer, money, page_offset
from lab_mutants import fixed, rules


@pytest.mark.parametrize(
    "value,expected",
    [("0", 0), ("0.01", 1), ("99999999.99", 9999999999), ("1e2", 10000)],
)
def test_prices(value, expected):
    assert money(value) == expected


@pytest.mark.parametrize(
    "value", [None, True, "NaN", "Infinity", "-0.01", "0.001", "100000000", "abc"]
)
def test_invalid_prices(value):
    with pytest.raises(BusinessError):
        money(value)


@pytest.mark.parametrize(
    "page,size,expected", [(1, 100, 0), (2, 12, 12), (2**63 - 1, 1, 2**63 - 2)]
)
def test_valid_offsets(page, size, expected):
    assert page_offset(page, size) == expected


@pytest.mark.parametrize("page,size", [(2**63 - 1, 2), (2**63 - 1, 100)])
def test_overflow_offset(page, size):
    with pytest.raises(BusinessError) as error:
        page_offset(page, size)
    assert error.value.status == 400


def test_integer_bigint_limits():
    assert integer(str(2**63 - 1), "ID") == 2**63 - 1
    for value in [str(2**63), "9" * 5000, "-1", True]:
        with pytest.raises(BusinessError):
            integer(value, "ID")


def test_seeded_guard_defects_and_fixes():
    assert rules.deadline_open(10, 10) is True  # M4 counterexample
    assert fixed.deadline_open(10, 10) is False
    assert rules.can_edit("BUYER", 1, 1) is True  # M5 counterexample
    assert fixed.can_edit("BUYER", 1, 1) is False
    assert fixed.can_edit("SELLER", 1, 1) is True


def test_seeded_security_fixes_do_not_invoke_a_shell():
    assert fixed.literal_search("a; echo unsafe") == "a; echo unsafe"
    assert len(fixed.password_digest("password", b"test-only-salt")) == 64
    assert fixed.reservation_token() != fixed.reservation_token()

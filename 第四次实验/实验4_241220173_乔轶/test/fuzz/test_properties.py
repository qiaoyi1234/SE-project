"""Generative fuzzing of fixed input parsing, prices, and derived offsets."""

import json
from decimal import Decimal
from hypothesis import given, settings, strategies as st
from market.common import BusinessError, money, page_offset
from market.request_validation import json_object

JSON_SCALAR = st.none() | st.booleans() | st.integers(-(10**20), 10**20) | st.text()
JSON_VALUE = st.recursive(
    JSON_SCALAR,
    lambda c: (
        st.lists(c, max_size=8) | st.dictionaries(st.text(max_size=30), c, max_size=8)
    ),
    max_leaves=40,
)


@settings(max_examples=300, derandomize=True, deadline=None, database=None)
@given(st.dictionaries(st.text(max_size=30), JSON_VALUE, max_size=8))
def test_json_round_trip(value):
    # ASCII serialization also exercises escaped Unicode without relying on an OS encoding.
    assert json_object(json.dumps(value, ensure_ascii=True).encode()) == value


@settings(max_examples=300, derandomize=True, deadline=None, database=None)
@given(st.text(max_size=200))
def test_price_never_leaks_unexpected_exception(value):
    try:
        cents = money(value)
    except BusinessError as error:
        assert error.status == 400
    else:
        assert 0 <= cents <= 9999999999
        assert Decimal(value) * 100 == cents


@settings(max_examples=300, derandomize=True, deadline=None, database=None)
@given(st.integers(1, 2**63 - 1), st.integers(1, 100))
def test_derived_offset_is_bounded_or_rejected(page, size):
    expected = (page - 1) * size
    try:
        offset = page_offset(page, size)
    except BusinessError as error:
        assert expected > 2**63 - 1 and error.status == 400
    else:
        assert offset == expected and 0 <= offset <= 2**63 - 1

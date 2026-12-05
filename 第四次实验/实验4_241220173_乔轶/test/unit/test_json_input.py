"""Boundary and branch tests for the JSON input subfunction."""

import json
import pytest
from market.common import BusinessError
from market.request_validation import json_object, MAX_JSON_DEPTH


@pytest.mark.parametrize(
    "value",
    [
        {},
        {"x": 1},
        {"nested": [{"x": True}]},
        {"text": "[]{}"},
        {"escaped": '\\"['},
        {"unicode": "乔轶"},
        {"null": None},
        {"x": ""},
    ],
)
def test_valid_objects(value):
    assert json_object(json.dumps(value, ensure_ascii=False).encode()) == value


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"{",
        b'{"x":}',
        b"[]",
        b"null",
        b"true",
        b'"text"',
        b"12",
        b"\xff",
        b'{"x":"\\q"}',
        b"}",
    ],
)
def test_reject_invalid_or_non_objects(raw):
    with pytest.raises(BusinessError) as error:
        json_object(raw)
    assert error.value.status == 400


@pytest.mark.parametrize(
    "depth,ok",
    [(1, True), (MAX_JSON_DEPTH, True), (MAX_JSON_DEPTH + 1, False), (1100, False)],
)
def test_nesting_boundary(depth, ok):
    raw = ('{"x":' * depth + "0" + "}" * depth).encode()
    if ok:
        assert isinstance(json_object(raw), dict)
    else:
        with pytest.raises(BusinessError) as error:
            json_object(raw)
        assert error.value.status == 400

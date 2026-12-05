"""Bound the nesting of external JSON before invoking the recursive decoder."""

import json

from .common import BusinessError, require

MAX_JSON_DEPTH = 64


def json_object(data: bytes) -> dict:
    """Decode one UTF-8 JSON object, rejecting excessive nesting with HTTP 400."""
    try:
        source = data.decode("utf-8")
        depth = 0
        quoted = False
        escaped = False
        for char in source:
            if quoted:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    quoted = False
            elif char == '"':
                quoted = True
            elif char in "[{":
                depth += 1
                require(depth <= MAX_JSON_DEPTH, "JSON 嵌套层数过多", 400)
            elif char in "]}":
                depth -= 1
        result = json.loads(source)
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise BusinessError("JSON 格式错误", 400) from None
    require(isinstance(result, dict), "请求内容必须是对象", 400)
    return result

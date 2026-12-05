"""Exact arithmetic extracted from baseline search.py and audit.py.
Only the SQL OFFSET expression is modeled; database effects are not verified.
"""


def baseline_offset(page: int, size: int) -> int:
    """
    pre: 1 <= page <= 2**63 - 1
    pre: 1 <= size <= 100
    post: 0 <= __return__ <= 2**63 - 1
    """
    return (page - 1) * size

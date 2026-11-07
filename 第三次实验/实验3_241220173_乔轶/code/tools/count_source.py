"""Reproducible physical and executable source counts, excluding tests and GUI assets."""

import ast
import io
import json
import tokenize
from pathlib import Path


def count_python(path):
    source = path.read_text(encoding="utf-8")
    docstrings = set()
    for node in ast.walk(ast.parse(source)):
        if (
            isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and node.body
            and isinstance(node.body[0], ast.Expr)
        ):
            value = node.body[0].value
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                docstrings.update(range(node.body[0].lineno, node.body[0].end_lineno + 1))
    executable = set()
    ignored = {
        tokenize.COMMENT,
        tokenize.NL,
        tokenize.NEWLINE,
        tokenize.INDENT,
        tokenize.DEDENT,
        tokenize.ENDMARKER,
    }
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type not in ignored:
            executable.update(range(token.start[0], token.end[0] + 1))
    return {
        "physical": len(source.splitlines()),
        "code_without_comments_blank_docstrings": len(executable - docstrings),
    }


def main():
    root = Path(__file__).resolve().parents[1]
    rows = {
        str(path.relative_to(root)): count_python(path)
        for path in sorted((root / "market").glob("*.py"))
    }
    total = {key: sum(row[key] for row in rows.values()) for key in next(iter(rows.values()))}
    print(
        json.dumps(
            {
                "scope": "market/*.py only; excludes tests, tools, HTML, CSS and JavaScript",
                "files": rows,
                "total": total,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    if total["code_without_comments_blank_docstrings"] <= 1500:
        raise SystemExit("Production source must exceed 1500 lines")


if __name__ == "__main__":
    main()

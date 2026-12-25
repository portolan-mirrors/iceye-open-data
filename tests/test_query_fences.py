#!/usr/bin/env python3
"""Offline check of the SQL fence scanner in tests/test_queries.py.

Every valid fence spelling must be found, so a broken query in an unusual
fence cannot hide behind a working one. Text that only looks like a fence
must not be.

Run: python3 tests/test_query_fences.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_queries import extract_sql  # noqa: E402

DOC = "\r\n".join([
    "# Doc",
    "```sql",
    "SELECT 1;",
    "```",
    "",
    "  ~~~~ SQL extra words",
    "  SELECT 2;",
    "  ~~~~",
    "",
    "````Sql",
    "SELECT '```' AS fence_in_body;",
    "````",
    "",
    "```python",
    "print('not sql')",
    "```",
    "",
    "| cell with ```sql inside | x |",
    "    ```sql",
    "    indented four spaces is code, not a fence",
    "    ```",
])

found = extract_sql(DOC)
expected = ["SELECT 1;\n", "SELECT 2;\n", "SELECT '```' AS fence_in_body;\n"]
if found != expected:
    print(f"error  extract_sql found {found!r}, expected {expected!r}")
    raise SystemExit(1)
print("OK: the SQL fence scanner finds every fence spelling and nothing else")

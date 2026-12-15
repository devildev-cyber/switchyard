"""Malformed JSON shared by the parser tests and the API tests.

Every case is a complete body that the strict parser rejects, with the code
of the first issue (and, for string rules, its pointer).
"""

from __future__ import annotations

JSON_REJECTIONS: list[tuple[bytes, str]] = [
    (b'{"a": 1, "a": 2}', "json.duplicate_key"),
    (b'{"a": {"b": [{"c": 1, "c": 1}]}}', "json.duplicate_key"),
    (b'{"a": 1.0}', "json.float"),
    (b'{"a": 1e3}', "json.float"),
    (b'{"a": -0.5}', "json.float"),
    (b'{"a": NaN}', "json.non_finite"),
    (b'{"a": Infinity}', "json.non_finite"),
    (b'{"a": -Infinity}', "json.non_finite"),
    (b'{"a": 9007199254740992}', "json.integer_range"),
    (b'{"a": -9007199254740992}', "json.integer_range"),
    (b'{"a": ' + b"9" * 5000 + b"}", "json.integer_range"),
    (b'\xef\xbb\xbf{"a": 1}', "json.encoding"),
    (b'{"a": "\xff"}', "json.encoding"),
    (b'{"a": 1,}', "json.syntax"),
    (b"[1, 2]", "json.syntax"),
    (b"", "json.syntax"),
    (b"[" * 200_000 + b"]" * 200_000, "json.too_deep"),
]

STRING_REJECTIONS: list[tuple[bytes, str, str]] = [
    (b'{"a": {"b": ["ok", "\\u0001"]}}', "json.string_control", "/a/b/1"),
    (b'{"a": "\\ud800"}', "json.string_surrogate", "/a"),
    (b'{"\\udc00": 1}', "json.string_surrogate", "/\udc00"),
    (b'{"a": "e\\u0301"}', "json.string_not_nfc", "/a"),
    (b'{"a/b~c": {"\\u007f": 1}}', "json.string_control", "/a~1b~0c/\x7f"),
]

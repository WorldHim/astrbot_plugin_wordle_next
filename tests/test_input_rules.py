"""输入分类只看用户原文：斜杠是命令，完整英文词是猜词。"""

import pytest

from v2 import input_rules


@pytest.mark.parametrize(
    ("raw", "kind", "word"),
    [
        ("hint", "guess", "hint"),
        (" HINT ", "guess", "hint"),
        ("guess", "guess", "guess"),
        ("wordle", "guess", "wordle"),
        ("wd", "guess", "wd"),
        ("/hint", "command", None),
        ("  /guess apple ", "command", None),
        ("/unknown", "command", None),
        ("hello world", "ignore", None),
        ("猜词", "ignore", None),
        ("hint!", "ignore", None),
        ("foo/bar", "ignore", None),
        ("/ guess", "command", None),
        ("café", "ignore", None),
        ("apple1", "ignore", None),
        ("", "ignore", None),
    ],
)
def test_classify_and_parse_input(raw, kind, word):
    assert input_rules.classify_input(raw) == kind
    assert input_rules.parse_guess(raw) == word

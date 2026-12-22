"""纯文本猜词规则：只有原文以 / 开头才是命令，裸英文词是猜测。"""

import re
from typing import Literal

_WORD = re.compile(r"[A-Za-z]+", re.ASCII)

InputKind = Literal["command", "guess", "ignore"]


def classify_input(raw: str) -> InputKind:
    """按用户原文分类，不读取经唤醒处理改写的消息文本。"""
    text = raw.strip()
    if text.startswith("/"):
        return "command"
    if _WORD.fullmatch(text):
        return "guess"
    return "ignore"


def parse_guess(raw: str) -> str | None:
    """裸英文词返回规范小写猜测词，命令及其它聊天返回 None。"""
    if classify_input(raw) != "guess":
        return None
    return raw.strip().lower()

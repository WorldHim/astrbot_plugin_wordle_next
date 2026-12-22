"""随机默认长度：只从已勾选且有足够可作答案词的长度中等概率选择。"""

from __future__ import annotations

import random
from collections.abc import Sequence

from .data_source import words_of_length


def eligible_lengths(
    lengths: Sequence[int],
    dictionary: str | Sequence[str] | None,
    max_length: int,
    *,
    min_candidates: int = 1,
) -> list[int]:
    """返回可开局的已选长度（升序、去重）。

    经典/每日至少需要 1 个可作答案词，Absurdle 至少需要 2 个；不按词数加权，
    未勾选、超过最大长度或词池不足的长度不参与随机。
    """
    eligible = []
    for length in sorted({int(value) for value in lengths}):
        if not 3 <= length <= max_length:
            continue
        if len(words_of_length(dictionary, length)) >= min_candidates:
            eligible.append(length)
    return eligible


def pick_length(
    lengths: Sequence[int],
    dictionary: str | Sequence[str] | None,
    max_length: int,
    *,
    min_candidates: int = 1,
    rng=None,
) -> int:
    """从可用勾选长度中等概率选一个；没有可用长度时抛出可读的 ValueError。"""
    eligible = eligible_lengths(
        lengths, dictionary, max_length, min_candidates=min_candidates
    )
    if not eligible:
        joined = "、".join(str(value) for value in sorted({int(v) for v in lengths})) or "无"
        raise ValueError(
            f"已选词典中没有可开局的已选长度（已勾选：{joined}；"
            f"每个长度至少需要 {min_candidates} 个可作答案词），请检查词典与默认长度配置。"
        )
    return (rng if rng is not None else random).choice(eligible)

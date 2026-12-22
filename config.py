"""插件配置的值域与交叉约束。"""

import copy

from pydantic import BaseModel, Field, field_validator, model_validator

from astrbot.api import logger

from .render import DEFAULT_COLOR_SCHEME

DEFAULT_DICTS: list[str] = []
DEFAULT_LENGTHS = [5]

_RANGES: dict[str, tuple[float, float]] = {
    "timeout": (5, 1800),
    "max_length": (6, 10),
    "daily_reset_hour": (0, 23),
    "wordcloud_max_words": (10, 200),
    "hint_forced_ratio": (0.0, 1.0),
}


class PluginConfig(BaseModel):
    """插件配置的值域与交叉约束（钳制而非校验，避免越界值致插件加载失败）。"""

    timeout: int = Field(300)
    max_length: int = Field(8)
    default_length: list[int] = Field(default_factory=lambda: list(DEFAULT_LENGTHS))
    default_dict: list[str] = Field(default_factory=lambda: list(DEFAULT_DICTS))
    daily_reset_hour: int = Field(4)
    wordcloud_max_words: int = Field(50)
    hint_forced_ratio: float = Field(0.5)
    color_scheme: dict = Field(default_factory=lambda: copy.deepcopy(DEFAULT_COLOR_SCHEME))

    @field_validator("default_length", mode="before")
    @classmethod
    def _normalize_default_length(cls, v):
        """多选默认长度：兼容旧版单个整数，只接受 3~10 的整数，去重排序。"""
        if v is None:
            return list(DEFAULT_LENGTHS)
        if isinstance(v, bool):
            logger.warning("Wordle 配置 default_length=%r 不是整数或整数列表，已回退默认 5", v)
            return list(DEFAULT_LENGTHS)
        if isinstance(v, int):
            v = [v]
        if not isinstance(v, (list, tuple)):
            logger.warning("Wordle 配置 default_length=%r 不是整数或整数列表，已回退默认 5", v)
            return list(DEFAULT_LENGTHS)
        lengths: set[int] = set()
        for raw in v:
            # JSON 数字与 WebUI 值都是 int；仅显式接受不带小数的整数，布尔值不算。
            if isinstance(raw, bool) or not isinstance(raw, int):
                logger.warning("Wordle 配置 default_length 包含非整数项 %r，已忽略该项", raw)
                continue
            if not 3 <= raw <= 10:
                logger.warning("Wordle 配置 default_length 包含越界长度 %r，须在 3~10 之间，已忽略该项", raw)
                continue
            lengths.add(raw)
        if not lengths and v:
            logger.warning("Wordle 配置 default_length=%r 没有有效长度，已回退默认 5", v)
            return list(DEFAULT_LENGTHS)
        # 用户明确清空选择时保留 []，由开局提示至少勾选一个长度，不静默改用默认值。
        return sorted(lengths)

    @field_validator("default_dict", mode="before")
    @classmethod
    def _normalize_default_dict(cls, v):
        """多选词典：兼容旧版单字符串；只保留非空字符串，去重保序。"""
        if v is None:
            return list(DEFAULT_DICTS)
        if isinstance(v, str):
            v = [v]
        if not isinstance(v, list):
            logger.warning("Wordle 配置 default_dict=%r 不是字符串列表，已回退为空（需先下载启用外置词典）", v)
            return list(DEFAULT_DICTS)
        names = []
        for name in v:
            if not isinstance(name, str) or not name.strip():
                logger.warning("Wordle 配置 default_dict 包含非法词典项 %r，已忽略该项", name)
                continue
            cleaned = name.strip()
            if cleaned not in names:
                names.append(cleaned)
        # 明确取消全部勾选（原本就是空列表）时保留空集合，由对局提示先选词典；
        # 仓库不再内置任何词典，误配也回退为空集合，不隐式启用未下载词典。
        if v and not names:
            logger.warning("Wordle 配置 default_dict 没有有效词典，已回退为空列表（请先下载并启用外置词典）")
            return list(DEFAULT_DICTS)
        return names

    @field_validator("color_scheme", mode="before")
    @classmethod
    def _color_scheme_default(cls, v):
        """非 dict（webui 误存字符串等）则回退默认，缺键合并交给 render.build_style。"""
        if not isinstance(v, dict):
            return copy.deepcopy(DEFAULT_COLOR_SCHEME)
        raw_ratio = v.get("corner_radius_ratio")
        if raw_ratio is not None:
            try:
                ratio = float(raw_ratio)
            except (TypeError, ValueError):
                logger.warning("Wordle 配色 corner_radius_ratio=%r 非法，已回退默认 0.2", raw_ratio)
                ratio = 0.2
            else:
                if not 0.0 <= ratio <= 0.5:
                    logger.warning(
                        "Wordle 配色 corner_radius_ratio=%r 超出 0~0.5，已修正为 %s",
                        raw_ratio, min(max(ratio, 0.0), 0.5),
                    )
                    ratio = min(max(ratio, 0.0), 0.5)
            v = dict(v)
            v["corner_radius_ratio"] = ratio
        return v

    @field_validator(*_RANGES, mode="before")
    @classmethod
    def _clamp_field(cls, v, info):
        """单字段范围钳制：越界记 warning 并修正；非数值交回 pydantic 报错。"""
        lo, hi = _RANGES[info.field_name]
        is_int = cls.model_fields[info.field_name].annotation is int
        try:
            num = float(v)
        except (TypeError, ValueError):
            return v  # 类型救不了，交由 pydantic 报错，不越权
        clamped = min(max(num, lo), hi)
        if is_int:
            clamped = int(clamped)
        if num < lo or num > hi:
            logger.warning(
                "Wordle 配置 %s=%s 超出合理范围 %s~%s，已修正为 %s",
                info.field_name,
                v,
                lo,
                hi,
                clamped,
            )
        return clamped

    @model_validator(mode="after")
    def _clamp_after(self):
        """真正的交叉约束：default_length 依赖 max_length（此时两者均已钳好）。"""
        valid = sorted({length for length in self.default_length if 3 <= length <= self.max_length})
        if not valid:
            old = self.default_length
            if old:
                self.default_length = list(DEFAULT_LENGTHS)
                logger.warning(
                    "Wordle 配置 default_length=%r 与 max_length=%s 交叉冲突，已回退默认 %s",
                    old,
                    self.max_length,
                    list(DEFAULT_LENGTHS),
                )
        elif valid != self.default_length:
            old = self.default_length
            self.default_length = valid
            logger.warning(
                "Wordle 配置 default_length=%r 与 max_length=%s 交叉冲突，已修正为 %r",
                old,
                self.max_length,
                valid,
            )
        return self

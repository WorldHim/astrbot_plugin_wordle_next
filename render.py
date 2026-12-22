"""Wordle 棋盘渲染层。"""

from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from astrbot.api import logger
from PIL import Image, ImageDraw, ImageFont

from .data_source import load_font, save_png
from .engine import Absurdle, Wordle, _pattern

_TEMPLATE_PATH = Path(__file__).resolve().parent / "resources" / "board_template.png"
QWERTY_ROWS: tuple[str, ...] = ("QWERTYUIOP", "ASDFGHJKL", "ZXCVBNM")
# 每个字母在整局内取见过的最佳反馈；2(灰) < 1(黄) < 0(绿)
_KEY_ORDER = (0, 1, 2)
# 键盘配色：绿/黄/灰沿用该模式 status 色，未猜键使用中性浅底和描边。
_KEY_NEUTRAL_BG = (239, 241, 245)
_KEY_NEUTRAL_BORDER = (147, 153, 163)
_KEY_MUTED = (95, 103, 116)


@dataclass(frozen=True)
class BoardStyle:
    """棋盘渲染的尺寸/字体/配色等样式参数，可整块替换（配色必填，其余保留默认）。"""

    correct_color: tuple[int, int, int]
    exist_color: tuple[int, int, int]
    wrong_color: tuple[int, int, int]
    border_color: tuple[int, int, int]
    bg_color: tuple[int, int, int]
    font_color: tuple[int, int, int]
    block_size: tuple[int, int] = (40, 40)
    block_padding: tuple[int, int] = (10, 10)
    padding: tuple[int, int] = (20, 20)
    border_width: int = 2
    font_size: int = 20
    font_name: str = "KarnakPro-Bold.ttf"
    corner_radius_ratio: float = 0.2


# 三种模式的配色键（与 webui 配置 `color_scheme` 的嵌套键一致）
MODE_KEYS: tuple[str, ...] = ("normal", "daily", "absurdle")

# 各模式默认配色：一行三个十六进制颜色，空格分隔，顺序为「正确 包含 错误」
# 边框随错误色、背景/文字锁定默认白，见 build_style。
DEFAULT_COLOR_SCHEME: dict[str, str] = {
    # 经典 NYT 绿 / 黄 / 灰
    "normal": "#86A373 #C6B66D #7B7B7C",
    # 每日模式：青蓝 / 珊瑚 / 灰
    "daily": "#3DA5A0 #E8734A #7B7B7C",
    # Absurdle：紫罗兰 / 琥珀 / 深灰
    "absurdle": "#6D54BE #E8A34A #646464",
}


_HEX = "0123456789abcdefABCDEF"


def _hex_to_rgb(value: str, mode: str | None = None) -> tuple[int, int, int]:
    """解析 #RRGGBB 为 RGB 三元组；非法输入回退灰色并记 warning。"""
    s = str(value).lstrip("#")
    if len(s) != 6 or not all(c in _HEX for c in s):
        logger.warning(
            "Wordle 配色[%s] %r 非法：应为 #RRGGBB 六位十六进制颜色，已回退为灰色。",
            mode,
            value,
        )
        return 123, 123, 124
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def _extract_three(v, mode: str | None = None) -> list[str]:
    """归一化为三个颜色值：三个 hex（正确/包含/错误），兼容旧格式 dict，缺位用灰补齐。"""
    if isinstance(v, dict):
        return [
            str(v.get(k, "#7B7B7C"))
            for k in ("correct_color", "exist_color", "wrong_color")
        ]
    if isinstance(v, str):
        parts = str(v).split()
        if len(parts) != 3:
            logger.warning(
                "Wordle 配色[%s] %r 应包含 3 个颜色（正确/包含/错误），当前 %d 个，缺失用灰色补齐。",
                mode,
                v,
                len(parts),
            )
        return (parts + ["#7B7B7C"] * 3)[:3]
    logger.warning(
        "Wordle 配色[%s] %r 格式非法：应为 dict 或『颜色1 颜色2 颜色3』字符串，已回退默认灰色。",
        mode,
        type(v).__name__,
    )
    return ["#7B7B7C", "#7B7B7C", "#7B7B7C"]


def build_style(mode: str, scheme: dict | None = None) -> BoardStyle:
    """按模式+配色组装 BoardStyle；缺配置回退该模式默认色（边框随错误色，背景/文字锁定白）。"""
    raw = (scheme or {}).get(mode, DEFAULT_COLOR_SCHEME[mode])
    correct, exist, wrong = (_hex_to_rgb(c, mode) for c in _extract_three(raw, mode))
    corner_ratio = 0.2
    if isinstance(scheme, dict) and "corner_radius_ratio" in scheme:
        raw_ratio = scheme.get("corner_radius_ratio")
        try:
            value = float(raw_ratio)
            if not 0.0 <= value <= 0.5:
                raise ValueError
            corner_ratio = value
        except (TypeError, ValueError):
            logger.warning(
                "Wordle 配色 corner_radius_ratio=%r 非法：应为 0~0.5 之间的数值，已回退默认 0.2",
                raw_ratio,
            )
    return BoardStyle(
        correct_color=correct,
        exist_color=exist,
        wrong_color=wrong,
        border_color=wrong,
        bg_color=(255, 255, 255),
        font_color=(255, 255, 255),
        corner_radius_ratio=corner_ratio,
    )


# 字体按 (font_name, font_size) 缓存，避免重复加载
_fonts: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}


def _get_font(style: BoardStyle) -> ImageFont.FreeTypeFont:
    """按 (font_name, font_size) 缓存字体。"""
    key = (style.font_name, style.font_size)
    if key not in _fonts:
        _fonts[key] = load_font(*key)
    return _fonts[key]


def _feedback_color(style: BoardStyle, code: int) -> tuple[int, int, int]:
    """按 pattern 码取反馈色：0=正确 1=存在 2=错误。"""
    return (style.correct_color, style.exist_color, style.wrong_color)[code]


def _draw_block(
    color: tuple[int, int, int],
    letter: str,
    font: ImageFont.FreeTypeFont,
    style: BoardStyle,
) -> Image.Image:
    """用固定圆角模板生成单个方块：外轮廓描边色、内填充反馈色，字形居中。"""
    width, height = style.block_size
    block = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    mask = _rounded_mask(width, height, style.corner_radius_ratio)
    is_empty_slot = not letter and color == style.bg_color
    border_color = _KEY_NEUTRAL_BORDER if is_empty_slot else style.border_color
    fill_color = _KEY_NEUTRAL_BG if is_empty_slot else color
    border_layer = Image.new("RGBA", (width, height), (*border_color, 255))
    block.paste(border_layer, (0, 0), mask)
    bw = style.border_width
    inner_w = max(1, width - bw * 2)
    inner_h = max(1, height - bw * 2)
    inner_mask = _rounded_mask(inner_w, inner_h, _inner_radius_ratio(style.corner_radius_ratio, width, height, bw))
    inner_layer = Image.new("RGBA", (inner_w, inner_h), (*fill_color, 255))
    block.paste(inner_layer, (bw, bw), inner_mask)
    if letter:
        letter_upper = letter.upper()
        draw = ImageDraw.Draw(block)
        bbox = font.getbbox(letter_upper)
        x = (width - bbox[2]) / 2
        y = (height - bbox[3]) / 2
        draw.text((x, y), letter_upper, font=font, fill=(*style.font_color, 255))
    return block


@lru_cache(maxsize=64)
def _load_template_mask(size: int) -> Image.Image | None:
    """载入固定圆角模板作为 alpha mask；资源缺失或损坏时返回 None 供圆角回退。"""
    try:
        with Image.open(_TEMPLATE_PATH) as raw:
            mask = raw.convert("RGBA").getchannel("A")
        if mask.size != (size, size):
            mask = mask.resize((size, size), Image.Resampling.LANCZOS)
        return mask
    except Exception as exc:  # noqa: BLE001 - 固定资源异常需回退，不阻塞开局
        logger.warning("Wordle 圆角模板不可用（%s），使用圆角绘制回退。", exc)
        return None


def _inner_radius_ratio(ratio: float, width: int, height: int, border: int) -> float:
    """内层圆角按内框缩放，保持边框粗细均匀。"""
    short = max(1, min(width, height) - border * 2)
    target = min(short / 2, min(width, height) * ratio - border)
    return max(0.0, target / short)


@lru_cache(maxsize=128)
def _rounded_mask(width: int, height: int, ratio: float) -> Image.Image:
    """目标尺寸的矩形圆角 alpha mask；正方形使用固定模板资源，非方形按同比例生成。"""
    ratio = min(0.5, max(0.0, float(ratio)))
    if width == height:
        template = _load_template_mask(width)
        if template is not None and abs(ratio - 0.2) < 1e-9:
            return template
    scale = 4
    big_w, big_h = width * scale, height * scale
    radius = int(round(min(big_w, big_h) * ratio))
    mask = Image.new("L", (big_w, big_h), 0)
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle((0, 0, big_w - 1, big_h - 1), radius=radius, fill=255)
    return mask.resize((width, height), Image.Resampling.LANCZOS)


def _composite_on(board: Image.Image, layer: Image.Image, xy: tuple[int, int]) -> None:
    """把 RGBA 图层合成到画布；兼容 RGB 与 RGBA 画布。"""
    if board.mode == "RGBA" and layer.mode == "RGBA":
        board.alpha_composite(layer, dest=xy)
    elif board.mode == "RGBA":
        board.paste(layer, xy)
    else:
        board.paste(layer, xy, layer if layer.mode == "RGBA" else None)


def keyboard_states(game: Wordle | Absurdle) -> dict[str, int]:
    """按本局最高反馈计算键盘状态：0=正确 1=包含 2=错误；未猜字母不返回。"""
    best: dict[str, int] = {}
    guessed_words = getattr(game, "guessed_words", []) or []
    if isinstance(game, Absurdle):
        patterns = list(getattr(game, "patterns", []) or [])
    else:
        answer = getattr(game, "word_lower", "")
        patterns = [
            _pattern(str(word).lower(), answer)
            for word in guessed_words
            if answer
        ][: len(guessed_words)]
    for word, pattern in zip(guessed_words, patterns):
        for letter, code in zip(str(word).lower(), pattern):
            if not letter.isalpha() or len(letter) != 1:
                continue
            letter = letter.upper()
            if letter not in best or code < best[letter]:
                best[letter] = int(code)
    return best


def _draw_key(
    letter: str,
    state: int | None,
    style: BoardStyle,
    font: ImageFont.FreeTypeFont,
    size: tuple[int, int],
) -> Image.Image:
    """绘制圆角键帽：已猜字母按最高反馈着色，未猜键为中性浅底描边。"""
    width, height = size
    key = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    bw = max(1, style.border_width)
    outer_mask = _rounded_mask(width, height, style.corner_radius_ratio)
    if state is None:
        bg_color = _KEY_NEUTRAL_BG
        border_color = _KEY_NEUTRAL_BORDER
        text_color = _KEY_MUTED
    else:
        bg_color = _feedback_color(style, state)
        border_color = _feedback_color(style, state)
        text_color = style.font_color
    key.paste(Image.new("RGBA", (width, height), (*border_color, 255)), (0, 0), outer_mask)
    iw, ih = max(1, width - bw * 2), max(1, height - bw * 2)
    inner_ratio = _inner_radius_ratio(style.corner_radius_ratio, width, height, bw)
    key.paste(Image.new("RGBA", (iw, ih), (*bg_color, 255)), (bw, bw), _rounded_mask(iw, ih, inner_ratio))
    letter_upper = letter.upper()
    bbox = font.getbbox(letter_upper)
    draw = ImageDraw.Draw(key)
    x = (width - bbox[2]) / 2
    y = (height - bbox[3]) / 2
    draw.text((x, y), letter_upper, font=font, fill=(*text_color, 255))
    return key


def render_keyboard(
    game: Wordle | Absurdle, style: BoardStyle, *, show: bool = True
) -> tuple[Image.Image | None, int, int]:
    """绘制整个 QWERTY 键盘；返回键盘图像及宽高（show=False 不绘制）。"""
    if not show:
        return None, 0, 0
    states = keyboard_states(game)
    key_w = max(12, int(style.block_size[0] * 0.72))
    key_h = max(12, int(style.block_size[1] * 0.82))
    gap_x = max(4, int(style.block_padding[0] * 0.62))
    gap_y = max(4, int(style.block_padding[1] * 0.62))
    max_keys = max(len(row) for row in QWERTY_ROWS)
    kb_w = max_keys * key_w + (max_keys - 1) * gap_x
    kb_h = len(QWERTY_ROWS) * key_h + (len(QWERTY_ROWS) - 1) * gap_y
    keyboard = Image.new("RGBA", (kb_w, kb_h), (0, 0, 0, 0))
    font = _get_font(BoardStyle(**{**style.__dict__, "font_size": max(10, int(style.font_size * 0.72))}))
    for row_idx, row in enumerate(QWERTY_ROWS):
        row_w = len(row) * key_w + (len(row) - 1) * gap_x
        offset_x = (kb_w - row_w) // 2
        y = row_idx * (key_h + gap_y)
        for col, letter in enumerate(row):
            x = offset_x + col * (key_w + gap_x)
            _composite_on(keyboard, _draw_key(letter, states.get(letter), style, font, (key_w, key_h)), (x, y))
    return keyboard, kb_w, kb_h


def _render_board(
    blocks_rows: list[list[Image.Image]],
    window: int | None,
    style: BoardStyle,
    *,
    keyboard: Image.Image | None = None,
) -> BytesIO:
    """把方块行粘贴到棋盘；可选在棋盘下方附上键盘。window 非空且行数超限时只取最后 window 行。"""
    rows = blocks_rows
    if not rows:
        return save_png(Image.new("RGB", (1, 1), style.bg_color))
    if window is not None and len(rows) > window:
        rows = rows[-window:]
    length = len(rows[0])
    board_w = (
        length * style.block_size[0]
        + (length - 1) * style.block_padding[0]
        + 2 * style.padding[0]
    )
    board_h = (
        len(rows) * style.block_size[1]
        + (len(rows) - 1) * style.block_padding[1]
        + 2 * style.padding[1]
    )
    kb_w, kb_h = (keyboard.size if keyboard is not None else (0, 0))
    kb_gap = max(10, style.block_padding[1] * 2) if keyboard is not None else 0
    canvas_w = max(board_w, kb_w + 2 * style.padding[0])
    canvas_h = board_h + kb_gap + kb_h + (style.padding[1] if keyboard is not None else 0)
    board = Image.new("RGBA", (canvas_w, canvas_h), (*style.bg_color, 255))
    board_offset_x = (canvas_w - board_w) // 2

    for row, blocks in enumerate(rows):
        for col, block in enumerate(blocks):
            x = board_offset_x + style.padding[0] + (style.block_size[0] + style.block_padding[0]) * col
            y = style.padding[1] + (style.block_size[1] + style.block_padding[1]) * row
            _composite_on(board, block, (x, y))
    if keyboard is not None:
        _composite_on(
            board,
            keyboard,
            ((canvas_w - kb_w) // 2, board_h + kb_gap),
        )

    return save_png(board)


def render_wordle_board(
    game: Wordle, style: BoardStyle, window: int | None = None, *, keyboard: bool = True
) -> BytesIO:
    """绘制完整猜词棋盘（默认附反馈键盘）；window 非空时滑动窗口截断，已猜行按 _pattern 上色。"""
    font = _get_font(style)
    blocks_rows: list[list[Image.Image]] = []
    for row in range(game.rows):
        if row < len(game.guessed_words):
            guessed = game.guessed_words[row]
            pat = _pattern(guessed, game.word_lower)
            blocks = [
                _draw_block(
                    _feedback_color(style, pat[i]),
                    guessed[i],
                    font,
                    style,
                )
                for i in range(game.length)
            ]
        else:
            blocks = [
                _draw_block(style.bg_color, "", font, style) for _ in range(game.length)
            ]
        blocks_rows.append(blocks)

    keyboard_img, _, _ = render_keyboard(game, style, show=keyboard)
    return _render_board(blocks_rows, window, style, keyboard=keyboard_img)


def render_absurdle_board(
    game: Absurdle, style: BoardStyle, window: int | None = None, *, keyboard: bool = True
) -> BytesIO:
    """按已存 pattern 上色，随猜测数生长；默认窗口 length+1 行，超出滚动显示最近行。"""
    if window is None:
        window = game.length + 1
    font = _get_font(style)
    blocks_rows: list[list[Image.Image]] = []
    for row, guessed_word in enumerate(game.guessed_words):
        pat = game.patterns[row]
        blocks = [
            _draw_block(
                _feedback_color(style, pat[i]),
                guessed_word[i],
                font,
                style,
            )
            for i in range(game.length)
        ]
        blocks_rows.append(blocks)
    if not blocks_rows:
        # 开局空棋盘：渲染一行空白方块占位，避免 _render_board 索引越界
        blocks_rows = [
            [_draw_block(style.bg_color, "", font, style) for _ in range(game.length)]
        ]
    keyboard_img, _, _ = render_keyboard(game, style, show=keyboard)
    return _render_board(blocks_rows, window, style, keyboard=keyboard_img)


def render_hint(hint: str, style: BoardStyle) -> BytesIO:
    """绘制提示行：已揭晓字母用 correct_color 上色，'*' 用背景色。"""
    font = _get_font(style)
    length = len(hint)
    board_w = (
        length * style.block_size[0]
        + (length - 1) * style.block_padding[0]
        + 2 * style.padding[0]
    )
    board_h = style.block_size[1] + 2 * style.padding[1]
    board = Image.new("RGBA", (board_w, board_h), (*style.bg_color, 255))

    for i, ch in enumerate(hint):
        letter = "" if ch == "*" else ch
        color = style.correct_color if letter else style.bg_color
        x = style.padding[0] + (style.block_size[0] + style.block_padding[0]) * i
        y = style.padding[1]
        _composite_on(board, _draw_block(color, letter, font, style), (x, y))
    return save_png(board)


def render_board_image(game: Wordle | Absurdle, style: BoardStyle) -> BytesIO:
    """按注入样式渲染完整棋盘（Wordle / Absurdle 共用）。"""
    if isinstance(game, Absurdle):
        return render_absurdle_board(game, style, keyboard=True)
    return render_wordle_board(game, style, keyboard=True)


def render_hint_image(hint: str, style: BoardStyle) -> BytesIO:
    """按注入样式渲染提示行。"""
    return render_hint(hint, style)

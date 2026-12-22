"""圆角模板棋盘与 QWERTY 反馈键盘渲染回归。"""
from __future__ import annotations

import importlib
import xml.etree.ElementTree as ET
from io import BytesIO
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def _render_modules(wordle_env):
    return importlib.import_module("v2.render"), importlib.import_module("v2.engine")


def test_rounded_template_resources_exist_and_have_transparent_corners(wordle_env):
    assert (ROOT / "resources" / "board_template.svg").is_file()
    assert (ROOT / "resources" / "board_template.png").is_file()
    root = ET.fromstring((ROOT / "resources" / "board_template.svg").read_text(encoding="utf-8"))
    rect = root.find("{http://www.w3.org/2000/svg}rect")
    assert rect is not None and rect.attrib.get("rx") == "25.6"
    with Image.open(ROOT / "resources" / "board_template.png") as img:
        alpha = img.convert("RGBA").getchannel("A")
    assert alpha.getpixel((0, 0)) == 0
    assert alpha.getpixel((64, 64)) == 255


def test_keyboard_states_prefer_highest_feedback_and_never_downgrade(wordle_env):
    render, engine = _render_modules(wordle_env)
    game = engine.Wordle("apple", "苹果", is_valid=lambda _: True)
    assert render.keyboard_states(game) == {}
    # A 在 adore 为绿、E 为绿；随后 ample 中 P 也为绿。
    game.guessed_words = ["adore", "ample"]
    states = render.keyboard_states(game)
    assert states["A"] == 0 and states["E"] == 0 and states["P"] == 0
    assert states["R"] == 2
    # 用真实猜测路径验证后续灰色不会覆盖此前黄色/绿色。
    game = engine.Wordle("apple", "苹果", is_valid=lambda _: True)
    game.guess("crane")  # A 黄、E 绿、R 灰、C 灰、N 灰
    before = render.keyboard_states(game)
    assert before["A"] == 1 and before["E"] == 0
    game.guess("grape")  # 后续 P 为黄、G 为灰；A 仍黄，E 保持绿，R 保持灰
    after = render.keyboard_states(game)
    assert after["A"] == 1 and after["E"] == 0 and after["P"] == 1
    assert after["R"] == 2


def test_keyboard_absurdle_window_and_hint_have_expected_images(wordle_env, monkeypatch):
    render, engine = _render_modules(wordle_env)
    style = render.build_style("absurdle")
    game = engine.Absurdle(["apple", "angle", "amble"], 5, is_valid=lambda _: True)
    kb, kb_w, kb_h = render.render_keyboard(game, style)
    assert kb is not None and kb.width == 334 and kb.height == 108
    empty = render.render_board_image(game, style)
    assert Image.open(empty).size >= (374, 220)
    # 过期窗口只截棋盘消息行，但键盘仍在输出图下方。
    monkeypatch.setattr(game, "rows", 2, raising=False)
    game.guess("apple")
    game.guess("crane")
    windowed = render.render_wordle_board(
        engine.Wordle("apple", "苹果", is_valid=lambda _: True), style, window=1
    )
    assert Image.open(windowed).height > Image.open(render.render_hint_image("a***e", style)).height
    hint = Image.open(render.render_hint_image("a***e", style)).convert("RGBA")
    # 提示图只渲染一行 5 格，不含键盘高度。
    assert hint.size == (280, 80)
    board = Image.open(render.render_board_image(engine.Wordle("apple", "苹果", is_valid=lambda _: True), style)).convert("RGBA")
    # 默认 render_board_image 附键盘高度（额外约 120px），关键盘只有棋盘。
    no_kb = Image.open(render.render_wordle_board(engine.Wordle("apple", "苹果", is_valid=lambda _: True), style, keyboard=False)).convert("RGB")
    assert board.height - no_kb.height >= 100
    # 圆角方块顶部中心内缘为中性未猜色，圆角外角（左上像素）为画布白底。
    assert board.getpixel((20, 20))[:3] == (255, 255, 255)
    assert board.getpixel((80, 40))[:3] == (239, 241, 245)


def test_style_corner_ratio_validation_and_keyboard_mode_colors(wordle_env, monkeypatch, caplog):
    render, engine = _render_modules(wordle_env)
    style = render.build_style("normal", {"normal": "#0aff00 #ffcc00 #777777", "corner_radius_ratio": 0.1})
    assert style.corner_radius_ratio == 0.1
    bad = render.build_style("normal", {"normal": "#000000 #111111 #222222", "corner_radius_ratio": 0.9})
    assert bad.corner_radius_ratio == 0.2 and "corner_radius_ratio" in caplog.text
    for mode in ("normal", "daily", "absurdle"):
        asset_style = render.build_style(mode)
        game = engine.Wordle("apple", "苹果", is_valid=lambda _: True)
        game.guess("crane")
        kb, _, _ = render.render_keyboard(game, asset_style)
        assert kb is not None
        # 第一行 E 键（col=4）靠近左上内缘取 correct color；W（col=1）未猜保持中性浅底。
        c_e = kb.getpixel((2 * 34 + 16, 6))  # E 在第二列（col=2）已猜为绿
        c_q = kb.getpixel((34 * 1 + 16, 6))  # W 未猜
        assert c_e[:3] == asset_style.correct_color
        assert c_q[:3] == (239, 241, 245)

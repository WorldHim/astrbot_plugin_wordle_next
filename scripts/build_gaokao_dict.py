#!/usr/bin/env python3
"""兼容旧入口：从 ECDICT gk 标签生成高考词典。

新流程请使用 ``scripts/build_ecdict_dicts.py --input ecdict.csv --out-dir dist/dicts``，
它会同时生成 zk/gk/ky/cet4/cet6/toefl/ielts/gre 八份词典与 manifest。
此模块仅委托 gk 生成并保留旧函数名供既有测试导入；外置词典文件不存入仓库。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_ecdict_dicts import *  # noqa: F401,F403
from build_ecdict_dicts import generate_all, sha256_bytes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="从 ECDICT gk 标签生成单份高考词典 JSON（仅标准库）。")
    parser.add_argument("-i", "--input", required=True, type=Path)
    parser.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args(argv)
    import tempfile
    try:
        with tempfile.TemporaryDirectory() as tmp:
            generate_all(args.input, Path(tmp))
            data = (Path(tmp) / "gk.json").read_bytes()
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(data)
        print(f"gk: bytes={len(data)} sha256={sha256_bytes(data)}")
        return 0
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

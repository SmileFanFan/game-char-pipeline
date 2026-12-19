"""启动配置和公用的命令行参数。"""
import argparse
import math
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_env(path=ROOT / ".env"):
    if not Path(path).is_file():
        return
    for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
        key, sep, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not sep or not re.fullmatch(r"[A-Za-z_]\w*", key):
            continue
        if value.startswith(("'", '"')):
            value = value[1:].partition(value[0])[0]
        else:
            value = value.partition("#")[0].strip()
        os.environ.setdefault(key, value)


def number(key, default, minimum=0, maximum=None):
    try:
        value = type(default)(os.getenv(key, default))
        if math.isfinite(value) and minimum <= value and (maximum is None or value <= maximum):
            return value
    except (ValueError, OverflowError):
        pass
    raise ValueError(f"请检查环境变量 {key} 的数值范围")


def mock_reason(force=False):
    if force:
        return "已指定 --mock"
    if os.getenv("CHARFLOW_MOCK") == "1":
        return "已设置 CHARFLOW_MOCK=1"
    if not os.getenv("IMAGE_API_KEY", "").strip():
        return "没有配置 IMAGE_API_KEY，自动进入演示模式"
    return ""


class Parser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, add_help=False, **kwargs)
        self._positionals.title = "命令和参数"
        self._optionals.title = "选项"
        self.add_argument("-h", "--help", action="help", help="显示帮助并退出")

    def format_help(self):
        return super().format_help().replace("usage:", "用法：")

    def error(self, message):
        self.exit(2, f"命令或参数有误，请运行 {self.prog} --help 查看用法。\n")

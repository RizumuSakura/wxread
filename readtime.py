"""Read-only 时长核对：用微信读书官方 Skill 查这本书到底有没有涨时长。

官方 Skill 网关只接受 Bearer API Key（`wrk-` 前缀），与网页 Cookie 是两套凭据：

    /book/getprogress   单本书的 recordReadingTime（累计阅读秒数）、progress、updateTime
    /readdata/detail    个人阅读统计的 totalReadTime（周/月/年/总计）

本工具只读，不提交任何阅读记录。API Key 的来源顺序：

    1. 环境变量 `WEREAD_API_KEY`
    2. 本地 `.state/login.enc`（旧版本把 `api_key` 一起加密存了下来，Fernet 用 `.state/login.key`）

用法：

    python readtime.py                    # 默认查 25615385 的进度与本月统计
    python readtime.py --json             # 机器可读，便于前后对比
    python readtime.py --mode overall     # 查累计总时长
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import requests

GATEWAY = "https://i.weread.qq.com/api/agent/gateway"
SKILL_VERSION = "1.0.5"
TIMEOUT = (10, 30)
DEFAULT_BOOK_ID = "25615385"
ROOT = Path(__file__).resolve().parent


def api_key() -> str:
    value = (os.getenv("WEREAD_API_KEY") or "").strip()
    if value:
        return value
    stored = _stored_key()
    if stored:
        return stored
    raise RuntimeError("缺少官方 Skill API Key：设置 WEREAD_API_KEY 或提供本地 .state/login.enc。")


def _stored_key() -> str:
    """旧版 login.enc 里带着 api_key；只读它，不解密任何 Cookie。"""
    login = Path(os.getenv("WXREAD_LOGIN_FILE") or ROOT / ".state" / "login.enc")
    key_file = login.with_suffix(".key")
    if not login.is_file() or not key_file.is_file():
        return ""
    try:
        from cryptography.fernet import Fernet

        payload = json.loads(Fernet(key_file.read_bytes()).decrypt(login.read_bytes()))
    except Exception:  # 云端加密或文件损坏时安静退回到环境变量
        return ""
    value = payload.get("api_key")
    return value.strip() if isinstance(value, str) else ""


def call(api_name: str, key: str, **params) -> dict:
    response = requests.post(
        GATEWAY,
        json={**params, "api_name": api_name, "skill_version": SKILL_VERSION},
        headers={"Authorization": "Bearer " + key, "Accept": "application/json"},
        timeout=TIMEOUT,
        allow_redirects=False,
    )
    if response.status_code in (401, 403):
        raise RuntimeError(f"官方 Skill 鉴权失败（HTTP {response.status_code}）：请更新 WEREAD_API_KEY。")
    if not response.ok:
        raise RuntimeError(f"官方 Skill 返回 HTTP {response.status_code}。")
    result = response.json()
    if not isinstance(result, dict):
        raise RuntimeError("官方 Skill 返回了非 JSON 对象。")
    if "upgrade_info" in result:
        raise RuntimeError("官方 Skill 要求升级，请先核对 SKILL.md 版本。")
    if result.get("errcode", result.get("errCode")) not in (None, 0, "0"):
        raise RuntimeError(f"官方 Skill 业务错误：errcode={result.get('errcode', result.get('errCode'))}")
    data = result.get("data", result)
    if not isinstance(data, dict):
        raise RuntimeError("官方 Skill 没有返回数据对象。")
    return data


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def book_time(key: str, book_id: str) -> dict:
    data = call("/book/getprogress", key, bookId=str(book_id))
    book = data.get("book") if isinstance(data.get("book"), dict) else data
    seconds = number(book.get("recordReadingTime"))
    return {
        "book_id": str(book_id),
        "recorded_seconds": seconds,
        "recorded_minutes": round(seconds / 60, 1) if seconds is not None else None,
        "progress_percent": number(book.get("progress")),
        "update_time": number(book.get("updateTime")),
    }


def stats(key: str, mode: str) -> dict:
    data = call("/readdata/detail", key, mode=mode, baseTime=0)
    seconds = number(data.get("totalReadTime"))
    return {
        "mode": mode,
        "total_seconds": seconds,
        "total_minutes": round(seconds / 60, 1) if seconds is not None else None,
        "read_days": number(data.get("readDays")),
    }


def report(book_id: str, mode: str, key: str) -> dict:
    return {"book": book_time(key, book_id), "stats": stats(key, mode)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="只读核对官方 Skill 里的累计阅读时长")
    parser.add_argument("--book", default=DEFAULT_BOOK_ID, help="数字 bookId，默认 25615385")
    parser.add_argument("--mode", default="monthly", choices=("weekly", "monthly", "annually", "overall"))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        result = report(args.book, args.mode, api_key())
    except RuntimeError as exc:
        print(str(exc))
        return 1
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    book, summary = result["book"], result["stats"]
    print(f"书 {book['book_id']}：服务端累计 {book['recorded_minutes']} 分钟"
          f"（{book['recorded_seconds']} 秒）；进度 {book['progress_percent']}%；updateTime={book['update_time']}")
    print(f"统计 {summary['mode']}：累计 {summary['total_minutes']} 分钟"
          f"（{summary['total_seconds']} 秒）；阅读天数 {summary['read_days']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

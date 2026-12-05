"""只读诊断：把阅读器上下文的结构打成日志，不输出 Cookie、Token 或正文。

用法（在 GitHub Actions 里由 `WXREAD_DEBUG_READER=true` 触发）：

    python main.py --describe-reader

只做 GET 读取，不提交 `/book/read`，不影响阅读时长与进度。
"""

from __future__ import annotations

import hashlib
import json
import re
import time

import book_context

PROGRESS_ENDPOINT = "https://weread.qq.com/web/book/getProgress"
_SUMMARY_LIMIT = 60


def _json(value, limit=320):
    try:
        text = json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        text = repr(value)
    return text[:limit]


def _position(progress):
    """把一段进度对象裁成可安全打印的形状：只留位置数字，正文摘要截断。"""
    if not isinstance(progress, dict):
        return {"type": type(progress).__name__, "value": _json(progress)}
    keep = {}
    for key in ("bookId", "chapterUid", "chapterOffset", "progress", "updateTime", "appId", "ci", "co", "pr"):
        if key in progress:
            keep[key] = progress[key]
    if "summary" in progress:
        keep["summary"] = str(progress.get("summary") or "")[:_SUMMARY_LIMIT]
    if not keep:
        keep["keys"] = sorted(progress.keys())[:_SUMMARY_LIMIT]
    return keep


def _describe_progress_endpoint(client, book_id):
    try:
        response = client.get(f"{PROGRESS_ENDPOINT}?bookId={book_id}")
    except Exception as exc:  # noqa: BLE001 - 诊断只需要看到失败原因
        print(f"[probe] getProgress 报错：{type(exc).__name__}: {exc}", flush=True)
        return None
    print(f"[probe] getProgress HTTP {response.status_code}", flush=True)
    try:
        payload = response.json()
    except ValueError:
        print(f"[probe] getProgress 非 JSON：{(response.text or '')[:120]}", flush=True)
        return None
    if not isinstance(payload, dict):
        print(f"[probe] getProgress 顶层类型：{type(payload).__name__}", flush=True)
        return None
    print(f"[probe] getProgress keys：{sorted(payload.keys())}", flush=True)
    for key in ("errCode", "errMsg", "synckey"):
        if key in payload:
            print(f"[probe] getProgress.{key}：{_json(payload[key])}", flush=True)
    data = payload.get("book") or payload.get("data") or payload
    if isinstance(data, dict):
        print(f"[probe] getProgress.book 位置：{_json(_position(data))}", flush=True)
        safe = {key: value for key, value in data.items() if key not in ("appId", "installId", "synckey")}
        print(f"[probe] getProgress.book 字段：{_json(safe, 400)}", flush=True)
        if "book" in data and isinstance(data["book"], dict):
            print(f"[probe] getProgress.book.book 位置：{_json(_position(data['book']))}", flush=True)
    return data if isinstance(data, dict) else None


READ_URL = "https://weread.qq.com/web/book/read"


def _trial_time_only_read(client, reader, book_id):
    """Try one zero-second submission that carries no chapter fields.

    `rt` is 0, so nothing can be credited; the point is to learn whether this
    account accepts a submission that has no resolvable chapter to pin.
    """
    from reader_protocol import app_id, cal_hash, encode_data, encode_id

    token = reader.get("token")
    ps = reader.get("psvts")
    if not isinstance(token, str) or not token or not isinstance(ps, str) or not ps:
        print("[probe] 缺 page session，跳过 rt=0 试探", flush=True)
        return
    timestamp = int(time.time())
    milliseconds = timestamp * 1000
    payload = {"appId": app_id(client.http.headers.get("User-Agent", "")), "b": encode_id(book_id),
               "ct": timestamp, "ps": ps, "pc": encode_id(timestamp), "rt": 0, "ts": milliseconds, "rn": 0,
               "sg": hashlib.sha256(f"{milliseconds}0{token}".encode()).hexdigest()}
    payload["s"] = cal_hash(encode_data(payload))
    response = client.post(READ_URL, payload)
    print(f"[probe] rt=0 试探 HTTP {response.status_code}", flush=True)
    try:
        result = response.json()
    except ValueError:
        print(f"[probe] rt=0 试探非 JSON：{(response.text or '')[:120]}", flush=True)
        return
    if isinstance(result, dict):
        print(f"[probe] rt=0 试探 succ={result.get('succ')} errCode={result.get('errCode')} "
              f"synckey={bool(result.get('synckey'))}", flush=True)


def _describe_catalog(client, book_id, wanted_uid):
    response = client.post(book_context.CATALOG_URL, {"bookIds": [book_id]})
    print(f"[probe] chapterInfos HTTP {response.status_code}", flush=True)
    try:
        records = response.json()
    except ValueError:
        print("[probe] chapterInfos 非 JSON", flush=True)
        return
    if isinstance(records, dict):
        print(f"[probe] chapterInfos keys：{sorted(records.keys())}", flush=True)
        if "data" in records:
            records = records["data"]
    records = [records] if isinstance(records, dict) else records
    if not isinstance(records, list):
        print(f"[probe] chapterInfos 类型：{type(records).__name__}", flush=True)
        return
    for record in records:
        if not isinstance(record, dict) or str(record.get("bookId")) != str(book_id):
            continue
        chapters = record.get("updated") or record.get("chapterInfos") or record.get("chapters") or []
        print(f"[probe] 目录章节数：{len(chapters)}，record keys：{sorted(record.keys())}", flush=True)
        uids = []
        for chapter in chapters:
            uid = chapter.get("chapterUid")
            uids.append(uid)
            if len(uids) <= 2:
                print(f"[probe] 章节样例：{_json(chapter, 240)}", flush=True)
        print(f"[probe] 目录 uid 列表：{_json(uids, 700)}", flush=True)
        print(f"[probe] 目标 uid {wanted_uid} 是否在目录：{wanted_uid in uids}", flush=True)
        if wanted_uid not in uids and isinstance(wanted_uid, int):
            stored = _describe_progress_endpoint(client, str(book_id)) or {}
            percent = stored.get("progress")
            if isinstance(percent, (int, float)):
                mapped, mapped_percent = book_context.map_percent_to_chapter(chapters, percent)
                print(f"[probe] 映射结果：{percent}% → 章节 {mapped.get('chapterUid')}"
                      f"（{mapped_percent}%，标题 {str(mapped.get('title'))[:20]}）", flush=True)
        return
    print("[probe] 目录里没有这本书", flush=True)


def run(client, reference):
    """打印一份结构报告并返回退出码；不修改任何服务端状态。"""
    url = book_context.reader_url(reference)
    response = client.get(url, headers={"Cache-Control": "no-cache", "Pragma": "no-cache"})
    print(f"[probe] reader HTTP {response.status_code}，{len(response.text)} 字节", flush=True)
    marker = re.search(r"window\.__INITIAL_STATE__\s*=\s*", response.text)
    if marker is None:
        print("[probe] 没有 __INITIAL_STATE__：多半是登录态失效", flush=True)
        return 1
    state, _ = json.JSONDecoder().raw_decode(response.text[marker.end():])
    print(f"[probe] state keys：{sorted(state.keys())[:40]}", flush=True)
    reader = state.get("reader") or {}
    print(f"[probe] reader.progress 类型：{type(reader.get('progress')).__name__}", flush=True)
    print(f"[probe] reader.progress：{_json(_position(reader.get('progress')))}", flush=True)
    print(f"[probe] reader.currentChapter：{_json(_position(reader.get('currentChapter')), 200)}", flush=True)
    print(f"[probe] reader.currentSectionIdx：{_json(reader.get('currentSectionIdx'))}", flush=True)
    print(f"[probe] psvts 有无：{bool(reader.get('psvts'))}，token 有无：{bool(reader.get('token'))}", flush=True)
    info = reader.get("bookInfo") or {}
    print(f"[probe] bookInfo keys：{sorted(info.keys())}", flush=True)
    print(f"[probe] bookInfo.finished：{_json(info.get('finished'))}，finishReading：{_json(info.get('finishReading'))}", flush=True)
    print(f"[probe] chapterInfos 数量：{len(reader.get('chapterInfos') or [])}", flush=True)
    book = state.get("book") or {}
    if isinstance(book, dict) and book:
        print(f"[probe] state.book：{_json(_position(book), 240)}", flush=True)
    live = _describe_progress_endpoint(client, str(info.get("bookId") or reference))
    _describe_catalog(client, str(info.get("bookId") or reference), (live or {}).get("chapterUid"))
    _trial_time_only_read(client, reader, str(info.get("bookId") or reference))
    return 0

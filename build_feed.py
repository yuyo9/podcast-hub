#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
podcast-hub —— 抓公开榜单 / 指定节目，合并成一个「总订阅」RSS。

两种数据来源，可混用：
  1) lists：抓苹果播客的公开排行榜（总榜或分类榜），自动发现节目
  2) shows：手动指定节目（写 feed 地址，或只写名字让脚本自己去查）

用法：
    python build_feed.py            生成 feed.xml
    python build_feed.py --check    只体检各源能否抓到，不写 feed

整个流程只用标准库，任何机器 / GitHub Actions 上都能直接跑。
"""

import json
import re
import sys
import html
import time
import socket
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime, format_datetime
from urllib.request import Request, urlopen
from urllib.parse import quote
from xml.sax.saxutils import escape
from concurrent.futures import ThreadPoolExecutor, as_completed

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

CONFIG_FILE = "sources.json"
OUTPUT_FILE = "feed.xml"
STATUS_FILE = "status.json"

TOP_BASE = "https://itunes.apple.com/cn/rss/toppodcasts"
LOOKUP = "https://itunes.apple.com/lookup"


# --------------------------------------------------------------------------
# 基础工具
# --------------------------------------------------------------------------

def localname(tag):
    return tag.rsplit("}", 1)[-1].lower()


def strip_html(text, limit=400):
    if not text:
        return ""
    text = re.sub(r"<script.*?</script>", " ", text, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def parse_date(value):
    if not value:
        return None
    value = value.strip()
    try:
        dt = parsedate_to_datetime(value)
    except Exception:
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except Exception:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def http_get(url, timeout=25, retries=2, accept="*/*"):
    last = None
    for attempt in range(retries + 1):
        try:
            req = Request(url, headers={"User-Agent": UA, "Accept": accept})
            with urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as exc:          # noqa: BLE001
            last = exc
            if attempt < retries:
                time.sleep(1.2 * (attempt + 1))
    raise last


def fetch_json(url):
    return json.loads(http_get(url, accept="application/json,text/javascript,*/*")
                      .decode("utf-8", "ignore"))


# --------------------------------------------------------------------------
# 来源一：公开排行榜
# --------------------------------------------------------------------------

def discover_list(limit=30, genre=None):
    """抓苹果播客公开榜单 -> [{name, feed, author, artwork}]"""
    if genre:
        url = "%s/limit=%d/genre=%s/json" % (TOP_BASE, limit, genre)
    else:
        url = "%s/limit=%d/json" % (TOP_BASE, limit)

    data = fetch_json(url)
    entries = data.get("feed", {}).get("entry", [])
    ids, names, arts = [], {}, {}
    for e in entries:
        pid = str(e.get("id", {}).get("attributes", {}).get("im:id", "")).strip()
        if not pid:
            continue
        ids.append(pid)
        names[pid] = e.get("im:name", {}).get("label", "")
        images = e.get("im:image") or []
        if images:
            arts[pid] = images[-1].get("label", "")

    shows = []
    for i in range(0, len(ids), 40):
        chunk = ids[i:i + 40]
        resp = fetch_json("%s?id=%s&entity=podcast&country=cn" % (LOOKUP, ",".join(chunk)))
        for row in resp.get("results", []):
            feed = row.get("feedUrl")
            if not feed:
                continue
            cid = str(row.get("collectionId", ""))
            shows.append({
                "name": names.get(cid) or row.get("collectionName", ""),
                "feed": feed,
                "author": row.get("artistName", ""),
                "artwork": row.get("artworkUrl600") or arts.get(cid, ""),
            })
        time.sleep(0.3)
    return shows


# --------------------------------------------------------------------------
# 来源二：按名字查
# --------------------------------------------------------------------------

def itunes_search(name):
    url = ("https://itunes.apple.com/search?term=%s&entity=podcast&limit=5&country=cn"
           % quote(name))
    data = fetch_json(url)
    found = []
    for row in data.get("results", []):
        feed = row.get("feedUrl")
        if feed:
            found.append({
                "name": row.get("collectionName", ""),
                "feed": feed,
                "author": row.get("artistName", ""),
                "artwork": row.get("artworkUrl600") or row.get("artworkUrl100", ""),
            })
    return found


def resolve_show(show):
    """返回 (候选 feed 列表, (作者, 封面))。"""
    feeds = []
    if show.get("feed"):
        feeds.append(show["feed"])
    for extra in show.get("fallback_feeds", []):
        if extra not in feeds:
            feeds.append(extra)

    meta = (show.get("author", ""), show.get("artwork", ""))
    if feeds:
        return feeds, meta

    candidates = itunes_search(show["name"])
    if not candidates:
        raise RuntimeError("公开目录里没搜到这档节目")
    ordered = sorted(candidates, key=lambda c: c["name"].strip() != show["name"].strip())
    top = ordered[0]
    return [c["feed"] for c in ordered], (top["author"], top["artwork"])


def friendly_error(exc):
    """把底层异常翻译成人话，状态页直接展示。"""
    text = "%s: %s" % (type(exc).__name__, exc)
    low = text.lower()
    if "403" in text or "parseerror" in low or "syntax error" in low:
        return "源站返回 403（拒绝境外 IP），国内网络可正常抓"
    if "timed out" in low or "timeout" in low:
        return "源站响应超时"
    if "404" in text:
        return "源地址已失效（404）"
    if "no audio" in low or "没有带音频" in text:
        return "feed 里没有可播放的音频"
    return "抓取失败：%s" % type(exc).__name__


# --------------------------------------------------------------------------
# 流式解析单个 feed
# --------------------------------------------------------------------------

class Enough(Exception):
    pass


def extract_item(elem):
    node = {}
    enclosure = None
    for child in elem:
        tag = localname(child.tag)
        if tag == "enclosure":
            enclosure = child.get("url") or enclosure
            continue
        if tag == "link" and child.get("href"):
            node.setdefault("link", child.get("href"))
            continue
        text = (child.text or "").strip()
        if text and tag not in node:
            node[tag] = text

    audio = enclosure or node.get("url")
    if not audio:
        return None

    return {
        "title": strip_html(node.get("title", ""), 200) or "(无标题)",
        "link": node.get("link", ""),
        "guid": node.get("guid") or node.get("id") or audio,
        "audio": audio,
        "desc": strip_html(node.get("description") or node.get("summary")
                           or node.get("encoded") or "", 400),
        "duration": node.get("duration", ""),
        "date": parse_date(node.get("pubdate") or node.get("published")
                           or node.get("updated")),
    }


def fetch_items(url, limit=4, timeout=25):
    req = Request(url, headers={
        "User-Agent": UA,
        "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*",
    })
    items = []
    with urlopen(req, timeout=timeout) as resp:
        parser = ET.XMLPullParser(events=("end",))
        try:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                parser.feed(chunk)
                for _, elem in parser.read_events():
                    if localname(elem.tag) in ("item", "entry"):
                        item = extract_item(elem)
                        if item:
                            items.append(item)
                        elem.clear()
                        if len(items) >= limit:
                            raise Enough
        except Enough:
            pass
    items.sort(key=lambda x: x["date"] or datetime(1970, 1, 1, tzinfo=timezone.utc),
               reverse=True)
    return items[:limit]


def grab_one(show, per_show):
    """抓一档节目，返回 (记录, 条目列表)。任何异常都收敛成记录里的 error。"""
    name = show.get("name", "?")
    record = {"show": name, "ok": False, "count": 0, "feed": "", "error": "",
              "author": show.get("author", "")}
    try:
        feeds, (author, artwork) = resolve_show(show)
    except Exception as exc:                       # noqa: BLE001
        record["error"] = friendly_error(exc)
        return record, []

    last_err = None
    for feed_url in feeds:
        record["feed"] = feed_url
        try:
            items = fetch_items(feed_url, limit=per_show)
            if not items:
                raise RuntimeError("feed 里没有带音频的条目")
            for it in items:
                it["show"] = name
                it["artwork"] = artwork
            record.update(ok=True, count=len(items), error="", author=author)
            return record, items
        except Exception as exc:                   # noqa: BLE001
            last_err = exc

    record["error"] = friendly_error(last_err)
    return record, []


# --------------------------------------------------------------------------
# 输出 RSS
# --------------------------------------------------------------------------

def cdata(text):
    return "<![CDATA[%s]]>" % (text or "").replace("]]>", "]]&gt;")


def build_feed(cfg, entries):
    now = format_datetime(datetime.now(timezone.utc))
    cover = next((e["artwork"] for e in entries if e.get("artwork")), "")
    names = list(dict.fromkeys(e["show"] for e in entries))

    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<rss version="2.0" '
           'xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd" '
           'xmlns:atom="http://www.w3.org/2005/Atom">',
           "<channel>",
           "<title>%s</title>" % escape(cfg["title"]),
           "<link>%s</link>" % escape(cfg.get("site_url", "")),
           '<atom:link href="%s" rel="self" type="application/rss+xml"/>'
           % escape(cfg.get("self_url", "")),
           "<description>%s</description>" % escape(cfg.get("description", "")),
           "<language>zh-cn</language>",
           "<lastBuildDate>%s</lastBuildDate>" % now,
           "<generator>podcast-hub</generator>",
           "<itunes:author>%s</itunes:author>" % escape(cfg.get("author", "podcast-hub")),
           "<itunes:summary>%s</itunes:summary>" % escape("聚合节目：" + "、".join(names[:12])),
           "<itunes:explicit>false</itunes:explicit>"]

    if cover:
        out.append('<itunes:image href="%s"/>' % escape(cover))
        out.append("<image><url>%s</url><title>%s</title><link>%s</link></image>"
                   % (escape(cover), escape(cfg["title"]), escape(cfg.get("site_url", ""))))

    for e in entries:
        out.append("<item>")
        out.append("<title>%s</title>" % escape("【%s】%s" % (e["show"], e["title"])))
        if e["link"]:
            out.append("<link>%s</link>" % escape(e["link"]))
        out.append('<guid isPermaLink="false">%s</guid>'
                   % escape("%s::%s" % (e["show"], e["guid"])))
        if e["date"]:
            out.append("<pubDate>%s</pubDate>" % format_datetime(e["date"]))
        out.append("<description>%s</description>" % cdata(e["desc"]))
        out.append('<enclosure url="%s" type="audio/mpeg" length="0"/>' % escape(e["audio"]))
        if e["duration"]:
            out.append("<itunes:duration>%s</itunes:duration>" % escape(e["duration"]))
        out.append("<itunes:author>%s</itunes:author>" % escape(e["show"]))
        out.append("<itunes:explicit>false</itunes:explicit>")
        out.append("</item>")

    out.append("</channel>")
    out.append("</rss>")
    return "\n".join(out)


# --------------------------------------------------------------------------
# 主流程
# --------------------------------------------------------------------------

def collect_shows(cfg):
    shows, seen = [], set()

    def add(item):
        key = (item.get("name") or "").strip()
        if not key or key in seen or not item.get("feed") and not item.get("_query"):
            return
        seen.add(key)
        shows.append(item)

    for item in cfg.get("shows", []):
        add(dict(item, _query=True))

    for lst in cfg.get("lists", []):
        try:
            found = discover_list(limit=int(lst.get("limit", 30)),
                                  genre=lst.get("genre"))
            print("  榜单「%s」拿到 %d 档" % (lst.get("label", "总榜"), len(found)))
        except Exception as exc:                   # noqa: BLE001
            print("  榜单「%s」抓取失败：%s" % (lst.get("label", "总榜"), exc))
            continue
        for item in found:
            add(item)

    return shows[:int(cfg.get("max_shows", 40))]


def main(check_only=False):
    with open(CONFIG_FILE, encoding="utf-8") as fh:
        cfg = json.load(fh)

    per_show = int(cfg.get("per_show_limit", 4))
    max_items = int(cfg.get("max_items", 80))

    print("收集节目…")
    shows = collect_shows(cfg)
    print("共 %d 档，开始抓取（%d 并发）…\n" % (len(shows), cfg.get("workers", 8)))

    results, entries = {}, []
    with ThreadPoolExecutor(max_workers=int(cfg.get("workers", 8))) as pool:
        futures = {pool.submit(grab_one, s, per_show): s for s in shows}
        for fut in as_completed(futures):
            show = futures[fut]
            try:
                record, items = fut.result()
            except Exception as exc:               # noqa: BLE001
                record = {"show": show.get("name", "?"), "ok": False, "count": 0,
                          "feed": "", "error": friendly_error(exc)}
                items = []
            results[show.get("name", "?")] = record
            entries.extend(items)
            if record["ok"]:
                print("  [OK]   %-22s %2d 条" % (record["show"], record["count"]))
            else:
                print("  [FAIL] %-22s %s" % (record["show"], record["error"]))

    status = [results[s["name"]] for s in shows if s["name"] in results]

    entries.sort(key=lambda x: x["date"] or datetime(1970, 1, 1, tzinfo=timezone.utc),
                 reverse=True)
    entries = entries[:max_items]

    ok = sum(1 for s in status if s["ok"])
    print("\n合并条目：%d   成功源：%d/%d" % (len(entries), ok, len(status)))

    payload = {"generated_at": datetime.now(timezone.utc).isoformat(),
               "total_items": len(entries),
               "ok_sources": ok,
               "total_sources": len(status),
               "shows": status}
    with open(STATUS_FILE, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)

    if check_only:
        return

    with open(OUTPUT_FILE, "w", encoding="utf-8") as fh:
        fh.write(build_feed(cfg, entries))
    print("已写出 %s 和 %s" % (OUTPUT_FILE, STATUS_FILE))


if __name__ == "__main__":
    socket.setdefaulttimeout(30)
    main(check_only="--check" in sys.argv)

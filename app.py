#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
podcast-hub 的常驻服务版。

启动后：
    /                状态页（源是否正常、最新条目）
    /feed.xml        订阅地址，直接粘进任何播客客户端
    /status.json     源状态
    /refresh         手动触发一次抓取

后台每 30 分钟自动重建一次 feed。
"""

import os
import sys
import time
import threading
import traceback

from flask import Flask, send_file, jsonify, redirect

import build_feed

BASE = os.path.dirname(os.path.abspath(__file__))
REFRESH_SECONDS = int(os.environ.get("REFRESH_SECONDS", "1800"))

app = Flask(__name__, static_folder=None)
_lock = threading.Lock()
_state = {"last_run": 0, "last_ok": None, "running": False}


def refresh():
    if not _lock.acquire(blocking=False):
        return False
    _state["running"] = True
    try:
        build_feed.main()
        _state["last_ok"] = True
    except Exception:                                  # noqa: BLE001
        traceback.print_exc()
        _state["last_ok"] = False
    finally:
        _state["last_run"] = int(time.time())
        _state["running"] = False
        _lock.release()
    return True


def scheduler():
    while True:
        time.sleep(REFRESH_SECONDS)
        refresh()


def _file(name, mimetype):
    path = os.path.join(BASE, name)
    if not os.path.exists(path):
        return None
    return send_file(path, mimetype=mimetype, max_age=0)


@app.route("/")
def home():
    page = _file("index.html", "text/html; charset=utf-8")
    return page if page else "index.html 不存在"


@app.route("/feed.xml")
def feed():
    if not os.path.exists(os.path.join(BASE, "feed.xml")):
        refresh()
    resp = _file("feed.xml", "application/rss+xml; charset=utf-8")
    if resp is None:
        return jsonify({"error": "feed 尚未生成"}), 503
    return resp


@app.route("/all.xml")
def feed_alias():
    return redirect("/feed.xml", code=302)


@app.route("/status.json")
def status():
    resp = _file("status.json", "application/json; charset=utf-8")
    return resp if resp else (jsonify({"error": "尚未生成"}), 503)


@app.route("/healthz")
def healthz():
    return jsonify({
        "ok": os.path.exists(os.path.join(BASE, "feed.xml")),
        "running": _state["running"],
        "last_run": _state["last_run"],
        "last_ok": _state["last_ok"],
    })


@app.route("/refresh")
def manual_refresh():
    started = refresh()
    return jsonify({"started": started, "last_ok": _state["last_ok"]})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", sys.argv[1] if len(sys.argv) > 1 else 8080))

    # 首次启动同步生成一次，避免第一次访问没有文件
    if not os.path.exists(os.path.join(BASE, "feed.xml")):
        print("首次启动，先生成 feed …")
        refresh()

    threading.Thread(target=scheduler, daemon=True).start()
    print("服务已启动：http://0.0.0.0:%d" % port)
    app.run(host="0.0.0.0", port=port, debug=False, use_reloader=False)

# 播客总订阅 · 完整日志

> 创建时间：2026-12-14

## 核心地址

| 用途 | 地址 |
|---|---|
| **订阅地址**（粘进播客客户端） | `https://yuyo9.github.io/podcast-hub/feed.xml` |
| 状态页 | `https://yuyo9.github.io/podcast-hub/` |
| GitHub 仓库 | `https://github.com/yuyo9/podcast-hub` |
| 编辑配置 | `https://github.com/yuyo9/podcast-hub/edit/main/sources.json` |

## GitHub 一次性配置（已完成）

1. **Settings → Actions → General → Workflow permissions** → Read and write
2. **Settings → Pages** → Source → Deploy from a branch → `main` → `/ (root)`
3. **Actions → update-feed → Run workflow**（手动触发过一次，之后自动每 6 小时跑）

## 当前数据

| 指标 | 值 |
|---|---|
| 手动指定节目 | 42 档 |
| 成功抓取 | 35 档 |
| 合并条目 | 105 条 |
| 每档取最新 | 3 条 |
| 上限 | 60 档 / 180 条 |
| 自动更新 | 每 6 小时（北京时间 09/15/21/03） |

## sources.json 关键参数

```json
{
  "max_shows": 60,       // 最多抓多少档
  "max_items": 180,      // feed 最多保留多少条
  "per_show_limit": 3,   // 每档取最新几条
  "workers": 8,          // 并发数
  "lists": [{ "label": "中文播客总榜", "limit": 30 }],
  "shows": [ /* 42 档手动指定 */ ]
}
```

## 怎么加节目

在 `sources.json` 的 `shows` 数组里加一行：

```json
{"name": "节目名", "feed": "RSS地址", "author": "作者"}
```

只填名字也行，脚本会自动去苹果播客目录查 feed：

```json
{"name": "节目名"}
```

## 怎么改抓取范围

| 改什么 | 改哪里 |
|---|---|
| 榜单取前几名 | `lists[].limit` |
| 每档取几条 | `per_show_limit` |
| 总条目上限 | `max_items` |
| 加分类榜单 | `lists` 里加 `{"label":"喜剧","genre":1304,"limit":10}` |

分类编号：1303 艺术、1304 喜剧、1305 教育、1309 儿童、1318 科技、1321 商业

## 已知限制

1. **小宇宙源（feed.xyzfm.space）在 GitHub Actions 上会 403**——因为 Actions 服务器在境外。当前有 2 档（岩中花述、西西弗高速）会失败，国内网络正常。
2. **荔枝播客不对外提供 RSS**，无法接入。
3. 定时任务 60 天无活动会被暂停，但本仓库每 6 小时自动 commit，不会触发。

## 数据来源

1. 苹果播客中文总榜（公开接口，无需 key）
2. [saveweb/rss-list](https://github.com/saveweb/rss-list) 项目的 OPML 播客列表
3. 手动查找的各节目 feed 地址

## 项目文件

| 文件 | 作用 |
|---|---|
| `build_feed.py` | 抓取+合并+生成 feed.xml |
| `app.py` | 可选常驻 HTTP 服务（自带 30 分钟刷新） |
| `sources.json` | 配置文件（改这里调整节目范围） |
| `index.html` | 状态页 |
| `feed.xml` | 订阅源文件（生成物） |
| `status.json` | 各节目抓取结果 |
| `.github/workflows/update-feed.yml` | 定时任务（每 6 小时） |
| `README.md` | 完整文档 |

## 备选部署方式

1. **GitHub Pages**（当前方案，免费稳定）
2. **自己的服务器**：`pip install flask && python app.py 8080`
3. **只生成一次**：`python build_feed.py`

## 本地仓库位置

`/workspace/podcast-hub/`

## 同类项目参考

- [saveweb/rss-list](https://github.com/saveweb/rss-list) — 中文播客 RSS 列表（OPML）
- [MarsperL/RssWe](https://github.com/MarsperL/RssWe) — GitHub Actions RSS 阅读器
- [statou666/lastcast](https://github.com/statou666/lastcast) — 自托管播客管理器

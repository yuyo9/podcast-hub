# podcast-hub · 播客总订阅

抓取**公开榜单**，把每档节目的最新单集合并成**一个** RSS 地址。播客客户端只订阅这一个链接，所有节目的更新都会出现在里面。

> 为什么需要它：RSS 的粒度是「一档节目 = 一个 feed」，平台不会提供「全站总订阅」。想让一个地址覆盖多档节目，只能自己在中间加一层聚合。这个仓库就是那一层。

## 目录结构

```
podcast-hub/
├── sources.json                     # 数据源配置：榜单 + 手动指定节目
├── build_feed.py                    # 抓取 + 合并 + 生成 feed.xml
├── app.py                           # 可选：常驻 HTTP 服务（自带定时刷新）
├── index.html                       # 状态页
├── feed.xml                         # 生成物，就是订阅地址指向的文件
├── status.json                      # 每档节目的成功/失败情况
└── .github/workflows/update-feed.yml # 定时任务（每 6 小时）
```

## 三种用法

### 方式一：GitHub 托管（推荐，免费、稳定）

1. 新建一个仓库（建议公开，私有仓库 Pages 需付费），把本目录全部文件传上去，**注意 `.github/` 是隐藏目录，要一起传**。
2. 仓库 **Settings → Actions → General → Workflow permissions**，选 **Read and write permissions**，保存。这步不做，定时任务没权限把更新提交回来。
3. **Settings → Pages**，Source 选 `Deploy from a branch`，分支选 `main`、目录选 `/ (root)`，保存。
4. 打开 **Actions** 标签页，选中 `update-feed`，点 `Run workflow` 跑一次。
5. 等 1 分钟，订阅地址就是：

```
https://<你的用户名>.github.io/<仓库名>/feed.xml
```

之后每 6 小时自动更新一次，无需服务器。

### 方式二：自己的服务器 / NAS

```bash
pip install flask
python app.py 8080        # 常驻，每 30 分钟自动重建
```

对外暴露后，订阅地址是 `http://你的域名:8080/feed.xml`。
不想常驻也行，用 cron 每天跑一次 `python build_feed.py`，把 `feed.xml` 丢到任意静态空间。

### 方式三：只生成一次

```bash
python build_feed.py      # 生成 feed.xml
python build_feed.py --check   # 只体检各节目能不能抓到
```

把 `feed.xml` 上传到任意可访问的地方即可。

## 数据来源

配置写在 `sources.json`，两种来源可以混用：

**1. 公开榜单（默认开启）**——自动发现节目，不用一个个填：

```json
"lists": [
  { "label": "中文播客总榜", "limit": 30 },
  { "label": "喜剧类", "genre": 1304, "limit": 10 }
]
```

`limit` 是取榜单前几名；`genre` 是苹果播客的分类编号（1303 艺术、1304 喜剧、1305 教育、1309 儿童与家庭、1318 科技、1321 商业）。脚本先拿榜单，再批量查每个节目的 feed 地址，不需要任何 API key。

**2. 手动指定节目**——想确保某几档一定进来，就写在 `shows` 里。

## 怎么加节目

编辑 `sources.json` 的 `shows` 数组，**只需要填名字**，脚本会自动去苹果公开目录里找它的 feed：

```json
{ "name": "随机波动" }
```

也可以直接写 feed 地址（更快、更准），或者加一个备用源：

```json
{
  "name": "忽左忽右",
  "feed": "https://feed.xyzfm.space/cv4bkgpuglwp",
  "fallback_feeds": ["https://www.ximalaya.com/album/12817863.xml"]
}
```

`fallback_feeds` 的作用：主源抓不到时自动换下一个。上面的例子就是主源被限流时改用喜马拉雅镜像。

其他可调参数：

| 字段 | 作用 |
|---|---|
| `max_items` | 总 feed 最多保留多少条（默认 60） |
| `per_show_limit` | 每档节目取最近几集（默认 6） |
| `title` / `description` | 订阅源在客户端里显示的名字和简介 |

## 关于抓取失败

`status.json` 会记录每档节目的结果。常见两种失败：

- **`ParseError ... 返回的不是 XML`**：源站对请求方返回了网页（403 或验证页）。最常见的是小宇宙的 `feed.xyzfm.space` 对海外 IP 直接 403 —— 在境外服务器上跑，这类节目会整批失败；在国内网络或国内服务器上跑则正常。临时办法是给该节目配一个国内平台的镜像源（见上面的 `fallback_feeds`）。
- **`timed out`**：源站太慢。脚本只读前几条就断开，正常不会触发。

单档失败不影响其他节目，feed 照样生成。

## 说明

- 只在本地/自己的服务器上聚合**公开的播客 feed**，不破解平台接口、不搬运付费内容。
- 节目音频与简介版权归各播客创作者所有，本工具只做订阅聚合，不重新分发内容。
- 荔枝、喜马拉雅这类平台不对外提供「全站 feed」，所以无法一键订阅「整个平台」；本方案是按其节目逐个接入。

# 潇洒本地包 → 远程接口（多线路加速 + 仓库每日自动更新）

不用再下载本地包：把包里所有"只能在本地用"的引用改成绝对直链，壳子直接用 HTTP 拉。
每条链接都带**加速头**，并且同一个仓库里同时生成 4 条线路，主线路挂了换一个文件就行。

## 订阅地址

```
主线路（gh-proxy.org）  {BASE}/api.json
备用线路               {BASE}/api.ghproxycom.json   {BASE}/api.ghproxynet.json   {BASE}/api.direct.json
多仓（同上，各自一份）  {BASE}/多仓.json  {BASE}/多仓.ghproxycom.json …
```

`BASE` 是加速头 + 源站 raw 前缀，例如：

```
https://gh-proxy.org/https://raw.githubusercontent.com/<账号>/<仓库>/main/api.json
```

## 加速头怎么生效

`最终地址 = 加速前缀 + "/" + 源站 raw 地址 + "/" + 相对路径`

| 线路名 | 前缀 | 生成的文件 |
|---|---|---|
| `ghproxyorg`（主） | `https://gh-proxy.org` | `api.json` / `多仓.json` |
| `ghproxycom` | `https://gh-proxy.com` | `api.ghproxycom.json` / `多仓.ghproxycom.json` |
| `ghproxynet` | `https://ghproxy.net` | `api.ghproxynet.json` / `多仓.ghproxynet.json` |
| `direct` | 空（直连） | `api.direct.json` / `多仓.direct.json` |

> `ghfast.top` 已失效，已从默认线路里移除。

六个分组的子接口也按线路各生成一份：`影视/api.json`、`影视/api.ghproxyorg.json` …
**spider.jar、js、py、json、XYQHiker 只存一份**，四条线路共用同一批文件，仓库不会膨胀。

> 加速头只对 **GitHub raw**（`raw.githubusercontent.com`）有效。
> 仓库在 **Gitee** 时不要套加速头（Gitee 国内直连本来就快，套了反而不通），直接 `--lines "direct="`。

## 三步上线

1. 把占位换成你的源站前缀（当前文件里是 `xueyang1985/xs`）：

   ```bash
   BASE_URL=https://raw.githubusercontent.com/<账号>/<仓库>/main
   python3 scripts/build_remote.py \
     --pkg ./upstream_pkg/TVBoxOSC \
     --base-url "$BASE_URL" \
     --lines "ghproxyorg=https://gh-proxy.org,ghproxycom=https://gh-proxy.com,ghproxynet=https://ghproxy.net,direct=" \
     --out .
   ```

   想换主线路只改 `--lines` 的顺序：**第一个就是 `api.json`**。

2. 首次导入上游包：

   ```bash
   BASE_URL=... LINES="..." python3 scripts/sync_upstream.py --zip 潇洒，20261109.zip --version 20261109
   ```

3. 开每日自动更新（三选一）：

   | 方式 | 适用 | 说明 |
   |---|---|---|
   | Gitee Go 流水线 | 仓库在 Gitee | 国内出口，能直连上游；跑 `python3 scripts/sync_upstream.py` |
   | GitHub Actions | 仓库在 GitHub | `.github/workflows/sync.yml` 已配好 `BASE_URL` / `LINES`；但 runner 是**海外出口**，拉上游会 403（实测），需国内代理/自建 runner 或可达镜像 |
   | 本机 / 常开设备 crontab | 任意 | `30 4 * * * cd /path/to/repo && ./scripts/daily_sync.sh >> sync.log 2>&1` |

## 每天更新时发生了什么

```
读上游 version.txt ──> 和 upstream_version.txt 比对
      │ 没变 → 退出（不提交）
      ↓ 变了
清单里挑"单线路"的 zip → 下载 → 校验 → 解到 upstream_pkg/TVBoxOSC
      ↓
build_remote.py：覆盖资源 + 按 4 条线路重写 api.json / api.<线路>.json / 多仓*.json（带缺失自检）
      ↓
git commit + push
```

失败只告警、保持上一版可用。

## 转换规则

| 原值 | 转成 |
|---|---|
| `"spider": "./spider.jar"` | `加速头/源站/spider.jar` |
| `"api": "./py/红果短剧.py"` | `加快推进/源站/py/红果短剧.py` |
| `"ext": "./XYQHiker/剧圈影视.json"` | 同上，按所在目录补前缀 |
| 分组里的 `./js/drpy2.min.js`、`./json/*.json` | `加速头/源站/<分组>/js|json/…` |
| 分组的 `clan://localhost/…`、子 spider `127.0.0.1:9978/file/…` | 统一成 `加速头/源站/spider.jar` |
| `logo: 127.0.0.1:9978/file/TVBox/logo.png` | 删除（远程没有这个本地文件） |
| `ext.cookie: …/bili_cookie.txt` | 删除（B 站登录态要用户自己在壳里贴） |
| `wallpaper/danmaku: 127.0.0.1:9978/proxy?…` | 保留（壳自带代理，不是本地文件） |

## 加速头实测（本机 2026-12-21，抓 `raw.githubusercontent.com` 的 README）

| 前缀 | 结果 | 耗时 |
|---|---|---|
| `https://gh-proxy.org` | 200，内容正确 | 0.83 s |
| `https://gh-proxy.com` | 200，内容正确 | 0.93 s |
| `https://ghproxy.net` | 200，内容正确 | 6.4 s |
| `https://ghfast.top` | **已失效，不再使用** | — |

主线路用 `gh-proxy.org`（实测最快）。哪天它也不行了，直接把壳子里的地址换成 `api.ghproxycom.json`，不用等重新生成；三条都挂就用 `api.direct.json` 直连兜底。

## 稳定性 / 易失效点

- **上游 403**：`9877.kstore.space` 按出口 IP 放行，海外 IP 一律 `access denied by file access rule`。每日任务必须跑在国内出口。
- **加速服务本身会挂**：这类公益代理经常限速/掉线，所以保留 4 条线路 + `direct` 兜底。
- **加速头对大文件不友好**：1.9 MB 的 `spider.jar` 走代理可能比直连慢，壳子缓存的 jar 建议清一次再换线路。
- **Gitee 不能套加速头**（上面说过），仓库在 Gitee 就只留 `direct`。
- **上游换目录/字段**：脚本按 `./` 前缀改写，`./py`→`./js` 不用改代码；换顶层目录名有兜底查找。
- **上游停更**：仓库保持最后一版，接口照常可用。

## 验证清单

1. 无痕 GET：`api.json`、`api.ghproxyorg.json`、`多仓.json`、`spider.jar`、`影视/api.json` 都有内容。
2. `grep -c '"./' api.json` 为 0；`grep -o 'https://[^"]*spider.jar' api.json` 应带加速头。
3. 再把 `api.json` 里 `gh-proxy.org` 换成 `gh-proxy.com` 请求一次，200 说明备用线路也是通的。
4. 壳子里粘 `api.json`（或备用线路），能加载 114 个站点，点 `csp_` 站点能出内容 → spider.jar 通过加速头下载成功。
5. 隔天看仓库有无 `sync: 接口 xxxx` 提交；没有就看日志是不是上游 403。

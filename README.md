# 潇洒 · 纯远程接口

把「潇洒」本地包每天自动转成**纯远程接口**：电视盒子/手机影视壳只填一个 URL 就能用，不用下载本地包，上游发新版也不用重新装。

当前接口版本：**12.21**（见 `upstream_version.txt`），111 个站点 / 1 个直播 / 9 个解析。

---

## 一、盒子怎么填

四条线路内容完全一样，只是走的加速通道不同：

| 线路 | 接口地址 |
|---|---|
| **主线路（推荐）** | `https://gh-proxy.org/https://raw.githubusercontent.com/xueyang1985/xs/main/api.json` |
| 备用 1 | `https://gh-proxy.com/https://raw.githubusercontent.com/xueyang1985/xs/main/api.json` |
| 备用 2 | `https://ghproxy.net/https://raw.githubusercontent.com/xueyang1985/xs/main/api.json` |
| 直连（国内偏慢，只当兜底） | `https://raw.githubusercontent.com/xueyang1985/xs/main/api.json` |

对应仓库文件：`api.json`（主线路）、`api.ghproxycom.json`、`api.ghproxynet.json`、`api.direct.json`。

用法：TVBox / 影视仓 / OK影视类壳 → 设置 → 配置地址，粘贴上面任意一条即可。

---

## 二、文件说明

| 路径 | 作用 |
|---|---|
| `api.json` / `api.<线路>.json` | 各线路的接口配置，只有几十 KB |
| `spider.jar` | 爬虫，全站共用一份（约 1.7 MB） |
| `js/` `py/` `json/` `XYQHiker/` | 站点脚本与配置，接口里引用的是绝对地址 |
| `upstream_version.txt` | 当前同步到的上游版本号 |
| `scripts/sync_upstream.py` | 拉上游 → 调 `build_remote.py` 重建接口 |
| `scripts/build_remote.py` | 把本地包翻译成多线路远程接口 |
| `.github/workflows/sync.yml` | 每天自动同步的流水线 |

`spider.jar` 的地址会带 `?v=版本号`，版本一变 URL 就变，壳子才会重新下载新 jar——这是更新的关键，别手工去掉。

---

## 三、自动更新怎么跑

- **每天北京时间 04:30 和 16:00 各一次**（UTC `30 20 * * *`、`0 8 * * *`）。16:00 那趟是兜底，已是最新就秒退，不会产生空提交。
- 流程：读 `https://9877.kstore.space/version.txt` → 和 `upstream_version.txt` 比对 → 不同才下载上游 zip → 解包 → 重建四条线路 → 自动提交（提交信息 `sync: 接口 <版本>`）。
- 拉不到上游会**报红**（`::error::` + 非零退出），不会出现「绿勾但其实没同步」。
- 手动触发：Actions → `sync-local-package` → Run workflow；勾 **force** 可强制重建（版本没变也重新生成，顺便清理仓库里的旧文件）。

---

## 四、怎么验证是不是最新的

```bash
# 1. 仓库记录的版本
curl -s https://raw.githubusercontent.com/xueyang1985/xs/main/upstream_version.txt

# 2. 接口里 spider 的 ?v= 是否一致
curl -s https://raw.githubusercontent.com/xueyang1985/xs/main/api.json | head -3

# 3. 上游当前版本（必须带 okhttp UA，否则 403）
curl -s -A "okhttp/3.12.0" https://9877.kstore.space/version.txt
```

三处版本号一致 = 已是最新；不一致就去 Actions 看那次运行为什么红了。

---

## 五、容易踩的坑（改动脚本前务必看）

1. **上游只认 `okhttp` UA**：用浏览器 UA 请求 `9877.kstore.space` 一律 `403 access denied by file access rule`。脚本里的 `UA = "okhttp/3.12.0"` 不要改。
2. **清单里的下载地址带中文**：`https://www.四次元.com/单线路.zip`，`urllib` 直接请求会抛 `UnicodeEncodeError`。脚本用 `norm_url()` 做域名 punycode + 路径百分号编码，绕开这个坑。
3. **三条 gh-proxy 线路是第三方加速**，会失效。失效就换另一条或走直连（直连国内首次要十几秒，仅作兜底）。
4. **GitHub 定时任务在仓库连续 60 天没有提交时会被自动停用**。上游长期不更新的话，记得偶尔手动 Run workflow 一次。
5. **上游换包型**：当前上游是「单线路包」（包里只有 `tvbox/`，没有 `本地仓/` 分类），所以仓库里**没有**分类目录和 `多仓.json`。若哪天上游改回带分类的多仓包，脚本会自动恢复 `影视/` 等分类目录和 `多仓*.json`，不用改代码。

---

## 六、手动救急（GitHub 挂了也能更新）

```bash
git clone https://github.com/xueyang1985/xs && cd xs
BASE_URL=https://raw.githubusercontent.com/xueyang1985/xs/main \
LINES="ghproxyorg=https://gh-proxy.org,ghproxycom=https://gh-proxy.com,ghproxynet=https://ghproxy.net,direct=" \
python3 scripts/sync_upstream.py
# 有变化再 git add -A && git commit && git push
```

上游临时不可用时，也可以直接喂一个包：

```bash
python3 scripts/sync_upstream.py --zip "潇洒，20261221.zip" --version 12.21
```

---

仅供自用，接口内容来自上游「潇洒」本地包，脚本负责翻译成远程形式并加多线路加速。

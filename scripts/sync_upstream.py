#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
每天跑一次：拉上游（潇洒/奇奇乐那套）的最新本地包，解到 upstream_pkg/，
再调用 build_remote.py 重新生成远程接口。

上游没更新 → 什么都不做、正常退出（不会产生空提交）。
上游拉不到（403/超时/域名搬家）→ 报红（::error:: + exit 1），仓库保持上一版可用。
所有网络请求默认 60 秒超时，失败自动重试 2 次（共 3 次，间隔 5/10 秒），
避免上游偶发抖动把整趟定时任务打成红叉。

用法：
  # 正常同步（仓库 Actions 里就是这么跑）
  BASE_URL=https://gitee.com/<账号>/<仓库>/raw/master python3 scripts/sync_upstream.py

  # 手动喂一个包（临时救急/首次导入）
  python3 scripts/sync_upstream.py --zip 潇洒，20261109.zip --version 20261109

环境变量：
  BASE_URL             必填，仓库 raw 前缀
  UPSTREAM_VERSION     版本号地址，默认 https://9877.kstore.space/version.txt
  UPSTREAM_MANIFEST    清单地址，默认 https://9877.kstore.space/single.json
  LINES               加速线路，默认 direct=；例 "ghproxyorg=https://gh-proxy.org,ghproxycom=https://gh-proxy.com,direct="
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time as _time
import zipfile
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit, urlunsplit, quote

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG_DIR = os.path.join(ROOT, "upstream_pkg")
STATE = os.path.join(ROOT, "upstream_version.txt")
HISTORY = os.path.join(ROOT, "发版记录.tsv")     # 每次同步追加一行，用来积累上游发版时间规律
CST = timezone(timedelta(hours=8))

# 上游（kstore）按 UA 放行：浏览器 UA 会 403，okhttp 才给文件
UA = "okhttp/3.12.0"
HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
}


def norm_url(url):
    """把带中文/空格的 URL 归一化成 ASCII（域名转 punycode，路径做百分号编码）。"""
    parts = urlsplit(url.strip())
    host = parts.hostname or ""
    try:
        host_enc = host.encode("idna").decode("ascii")
    except Exception:
        host_enc = host
    netloc = host_enc
    if parts.port:
        netloc = "%s:%d" % (netloc, parts.port)
    path = quote(parts.path, safe="/%")
    query = quote(parts.query, safe="=&%+")
    return urlunsplit((parts.scheme, netloc, path, query, ""))


RETRIES = 3        # 每个地址最多请求 3 次（1 次 + 2 次重试）
BACKOFF = 5        # 重试间隔（秒），第 1 次等 5 秒，第 2 次等 10 秒


def http_get(url, timeout=60, retries=RETRIES):
    """GET 一个地址；超时/连接失败自动退避重试，全部失败才把异常抛出去。

    404/403 这类明确的「文件没了/被拒」不重试——重试也还是那个结果，白等 15 秒。
    """
    last = None
    for i in range(1, max(1, retries) + 1):
        try:
            req = urllib.request.Request(norm_url(url), headers=HEADERS)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            last = e
            if e.code not in (408, 429) and 400 <= e.code < 500:
                raise                      # 4xx 直接放弃，不进重试
            if i < retries:
                wait = BACKOFF * i
                print("⚠️ 第 %d 次请求失败（%s）：%s —— %d 秒后重试"
                      % (i, url, e, wait))
                _time.sleep(wait)
        except Exception as e:
            last = e
            if i < retries:
                wait = BACKOFF * i
                print("⚠️ 第 %d 次请求失败（%s）：%s —— %d 秒后重试"
                      % (i, url, e, wait))
                _time.sleep(wait)
    raise last


def read_state():
    if os.path.exists(STATE):
        with open(STATE, encoding="utf-8") as f:
            return f.read().strip()
    return ""


def write_state(v):
    with open(STATE, "w", encoding="utf-8") as f:
        f.write(v.strip() + "\n")


def fmt_cst(dt):
    return dt.astimezone(CST).strftime("%Y-%m-%d %H:%M")


def http_head(url, timeout=30, retries=2):
    """只取响应头；返回 (Last-Modified 原文, Content-Length)。失败返回 (None, None)。"""
    for i in range(1, max(1, retries) + 1):
        try:
            req = urllib.request.Request(norm_url(url), headers=HEADERS, method="HEAD")
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.headers.get("Last-Modified"), r.headers.get("Content-Length")
        except urllib.error.HTTPError as e:
            if e.code not in (408, 429) and 400 <= e.code < 500:
                return None, None
            if i < retries:
                _time.sleep(BACKOFF * i)
        except Exception:
            if i < retries:
                _time.sleep(BACKOFF * i)
    return None, None


def log_history(version, zip_url, zip_bytes):
    """把这次同步的版本、发现时间、上游包真实上传时间追加到 发版记录.tsv。

    上游不提供发布时间，只能靠 zip 的 Last-Modified 反推；拿不到就写「未知」。
    """
    lm_raw, _ = http_head(zip_url)
    pub = None
    if lm_raw:
        try:
            pub = parsedate_to_datetime(lm_raw)
        except Exception:
            pub = None
    row = [version,
           fmt_cst(datetime.now(timezone.utc)),
           fmt_cst(pub) if pub else "未知",
           str(len(zip_bytes)),
           zip_url]
    exists = os.path.exists(HISTORY)
    with open(HISTORY, "a", encoding="utf-8", newline="\n") as f:
        if not exists:
            f.write("版本\t发现时间(北京)\t上游包上传时间(北京)\t包大小(字节)\t包地址\n")
        f.write("\t".join(row) + "\n")
    print("📝 发版记录 +1：%s｜发现 %s｜上游上传 %s" % (version, row[1], row[2]))


def pick_zip(manifest):
    """从清单里挑一个 zip：优先『单线路』组，其次任意 .zip。"""
    if isinstance(manifest, dict):        # 兼容 {"urls":[...]} 多仓格式
        return ""
    candidates = []
    for grp in manifest:
        gname = grp.get("name", "")
        for item in grp.get("list") or []:
            url = item.get("url", "")
            if url.lower().endswith(".zip"):
                score = 0
                if "单" in gname:
                    score -= 10
                if "单" in item.get("name", ""):
                    score -= 5
                candidates.append((score, url, item.get("name", "")))
    if not candidates:
        return ""
    candidates.sort(key=lambda x: x[0])
    return candidates[0][1]


def unpack(zip_path):
    """解到 upstream_pkg/，保证里面有 TVBoxOSC 目录。"""
    with zipfile.ZipFile(zip_path) as zf:
        bad = zf.testzip()
        if bad:
            sys.exit("❌ zip 校验失败：" + bad)
        names = zf.namelist()
        roots = {n.split("/")[0] for n in names if n.strip()}
    tmp = tempfile.mkdtemp()
    with zipfile.ZipFile(zip_path) as zf:
        zf.extractall(tmp)

    if "TVBoxOSC" in roots:
        src = os.path.join(tmp, "TVBoxOSC")
    else:
        # 上游偶尔会换顶层目录名，兜一层：找含 tvbox/api.json 的那层
        src = None
        for dirpath, _, files in os.walk(tmp):
            if "api.json" in files and os.path.basename(dirpath) == "tvbox":
                src = os.path.dirname(dirpath)
                break
        if src is None:
            sys.exit("❌ 包里没找到 TVBoxOSC/tvbox/api.json")

    shutil.rmtree(PKG_DIR, ignore_errors=True)
    os.makedirs(PKG_DIR, exist_ok=True)
    shutil.copytree(src, os.path.join(PKG_DIR, "TVBoxOSC"))
    shutil.rmtree(tmp, ignore_errors=True)


def build(base_url, version=""):
    lines = os.environ.get("LINES", "direct=").strip() or "direct="
    cmd = [sys.executable, os.path.join(ROOT, "scripts", "build_remote.py"),
           "--pkg", os.path.join(PKG_DIR, "TVBoxOSC"),
           "--base-url", base_url, "--lines", lines, "--out", ROOT]
    if version:
        cmd += ["--version", version]
    print("→ " + " ".join(cmd))
    rc = subprocess.call(cmd)
    if rc != 0:
        sys.exit("❌ 远程接口生成失败")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip", default="", help="离线模式：直接给一个本地包 zip")
    ap.add_argument("--version", default="", help="离线模式：配合 --zip 指定版本号")
    ap.add_argument("--force", action="store_true", help="版本号没变也强制重建")
    args = ap.parse_args()

    base = os.environ.get("BASE_URL", "").strip()
    if not base:
        sys.exit("❌ 缺 BASE_URL 环境变量（仓库 raw 前缀）")

    # ---------- 离线模式 ----------
    if args.zip:
        version = args.version or os.path.basename(args.zip)
        print("离线导入：%s（版本 %s）" % (args.zip, version))
        unpack(os.path.abspath(args.zip))
        build(base, version)
        write_state(version)
        print("✅ 完成，已记录版本 " + version)
        return

    v_url = os.environ.get("UPSTREAM_VERSION", "https://9877.kstore.space/version.txt")
    m_url = os.environ.get("UPSTREAM_MANIFEST", "https://9877.kstore.space/single.json")

    # ---------- 版本号 ----------
    try:
        remote_v = http_get(v_url).decode("utf-8", "ignore").strip().splitlines()[0].strip()
    except Exception as e:
        # 拉不到就明确报红，避免「绿勾但其实没同步」
        print("::error::取不到上游版本号（%s）：%s" % (v_url, e))
        print("   保持上一版不动，本次不提交。")
        sys.exit(1)
    local_v = read_state()
    print("上游版本：%s / 本地上次同步：%s" % (remote_v or "(空)", local_v or "(空)"))
    if not remote_v:
        print("::error::上游版本号为空")
        sys.exit(1)
    if remote_v == local_v and not args.force:
        print("✅ 已是最新，无需更新")
        return

    # ---------- 清单 → zip ----------
    try:
        manifest = json.loads(http_get(m_url).decode("utf-8", "ignore"))
    except Exception as e:
        print("::error::取不到清单（%s）：%s" % (m_url, e))
        print("   保持上一版不动。")
        sys.exit(1)
    zip_url = pick_zip(manifest)
    if not zip_url:
        print("::error::清单里没有 .zip 条目，跳过")
        sys.exit(1)
    print("下载：" + zip_url)

    fd, tmp_zip = tempfile.mkstemp(suffix=".zip")
    os.close(fd)
    data = b""
    try:
        data = http_get(zip_url, timeout=120)
        with open(tmp_zip, "wb") as f:
            f.write(data)
        print("已下载 %.2f MB" % (len(data) / 1048576.0))
        unpack(tmp_zip)
    except Exception as e:
        print("::error::下载/解包失败（%s）：%s" % (zip_url, e))
        sys.exit(1)
    finally:
        if os.path.exists(tmp_zip):
            os.remove(tmp_zip)

    build(base, remote_v)
    write_state(remote_v)
    log_history(remote_v, zip_url, data)
    print("✅ 同步完成：%s" % remote_v)


if __name__ == "__main__":
    main()

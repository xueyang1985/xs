#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
把「潇洒式本地包」转成「纯远程接口」，并一次性生成多条加速线路。

产物（同一个仓库里共存，公共资源只存一份）：

  api.json                 主线路（--lines 的第一条）
  api.<线路>.json           备用线路（每个前缀一份，只有几十 KB）
  多仓.json / 多仓.<线路>.json        ← 仅当包里带「本地仓」分类时才生成
  影视/api.json + 影视/api.<线路>.json  ← 同上，六个分组同理
  spider.jar / js / py / json / XYQHiker   ← 只存一份，各线路共用

上游若发的是「单线路包」（没有 本地仓 分类），本脚本会自动清掉仓库里
历史遗留的六个分类目录和 多仓*.json，避免旧接口一直停在老版本。

线路格式 `名称=前缀`，前缀留空表示直连；最终 URL = 前缀 + "/" + BASE_URL + "/" + 相对路径。例：
  --lines "ghproxyorg=https://gh-proxy.org,ghproxycom=https://gh-proxy.com,direct="

用法：
  python3 scripts/build_remote.py \
      --pkg ./upstream_pkg/TVBoxOSC \
      --base-url https://raw.githubusercontent.com/<账号>/<仓库>/main \
      --lines "ghproxyorg=https://gh-proxy.org,ghproxycom=https://gh-proxy.com,direct=" \
      --out .
"""

import argparse
import json
import os
import re
import shutil
import sys

GROUP_DIRS = ["影视", "动漫", "文艺", "教育", "磁力", "云盘"]
ASSET_DIRS = ["js", "py", "json", "XYQHiker"]


def load(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def dump(obj, p):
    with open(p, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")


def safe(name):
    return re.sub(r"[^0-9A-Za-z_-]+", "-", name).strip("-") or "line"


def parse_lines(spec):
    out = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        name, _, prefix = part.partition("=")
        out.append((safe(name) if name else "line%d" % (len(out) + 1),
                    prefix.strip().rstrip("/")))
    if not out:
        out = [("direct", "")]
    return out


class LineRenderer:
    """针对某一条线路（某个加速前缀）生成整套 JSON。"""

    def __init__(self, pkg, base, line_name, prefix, primary, version=""):
        self.pkg = pkg
        self.base = base.rstrip("/")
        self.prefix = prefix
        self.name = line_name
        self.primary = primary
        self.version = (version or "").strip()
        self.missing = []
        self.report = []

    @property
    def eff(self):
        """本线路的公共前缀：加速头 + 源站 raw 前缀"""
        return ("%s/%s" % (self.prefix, self.base)) if self.prefix else self.base

    def api_filename(self):
        return "api.json" if self.primary else "api.%s.json" % self.name

    def uri(self, rel, rel_dir=""):
        rel = rel.strip()
        while rel.startswith("./"):
            rel = rel[2:]
        rel = rel.lstrip("/")
        pre = (rel_dir + "/") if rel_dir else ""
        return "%s/%s%s" % (self.eff, pre, rel.replace("\\", "/"))

    def abs_url(self, rel, rel_dir, src_base):
        url = self.uri(rel, rel_dir)
        local = os.path.join(src_base, rel.lstrip("./"))
        if not os.path.exists(local):
            self.missing.append(url)
        return url

    def fix_ext(self, ext, rel_dir, site_key, src_base):
        if isinstance(ext, str):
            return self.abs_url(ext, rel_dir, src_base) if ext.startswith("./") else ext
        if isinstance(ext, dict):
            out = {}
            for k, v in ext.items():
                if not isinstance(v, str):
                    out[k] = v
                elif v.startswith("./"):
                    out[k] = self.abs_url(v, rel_dir, src_base)
                elif "127.0.0.1:9978/file/" in v:
                    self.report.append("去掉 %s.%s 的本地文件引用" % (site_key, k))
                else:
                    out[k] = v
            return out
        return ext

    def convert_api(self, src_json, out_json, rel_dir, src_base):
        data = load(src_json)

        sp = data.get("spider", "")
        if isinstance(sp, str):
            if sp.startswith("./"):
                data["spider"] = self.abs_url(sp, "", src_base)
            elif ("127.0.0.1:9978/file/" in sp or sp.startswith("clan://")
                  or "/file/" in sp):
                data["spider"] = "%s/spider.jar" % self.eff

        # 给 spider 地址带上版本参数：壳子按 URL 缓存 jar，URL 一变才会重下新 jar
        if self.version and isinstance(data.get("spider"), str) and data["spider"]:
            base_sp = data["spider"].split("?v=", 1)[0]
            data["spider"] = "%s?v=%s" % (base_sp, self.version)

        # 去掉「版本 • 信息」卡（csp_Market）：纯远程接口模式下没用，且它指向的上游清单常年 403
        if isinstance(data.get("sites"), list):
            kept = []
            for s in data["sites"]:
                if isinstance(s, dict) and s.get("api") == "csp_Market":
                    self.report.append("去掉「版本 • 信息」卡（%s）" % s.get("name", ""))
                    continue
                kept.append(s)
            data["sites"] = kept

        if isinstance(data.get("logo"), str) and "127.0.0.1:9978/file/" in data["logo"]:
            data.pop("logo")
            self.report.append("去掉 logo（壳子本地文件引用）")

        for site in data.get("sites", []):
            api = site.get("api", "")
            if isinstance(api, str) and api.startswith("./"):
                site["api"] = self.abs_url(api, rel_dir, src_base)
            if "ext" in site:
                site["ext"] = self.fix_ext(site["ext"], rel_dir, site.get("key", ""), src_base)

        if isinstance(data.get("ext"), str) and data["ext"].startswith("./"):
            data["ext"] = self.abs_url(data["ext"], rel_dir, src_base)

        dump(data, out_json)
        return data


def copy_assets(pkg, out_dir):
    shutil.copy2(os.path.join(pkg, "tvbox", "spider.jar"),
                 os.path.join(out_dir, "spider.jar"))
    for d in ASSET_DIRS:
        src = os.path.join(pkg, "tvbox", d)
        if os.path.isdir(src):
            dst = os.path.join(out_dir, d)
            shutil.rmtree(dst, ignore_errors=True)
            shutil.copytree(src, dst)
    for g in GROUP_DIRS:
        src_dir = os.path.join(pkg, "本地仓", g)
        if not os.path.isdir(src_dir):
            continue
        dst_dir = os.path.join(out_dir, g)
        shutil.rmtree(dst_dir, ignore_errors=True)
        os.makedirs(dst_dir, exist_ok=True)
        for name in os.listdir(src_dir):
            s = os.path.join(src_dir, name)
            if os.path.isfile(s):
                if name == "spider.jar":      # 全站共用根目录那份
                    continue
                shutil.copy2(s, os.path.join(dst_dir, name))
            elif os.path.isdir(s):
                shutil.copytree(s, os.path.join(dst_dir, name))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pkg", required=True, help="本地包里的 TVBoxOSC 目录")
    ap.add_argument("--base-url", required=True,
                    help="源站 raw 前缀，如 https://raw.githubusercontent.com/u/r/main")
    ap.add_argument("--lines", default="direct=",
                    help='加速线路，格式 "名称=前缀,…"，前缀留空=直连')
    ap.add_argument("--out", default=".", help="输出目录（仓库根）")
    ap.add_argument("--version", default="",
                    help="版本号，用于给 spider 地址加 ?v= 破缓存；留空则自动读 <out>/upstream_version.txt")
    args = ap.parse_args()

    pkg = os.path.abspath(args.pkg)
    if not os.path.isdir(os.path.join(pkg, "tvbox")):
        sys.exit("❌ --pkg 应指向 TVBoxOSC 目录，里面要有 tvbox/api.json")
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)

    version = args.version.strip()
    if not version:
        ver_file = os.path.join(out, "upstream_version.txt")
        if os.path.isfile(ver_file):
            with open(ver_file, encoding="utf-8") as f:
                version = f.read().strip()
    if version:
        print("spider 版本参数：?v=%s" % version)

    lines = parse_lines(args.lines)
    copy_assets(pkg, out)

    # 单线路包（没有 本地仓 分类）→ 清掉历史遗留的分类目录和空多仓文件
    has_groups = any(os.path.isdir(os.path.join(pkg, "本地仓", g)) for g in GROUP_DIRS)
    if not has_groups:
        for g in GROUP_DIRS:
            d = os.path.join(out, g)
            if os.path.isdir(d):
                shutil.rmtree(d, ignore_errors=True)
                print("· 清理遗留分类目录 %s/" % g)
        for f in sorted(os.listdir(out)):
            if f == "多仓.json" or (f.startswith("多仓.") and f.endswith(".json")):
                try:
                    os.remove(os.path.join(out, f))
                    print("· 清理遗留 %s" % f)
                except OSError:
                    pass

    print("线路：%s" % "，".join(
        "%s%s" % (n, "(%s)" % p if p else "(直连)") for n, p in lines))

    all_missing, all_report, main_eff = [], [], ""
    for idx, (name, prefix) in enumerate(lines):
        primary = idx == 0
        r = LineRenderer(pkg, args.base_url, name, prefix, primary, version)
        if idx == 0:
            main_eff = r.eff

        multi = []
        for g in GROUP_DIRS:
            src_dir = os.path.join(pkg, "本地仓", g)
            if not os.path.isdir(src_dir):
                continue
            sub_name = "api.json" if primary else "api.%s.json" % name
            r.convert_api(os.path.join(src_dir, "api.json"),
                          os.path.join(out, g, sub_name), g, src_dir)
            multi.append({"url": "%s/%s/%s" % (r.eff, g, sub_name), "name": g})

        main = r.convert_api(os.path.join(pkg, "tvbox", "api.json"),
                             os.path.join(out, r.api_filename()), "",
                             os.path.join(pkg, "tvbox"))

        if multi:
            mname = "多仓.json" if primary else "多仓.%s.json" % name
            dump({"urls": multi}, os.path.join(out, mname))
        else:
            mname = "-"

        all_missing += r.missing
        all_report += r.report
        print("  · %-12s %-20s %-20s %d 个站点" %
              (name, r.api_filename(), mname, len(main.get("sites", []))))

    print("\n主线路资源前缀 → %s/spider.jar" % main_eff)
    for line in sorted(set(all_report)):
        print("· " + line)

    if all_missing:
        print("\n⚠️ 以下直链在包里找不到对应文件：")
        for m in sorted(set(all_missing)):
            print("   " + m)
        sys.exit(1)
    print("\n✅ 没有发现缺失资源，转换完成")


if __name__ == "__main__":
    main()

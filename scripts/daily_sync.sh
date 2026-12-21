#!/usr/bin/env bash
# 本机每日同步（Linux / macOS / WSL / Gitee Go 通用）
# crontab：30 4 * * *  cd /path/to/repo && ./scripts/daily_sync.sh >> sync.log 2>&1
set -euo pipefail

cd "$(dirname "$0")/.."
: "${BASE_URL:?需要设置 BASE_URL（仓库 raw 前缀）}"
export BASE_URL

python3 scripts/sync_upstream.py

if [ -z "$(git status --porcelain)" ]; then
  echo "无变化"
  exit 0
fi
git add -A
git commit -m "sync: 接口 $(cat upstream_version.txt 2>/dev/null || echo auto)"
git push

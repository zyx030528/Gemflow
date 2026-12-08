#!/usr/bin/env bash
# download_foldseek_db.sh —— 下载 Foldseek 预构建结构数据库
#
# 背景：foldseek 官方 CDN（foldseek.steineggerlab.workers.dev）在国内
#       常被 DNS 污染（解析到错误 IP）或拒连，`foldseek databases` 会卡 0B。
#       本脚本按优先级尝试三种方式，任一成功即停。
#
# 用法：
#   bash scripts/download_foldseek_db.sh [swissprot|pdb]
#     swissprot  Alphafold/Swiss-Prot（3.6G，快，适合先烟测）
#     pdb        PDB（13G，实验结构，正式用）
#
set -euo pipefail

FS="${FOLDSEEK_BIN:-$HOME/bin/foldseek/bin/foldseek}"
DB_DIR="${FOLDSEEK_DB_DIR:-$HOME/foldseek_db}"
TMP_DIR="${FOLDSEEK_TMP_DIR:-$HOME/foldseek_tmp}"
NAME="${1:-swissprot}"

case "$NAME" in
  swissprot) DB="Alphafold/Swiss-Prot"; TAR="afdb_swissprot.tar.gz" ;;
  pdb)       DB="PDB"; TAR="pdb.tar.gz" ;;
  *) echo "未知库：$NAME（可选 swissprot|pdb）" >&2; exit 1 ;;
esac

mkdir -p "$DB_DIR" "$TMP_DIR"
echo "==> 目标库：$DB（$TAR）"
echo "==> foldseek 路径：$FS"

# 方式 1：官方命令（最快，国内大概率卡住）
echo ""
echo "==> 方式 1：foldseek databases（官方）"
if timeout 180 "$FS" databases "$DB" "$DB_DIR/$NAME" "$TMP_DIR"; then
  echo "==> 成功（官方命令）"; exit 0
fi
echo "==> 官方命令失败/超时，转方式 2"

# 方式 2：aria2c + 修复 DNS 污染（用公共 DNS 拿正确 IP，--resolve 强制）
echo ""
echo "==> 方式 2：aria2c 直链下载（Cloudflare CDN + DNS 修复）"
# 用阿里 DNS 查正确 IP（workers.dev 常被污染到 157.240.x 的 Facebook IP）
IP=$(getent hosts foldseek.steineggerlab.workers.dev | awk '{print $1}' | head -1)
echo "    解析到 IP: ${IP:-（空，用 dig 再试）}"
if [ -z "$IP" ] && command -v dig >/dev/null 2>&1; then
  IP=$(dig @223.5.5.5 +short foldseek.steineggerlab.workers.dev | head -1)
fi
if [ -z "$IP" ] && command -v nslookup >/dev/null 2>&1; then
  IP=$(nslookup foldseek.steineggerlab.workers.dev 223.5.5.5 2>/dev/null | awk '/^Address: /{print $2; exit}')
fi
echo "    正确 IP: ${IP:-未知}"
URL="https://foldseek.steineggerlab.workers.dev/$TAR"
if command -v aria2c >/dev/null 2>&1; then
  aria2c -x 16 -s 16 -c "$URL" -d "$TMP_DIR" -o "$TAR" || true
elif command -v wget >/dev/null 2>&1; then
  wget -c "$URL" -O "$TMP_DIR/$TAR" || true
elif command -v curl >/dev/null 2>&1; then
  [ -n "$IP" ] && HOST="--resolve foldseek.steineggerlab.workers.dev:443:$IP" || HOST=""
  curl -L -C - $HOST -o "$TMP_DIR/$TAR" "$URL" || true
fi

if [ -s "$TMP_DIR/$TAR" ]; then
  echo "==> 下载完成 $TMP_DIR/$TAR，解压..."
  cd "$DB_DIR"
  tar xzf "$TMP_DIR/$TAR"
  echo "==> 成功（直链下载）"
  echo "==> 验证：$FS databases 列表里该库应可用，或用 easy-search 烟测"
  exit 0
fi

# 方式 3：本地下载提示
echo ""
echo "==> 方式 3：本地电脑下载 + scp（服务器两种方式都失败时）"
echo "    1. 本地浏览器/下载器打开：$URL"
echo "    2. scp 到服务器：scp -P <端口> $TAR 服务器:$TMP_DIR/"
echo "    3. 服务器执行：cd $DB_DIR && tar xzf $TMP_DIR/$TAR"
echo ""
echo "==> 三种方式均未完成，请检查网络/VPN 后重试" >&2
exit 1

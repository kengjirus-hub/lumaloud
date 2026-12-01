#!/bin/zsh
# Web App บน macOS — เก็บ Node Token ใน Keychain ของเครื่อง (ไม่เป็นไฟล์) และรันเป็น LaunchAgent (เปิดเองตอน login)
#
#   tools/web_macos.sh new-token     สร้าง token ใหม่ เก็บใน Keychain และ copy ไว้ใน clipboard
#   tools/web_macos.sh paste-token   เก็บ token ที่ copy ไว้ใน clipboard ลง Keychain (ถ้าสร้างไว้แล้ว)
#   tools/web_macos.sh copy-token    copy token จาก Keychain ไว้ใน clipboard (เอาไปใส่ที่ Desktop)
#   tools/web_macos.sh deploy [dir]  คัดลอกโปรแกรม + ข้อมูลไปไว้นอก Desktop (ค่าเริ่มต้น ~/QCSuiteServer) — ต้องทำก่อน install
#   tools/web_macos.sh install       ติดตั้ง LaunchAgent แล้วเริ่ม Web App (--role web) — สั่งจากโฟลเดอร์ที่ deploy แล้ว
#   tools/web_macos.sh install --standalone   แบบเครื่องเดียวทำทุกอย่าง (Web + ตรวจ QC เอง) — ใช้ตอนยังไม่มี Desktop App
#   tools/web_macos.sh restart | status | uninstall
#   tools/web_macos.sh run [args]    รันตรงๆ ใน Terminal (LaunchAgent ใช้คำสั่งนี้)
#
# ทำไมต้อง deploy: macOS ไม่ให้โปรแกรมที่ launchd เปิดอ่านไฟล์ใน ~/Desktop ~/Documents ~/Downloads (ความเป็นส่วนตัว / TCC)
#   LaunchAgent จึงรันโปรเจกต์ที่อยู่ใน ~/Desktop ไม่ได้ ("can't open input file")
set -euo pipefail

ROOT="${0:A:h:h}"
PY="$ROOT/.venv/bin/python"
SERVICE="${QC_KEYCHAIN_SERVICE:-QCSuite-Web}"
ACCOUNT="node_token"
LABEL="${QC_WEB_LABEL:-com.qcsuite.web}"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG="$ROOT/data/state/web.log"
PORT="${PORT:-8080}"
GUI="gui/$(id -u)"

die() { print -u2 -- "✗ $*"; exit 1; }
protected() {   # โฟลเดอร์ที่ macOS ไม่ให้ launchd อ่าน
  local p="${1:A}"
  [[ "$p" == "$HOME/Desktop"* || "$p" == "$HOME/Documents"* || "$p" == "$HOME/Downloads"* \
     || "$p" == "$HOME/Library/Mobile Documents"* ]]
}
have_token() { security find-generic-password -s "$SERVICE" -a "$ACCOUNT" >/dev/null 2>&1; }
read_token() { security find-generic-password -s "$SERVICE" -a "$ACCOUNT" -w 2>/dev/null; }
store_token() {
  [[ "$1" =~ '^[A-Za-z0-9_-]{20,}$' ]] || die "token ต้องเป็น A-Z a-z 0-9 _ - ยาวอย่างน้อย 20 ตัว (ไม่มีช่องว่าง)"
  security add-generic-password -U -s "$SERVICE" -a "$ACCOUNT" -l "QC Suite Web — Node Token" -w "$1"
}

case "${1:-}" in
  new-token)
    if have_token && [[ "${2:-}" != "--force" ]]; then
      die "มี token ใน Keychain แล้ว — ใช้ copy-token เพื่อดึงค่าเดิม หรือ new-token --force เพื่อสร้างใหม่ (Desktop ทุกเครื่องต้องใส่ใหม่)"
    fi
    tok="$("$PY" -c 'import secrets; print(secrets.token_urlsafe(32))')"
    store_token "$tok"
    print -n -- "$tok" | pbcopy
    unset tok
    print "✓ สร้าง token แล้ว เก็บใน Keychain (ชื่อ \"$SERVICE\") และ copy ไว้ใน clipboard"
    print "  ถ้า Web App รันอยู่ ให้สั่ง: tools/web_macos.sh restart"
    ;;
  paste-token)
    tok="$(pbpaste | tr -d '[:space:]')"
    store_token "$tok"
    unset tok
    print "✓ เก็บ token จาก clipboard ลง Keychain แล้ว"
    ;;
  copy-token)
    have_token || die "ยังไม่มี token — สั่ง tools/web_macos.sh new-token ก่อน"
    read_token | tr -d '\n' | pbcopy
    print "✓ copy token ไว้ใน clipboard แล้ว — วางที่ช่อง Node Token ของ Desktop App"
    ;;
  run)
    shift
    if tok="$(read_token)"; then
      export QC_NODE_TOKEN="$tok"
    elif [[ "${QC_WEB_ROLE:-web}" == "web" ]]; then
      die "ไม่พบ token ใน Keychain — สั่ง tools/web_macos.sh new-token ก่อน"
    fi
    export PYTHONUNBUFFERED=1
    unset tok
    cd "$ROOT"
    exec "$PY" -m qcsuite --role "${QC_WEB_ROLE:-web}" --no-browser --port "$PORT" "$@"
    ;;
  deploy)
    DEST="${2:-$HOME/QCSuiteServer}"
    DEST="${DEST:A}"
    protected "$DEST" && die "ปลายทาง $DEST อยู่ในโฟลเดอร์ที่ macOS ป้องกัน — เลือกที่อื่น เช่น ~/QCSuiteServer"
    [[ "$DEST" == "$ROOT" ]] && die "ปลายทางเป็นโฟลเดอร์เดียวกับต้นทาง"
    mkdir -p "$DEST"
    print "→ คัดลอกโปรแกรมไป $DEST"
    rsync -a --delete \
      --exclude '.git/' --exclude '.venv/' --exclude '/QC_Online/' --exclude '/Snapshot/' --exclude 'data/' --exclude 'build/' --exclude 'dist/' \
      --exclude 'packaging/bin/' --exclude 'packaging/build/' --exclude 'packaging/dist/' \
      --exclude '__pycache__/' --exclude '.pytest_cache/' --exclude '.DS_Store' --exclude '*.pyc' \
      "$ROOT/" "$DEST/"
    if [[ ! -x "$DEST/.venv/bin/python" ]]; then
      print "→ สร้าง Python environment"
      base="$("$PY" -c 'import sys; print(sys._base_executable)')"
      "$base" -m venv "$DEST/.venv"
    fi
    print "→ ติดตั้ง library"
    "$DEST/.venv/bin/pip" install -q --disable-pip-version-check -r "$DEST/requirements.txt"
    if [[ -d "$ROOT/data" && ! -e "$DEST/data/state/qcsuite.db" ]]; then
      if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1; then
        die "QC Suite ยังเปิดอยู่ที่ port $PORT — ปิดก่อน (Ctrl+C) เพื่อคัดลอกข้อมูลไม่ให้เสีย แล้วสั่ง deploy อีกครั้ง"
      fi
      print "→ คัดลอกข้อมูลเดิม (บัญชีผู้ใช้ / รายงาน / การตั้งค่า) — ข้อมูลใน $ROOT/data ยังอยู่ครบ"
      rsync -a "$ROOT/data/" "$DEST/data/"
    fi
    print "✓ deploy แล้ว — ขั้นถัดไป:"
    print "    cd \"$DEST\" && tools/web_macos.sh install"
    print "  แก้โค้ดแล้วอยากอัปเดต server: สั่ง deploy ซ้ำ (ข้อมูลที่ปลายทางไม่ถูกทับ) แล้ว tools/web_macos.sh restart"
    ;;
  install)
    protected "$ROOT" && die "โปรแกรมอยู่ใน $ROOT ซึ่ง macOS ไม่ให้ LaunchAgent อ่าน — สั่ง tools/web_macos.sh deploy ก่อน แล้ว install จากโฟลเดอร์ใหม่"
    ROLE="web"
    [[ "${2:-}" == "--standalone" ]] && ROLE="standalone"
    [[ "$ROLE" == "web" ]] && { have_token || die "ยังไม่มี token — สั่ง tools/web_macos.sh new-token ก่อน"; }
    if lsof -nP -iTCP:"$PORT" -sTCP:LISTEN >/dev/null 2>&1 && ! launchctl print "$GUI/$LABEL" >/dev/null 2>&1; then
      lsof -nP -iTCP:"$PORT" -sTCP:LISTEN | tail -n +2
      die "port $PORT ถูกใช้อยู่ (น่าจะเป็น QC Suite ตัวเดิมที่เปิดใน Terminal) — ปิดตัวนั้นก่อน (Ctrl+C ในหน้าต่าง Terminal นั้น)"
    fi
    mkdir -p "${PLIST:h}" "${LOG:h}"
    "$PY" - "$PLIST" "$LABEL" "$ROOT" "$LOG" "$PORT" "$SERVICE" "$ROLE" <<'EOF'
import plistlib, sys
plist, label, root, log, port, service, role = sys.argv[1:]
# launchd ไม่ได้ใช้ PATH ของ Terminal -> ใส่ที่อยู่ของ ffmpeg/ffprobe จาก Homebrew ให้เอง
path = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
with open(plist, "wb") as f:
    plistlib.dump({"Label": label, "ProgramArguments": ["/bin/zsh", f"{root}/tools/web_macos.sh", "run"],
                   "WorkingDirectory": root,
                   "EnvironmentVariables": {"PORT": port, "QC_KEYCHAIN_SERVICE": service, "QC_WEB_ROLE": role,
                                            "PATH": path},
                   "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 30, "ProcessType": "Interactive",
                   "StandardOutPath": log, "StandardErrorPath": log}, f)
EOF
    launchctl bootout "$GUI/$LABEL" 2>/dev/null || true
    for i in {1..20}; do       # bootout ทำงานเบื้องหลัง — รอให้ตัวเดิมหยุดก่อน ไม่งั้น bootstrap ล้ม (error 5)
      launchctl print "$GUI/$LABEL" >/dev/null 2>&1 || break
      sleep 0.5
    done
    for i in {1..3}; do
      launchctl bootstrap "$GUI" "$PLIST" && break
      [[ $i == 3 ]] && die "เริ่ม LaunchAgent ไม่ได้ — ลองสั่ง install อีกครั้ง"
      sleep 2
    done
    print "✓ ติดตั้งแล้ว (role: $ROLE) — เปิดเองทุกครั้งที่ login และเปิดใหม่เองถ้าหยุดไป"
    for i in {1..30}; do      # รอให้ server เริ่มเสร็จ (ครั้งแรกอาจใช้ ~10 วินาที)
      curl -s -o /dev/null "http://127.0.0.1:$PORT/auth/config" && break
      sleep 1
    done
    "$0" status
    ;;
  restart)
    launchctl kickstart -k "$GUI/$LABEL" && print "✓ สั่ง restart แล้ว" ;;
  uninstall)
    launchctl bootout "$GUI/$LABEL" 2>/dev/null || true
    rm -f "$PLIST"
    print "✓ ถอด LaunchAgent แล้ว (token ยังอยู่ใน Keychain)" ;;
  status)
    if launchctl print "$GUI/$LABEL" >/dev/null 2>&1; then
      info="$(launchctl print "$GUI/$LABEL")"
      st="$(print -r -- "$info" | awk '/^\tstate =/{print $3; exit}')"
      ex="$(print -r -- "$info" | sed -n 's/.*last exit code = //p' | head -1)"
      print "LaunchAgent : ติดตั้งแล้ว ($st${ex:+, exit ล่าสุด $ex})"
      [[ "$st" != "running" ]] && print "              ไม่ได้ทำงานอยู่ — ดู log: tail -50 \"$LOG\""
    else
      print "LaunchAgent : ยังไม่ได้ติดตั้ง"
    fi
    have_token && print "Token       : อยู่ใน Keychain" || print "Token       : ยังไม่มี"
    role="$(curl -s "http://127.0.0.1:$PORT/auth/config" | sed -n 's/.*"role":"\([a-z]*\)".*/\1/p')"
    if [[ "$role" == "standalone" ]]; then
      print "Web App     : ✓ ทำงาน (port $PORT) แบบ standalone — ตรวจ QC ที่เครื่องนี้เอง"
      exit 0
    fi
    code="$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/api/node/sync" || true)"
    case "$code" in
      401) print "Web App     : ✓ ทำงาน (port $PORT) และเปิดรับ Desktop แล้ว" ;;
      404)
        print "Web App     : ⚠ port $PORT ถูกโปรแกรมอื่นใช้อยู่ ไม่ใช่ Web App ที่เปิดรับ Desktop:"
        for p in $(lsof -nP -t -iTCP:"$PORT" -sTCP:LISTEN); do print "              pid $p: $(ps -o command= -p $p)"; done
        print "              ถ้าเป็น 'python -m qcsuite' ที่เปิดใน Terminal ให้กด Ctrl+C ที่หน้าต่างนั้น แล้วสั่ง restart" ;;
      *)   print "Web App     : ✗ ไม่ตอบที่ port $PORT — ดู log: tail -50 \"$LOG\"" ;;
    esac
    ;;
  *)
    sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'
    exit 2 ;;
esac

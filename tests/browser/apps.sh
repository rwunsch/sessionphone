#!/bin/bash
# The webxdc apps (src/sessionphone/apps/*) end to end in headless Chrome: each app's own
# index.html, served from a scratch folder with a stand-in webxdc.js that behaves like the
# messenger (sendUpdate records the update and delivers it back to the listener with the next
# serial; the driver injects the bot's updates the same way). apps.mjs taps and reads the page.
#   tests/browser/apps.sh          (or: make browser-apps)
# SCRATCH ONLY: no Delta Chat, no account, no network beyond 127.0.0.1. Needs Google Chrome
# (CHROME=, else the macOS or Linux default), node >= 22 and python3. Not collected by pytest.
set -u
HERE=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$HERE/../.." && pwd)
if [ -z "${CHROME:-}" ]; then
  for c in "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" /usr/bin/google-chrome /usr/bin/chromium-browser; do
    [ -x "$c" ] && { CHROME=$c; break; }
  done
fi
[ -n "${CHROME:-}" ] || { echo "apps.sh: no Chrome found; set CHROME"; exit 2; }
T=$(mktemp -d)
spare() { python3 -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1])'; }
P=$(spare); C=$(spare)
for d in "$REPO"/src/sessionphone/apps/*/; do
  a=$(basename "$d"); mkdir "$T/$a"; cp "$d"index.html "$T/$a/"; cp "$HERE/webxdc-standin.js" "$T/$a/webxdc.js"
done
SRV=; CHR=
stop() { [ -n "$CHR$SRV" ] && kill $CHR $SRV 2>/dev/null; wait 2>/dev/null; CHR=; SRV=; }
trap 'stop; rm -rf "${T:?}"' EXIT
python3 -m http.server "$P" --bind 127.0.0.1 --directory "$T" >/dev/null 2>&1 & SRV=$!
"$CHROME" --headless=new --remote-debugging-port="$C" --user-data-dir="$T/chrome" --no-first-run \
  --window-size=360,780 about:blank >/dev/null 2>&1 & CHR=$!
for _ in $(seq 50); do curl -fs "http://127.0.0.1:$C/json/version" >/dev/null 2>&1 && break; sleep 0.2; done
node "$HERE/apps.mjs" "$C" "http://127.0.0.1:$P"

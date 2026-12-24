#!/usr/bin/env bash
# Ende-zu-Ende-Test ohne echte Geräte. Braucht python3 mit python-mbedtls und requests, sowie openssl.
# Läuft auf 127.0.0.1:443, :1926 und :2100 (also als root oder mit entsprechenden Rechten).
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
W=$(mktemp -d)
trap 'kill $(jobs -p) 2>/dev/null || true; rm -rf "$W"' EXIT
mkdir -p "$W/data" "$W/ha/.storage"
openssl req -x509 -newkey rsa:2048 -nodes -keyout "$W/key.pem" -out "$W/cert.pem" -days 1 -subj /CN=test 2>/dev/null
cat > "$W/ha/.storage/core.config_entries" <<'JSON'
{"version":1,"data":{"entries":[
 {"domain":"philips_js","data":{"host":"127.0.0.1","api_version":6,"username":"tvuser","password":"tvpass"},"disabled_by":null},
 {"domain":"hue","data":{"host":"127.0.0.1","api_key":"x","api_version":2},"disabled_by":null}]}}
JSON
echo '{"brightness":50,"smoothing":0.0}' > "$W/data/options.json"
echo on > "$W/tvstate"
python3 "$HERE/mock_env.py" "$W/cert.pem" "$W/key.pem" "$W/tvstate" > "$W/mock.log" 2>&1 &
sleep 40 | openssl s_server -dtls1_2 -nocert -psk 00112233445566778899AABBCCDDEEFF -psk_identity testuser \
  -cipher PSK-AES128-GCM-SHA256 -accept 127.0.0.1:2100 > "$W/dtls.bin" 2>&1 &
sleep 2
AMBIHUE_DATA_DIR="$W/data" AMBIHUE_HA_CONFIG="$W/ha" python3 "$HERE/../ambilight_hue/app/main.py" > "$W/app.log" 2>&1 &
APP=$!
sleep 8; echo off > "$W/tvstate"; sleep 6; kill -TERM $APP; wait $APP || true
cat "$W/app.log"
python3 - "$W/dtls.bin" "$W/mock.log" <<'PY'
import struct, sys
data = open(sys.argv[1], "rb").read()
msgs = data.split(b"HueStream")[1:]
assert len(msgs) > 200, f"zu wenige Nachrichten: {len(msgs)}"
body = msgs[-1][7 + 36:]
ch = {}
for i in range(0, 21, 7):
    cid, r, g, b = struct.unpack(">BHHH", body[i:i + 7])
    ch[cid] = (r, g, b)
assert ch[0][0] > 25000 and ch[0][2] == 0, ch   # links  -> rot
assert ch[1][1] > 25000, ch                     # oben   -> grün
assert ch[2][2] > 25000 and ch[2][0] == 0, ch   # rechts -> blau
log = open(sys.argv[2]).read()
assert "'start'" in log and "'stop'" in log, log
print(f"OK: {len(msgs)} Nachrichten, Farben {ch}")
PY

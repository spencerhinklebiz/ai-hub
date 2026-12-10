#!/usr/bin/env bash
# Makes a self-signed certificate so phones on the venue Wi-Fi can use the mic, camera and tilt.
# Phones will warn once ("not private"); tap through (iPhone: Show Details > visit this website).
# For no warning at all, use a tunnel with a real certificate instead (see README).
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p certs
IP="${1:-$(ipconfig getifaddr en0 2>/dev/null || hostname -I 2>/dev/null | awk '{print $1}')}"
openssl req -x509 -newkey rsa:2048 -nodes -days 365 \
  -keyout certs/key.pem -out certs/cert.pem \
  -subj "/CN=crowd-cosmos" \
  -addext "subjectAltName=IP:${IP},DNS:localhost"
echo "Made certs/ for ${IP}. Start with: HTTPS=1 npm start"

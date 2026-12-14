#!/bin/bash
# Keeps the guest-page certificate fresh without anyone running anything.
# Runs daily from a LaunchAgent (see guest_cert_install.sh). lego only renews when the certificate is due
# (about 30 days left), so most days this does nothing. The DNS token is read from the Keychain; it never leaves this Mac.
# Settings live in ~/.config/steezy/guestcert/renew.conf:  NAME=  EMAIL=  KEYCHAIN_SERVICE=  [DEPLOY_CMD=]
# DEPLOY_CMD runs only after a real renewal (e.g. copy the new files to the Pi).
set -u
DIR="$HOME/.config/steezy/guestcert"; CONF="$DIR/renew.conf"; LOG="$DIR/renew.log"
[ -f "$CONF" ] || { echo "no $CONF"; exit 2; }
. "$CONF"
say() { echo "$(date '+%F %T') $*" >> "$LOG"; }
fail() { say "FAILED: $*"; osascript -e "display notification \"$*\" with title \"Guest certificate\" subtitle \"Renewal failed: open $LOG\"" >/dev/null 2>&1; exit 1; }
LEGO="$(command -v lego || echo /opt/homebrew/bin/lego)"; [ -x "$LEGO" ] || fail "lego is not installed"
TOKEN="$(security find-generic-password -a "$USER" -s "${KEYCHAIN_SERVICE:-steezy-cloudflare-dns}" -w 2>/dev/null)" || fail "the DNS token is not in the Keychain"
CRT="$DIR/certificates/$NAME.crt"
before="$(shasum -a 256 "$CRT" 2>/dev/null | cut -d' ' -f1)"
out="$(CF_DNS_API_TOKEN="$TOKEN" "$LEGO" run --path "$DIR" --email "$EMAIL" --accept-tos --dns cloudflare \
        --dns.resolvers 1.1.1.1:53 --dns.resolvers 8.8.8.8:53 -d "$NAME" --key-type EC256 --reuse-key --no-random-sleep 2>&1)" \
  || fail "lego said: $(echo "$out" | tail -n 1 | cut -c1-160)"
unset TOKEN
chmod 600 "$DIR"/certificates/* 2>/dev/null
after="$(shasum -a 256 "$CRT" | cut -d' ' -f1)"
if [ "$before" != "$after" ]; then
  say "renewed $NAME"
  if [ -n "${DEPLOY_CMD:-}" ]; then bash -c "$DEPLOY_CMD" >> "$LOG" 2>&1 || fail "renewed, but the deploy command failed"; say "deployed"; fi
else
  say "not due ($(openssl x509 -in "$CRT" -noout -enddate | cut -d= -f2))"
fi

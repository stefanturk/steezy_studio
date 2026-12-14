#!/bin/bash
# Installs (or removes with --remove) the daily certificate check as a per-user LaunchAgent. No sudo.
set -eu
LABEL=com.steezy.guestcert; PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
HERE="$(cd "$(dirname "$0")" && pwd)"
if [ "${1:-}" = "--remove" ]; then launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true; rm -f "$PLIST"; echo removed; exit 0; fi
mkdir -p "$HOME/Library/LaunchAgents" "$HOME/.config/steezy/guestcert" "$HOME/.config/steezy/bin"
# macOS keeps background jobs out of Desktop/Documents, so the job runs its own copy from ~/.config (re-run this to update it)
cp "$HERE/guest_cert_renew.sh" "$HOME/.config/steezy/bin/guest_cert_renew.sh"; chmod 755 "$HOME/.config/steezy/bin/guest_cert_renew.sh"
cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
 <key>Label</key><string>$LABEL</string>
 <key>ProgramArguments</key><array><string>/bin/bash</string><string>$HOME/.config/steezy/bin/guest_cert_renew.sh</string></array>
 <key>StartCalendarInterval</key><dict><key>Hour</key><integer>3</integer><key>Minute</key><integer>30</integer></dict>
 <key>RunAtLoad</key><true/>
 <key>EnvironmentVariables</key><dict><key>PATH</key><string>/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin</string></dict>
 <key>StandardErrorPath</key><string>$HOME/.config/steezy/guestcert/launchd.err</string>
</dict></plist>
PL
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "installed: checks daily at 03:30 (and now); log: ~/.config/steezy/guestcert/renew.log"

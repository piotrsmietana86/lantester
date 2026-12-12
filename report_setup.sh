#!/bin/bash
# Jednorazowa konfiguracja wysyłania raportów testera do PRYWATNEGO repozytorium.
# Użycie:  bash ~/lantester/report_setup.sh  [login/repozytorium]
set -e
REPO="${1:-piotrsmietana86/lantester-raporty}"
KEY="$HOME/.ssh/lantester_raporty"
CFG="$HOME/.config/lantester"

mkdir -p "$HOME/.ssh" "$CFG"
chmod 700 "$HOME/.ssh"
[ -f "$KEY" ] || ssh-keygen -t ed25519 -N "" -C "lan-tester raporty" -f "$KEY" -q

if ! grep -q "^Host github-raporty" "$HOME/.ssh/config" 2>/dev/null; then
  cat >> "$HOME/.ssh/config" <<CONF

Host github-raporty
  HostName github.com
  User git
  IdentityFile $KEY
  IdentitiesOnly yes
CONF
fi
chmod 600 "$HOME/.ssh/config"
grep -q "^github.com ssh-ed25519" "$HOME/.ssh/known_hosts" 2>/dev/null \
  || ssh-keyscan -t ed25519 github.com 2>/dev/null >> "$HOME/.ssh/known_hosts"

echo "$REPO" > "$CFG/raporty_repo"

echo
echo "Klucz publiczny – skopiuj CAŁĄ linię poniżej:"
echo "----------------------------------------------------------------"
cat "$KEY.pub"
echo "----------------------------------------------------------------"
echo "GitHub → repozytorium $REPO → Settings → Deploy keys → Add deploy key"
echo "Title: lan-tester · wklej klucz · zaznacz 'Allow write access' · Add key"
echo
echo "Potem sprawdź:  bash ~/lantester/report.sh"

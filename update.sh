#!/bin/bash
# Aktualizacja testera z GitHuba: pobiera najnowszą wersję i instaluje.
# Użycie:  bash ~/lantester/update.sh
set -e
cd "$(dirname "$(readlink -f "$0")")"
echo "== Pobieram zmiany z GitHuba =="
git pull --ff-only
echo "== Ostatnia zmiana =="
git log -1 --format='%h  %cd  %s' --date=format:'%Y-%m-%d %H:%M'
echo "== Instaluję =="
bash ./install.sh
if [ -f "$HOME/.config/lantester/raporty_repo" ]; then
  echo "== Raport po aktualizacji"
  bash ./report.sh "po aktualizacji $(git log -1 --format=%h)" || true
fi
echo "== Gotowe. Uruchom aplikację ponownie. =="

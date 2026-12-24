#!/usr/bin/env python3
"""Aktualizacje testera (prośba Piotra 2026-12-24): system (apt) i program (GitHub).

Uruchamiany jako root przez interfejs (reguły sudo z install.sh, tylko te dokładne polecenia):
  aktualizacje.py --check      odświeża listy pakietów i liczy aktualizacje; jeden obiekt JSON
  aktualizacje.py --install    instaluje je; JSON Lines: {"type": "progress", …}, na końcu {"type": "done", …}

Bez roota, wołane z aplikacji: check_program() – czy na GitHubie jest nowsza wersja programu (instaluje ją update.sh).
Sprawdzanie pobiera listy pakietów, więc samo rusza tylko w sieci oznaczonej jako własna; w sieci klienta tester tylko przypomina.
„upgrade --with-new-pkgs” nigdy nie usuwa pakietów (full-upgrade mógłby usunąć coś, bez czego tester nie działa).
"""
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading

REPO = os.path.expanduser("~/lantester")
STATE = os.path.expanduser("~/.config/lantester/aktualizacje.json")     # jawne: skrót MAC-u bramy zamiast adresu
ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C.UTF-8", "DEBIAN_FRONTEND": "noninteractive", "HOME": "/root",
       "APT_LISTCHANGES_FRONTEND": "none", "NEEDRESTART_MODE": "l"}
UPGRADE = ["upgrade", "--with-new-pkgs"]
KEEP = ["-o", "Dpkg::Options::=--force-confdef", "-o", "Dpkg::Options::=--force-confold"]     # nasze zmiany w plikach ustawień zostają
MIN_FREE = 1 << 30
INST = re.compile(r"^Inst (\S+) (?:\[([^\]]*)\] )?\((\S+) ([^)]*)\)", re.M)


def out(**d):
    """Wynik dla aplikacji; gdy aplikacja zniknęła, instalacja ma iść dalej do końca."""
    try:
        print(json.dumps(d, ensure_ascii=False), flush=True)
    except OSError:
        try:
            os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
        except OSError:
            pass


def apt(*args, timeout=600, opts=()):
    r = subprocess.run(["apt-get", *opts, *args], capture_output=True, text=True, timeout=timeout, env=ENV, stdin=subprocess.DEVNULL)
    return r.returncode, r.stdout, r.stderr


def parse_sim(text):
    """Pakiety z „apt-get -s upgrade”: nazwa, stara i nowa wersja, czy poprawka bezpieczeństwa."""
    return [{"name": n, "old": o or None, "new": v, "security": "security" in src.lower()} for n, o, v, src in INST.findall(text)]


def last_error(err):
    e = [x[3:] for x in err.splitlines() if x.startswith("E: ")]
    return (e[0] if e else err.strip()[-160:]) or "nieznany błąd"


def check(opts=()):
    rc, _, err = apt("-qq", "-o", "APT::Update::Error-Mode=any", "-o", "Acquire::Retries=1", "-o", "Acquire::http::Timeout=20", "update", opts=opts)
    if rc:
        return {"ok": False, "error": last_error(err)}
    rc, sim, err = apt("-s", *UPGRADE, opts=opts)
    if rc:
        return {"ok": False, "error": last_error(err)}
    return {"ok": True, "packages": parse_sim(sim)}


def parse_status(line):
    """Wiersz APT::Status-Fd na (etap, procent) albo None."""
    p = line.split(":", 3)
    if len(p) >= 3 and p[0] in ("dlstatus", "pmstatus"):
        try:
            return ("pobieram" if p[0] == "dlstatus" else "instaluję"), min(100, int(float(p[2])))
        except ValueError:
            pass
    return None


def install(opts=(), extra=None):
    if shutil.disk_usage("/").free < MIN_FREE:
        return {"ok": False, "error": "za mało wolnego miejsca na karcie (potrzeba 1 GB)"}
    if extra is None:              # po przerwanej wcześniej instalacji najpierw dokończenie
        subprocess.run(["dpkg", "--force-confdef", "--force-confold", "--configure", "-a"], env=ENV, stdin=subprocess.DEVNULL, capture_output=True)
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(sig, lambda *_: None)       # pusta obsługa, nie „ignoruj”: tego apt by nie odziedziczył poprawnie
    r, w = os.pipe()
    # nowa sesja: zamknięcie aplikacji nie przerywa instalacji w połowie
    p = subprocess.Popen(["apt-get", "-y", "-qq", *opts, "-o", f"APT::Status-Fd={w}", *KEEP, *(extra or UPGRADE)], pass_fds=(w,), env=ENV,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, start_new_session=True)
    os.close(w)
    last = None
    err = []
    t = threading.Thread(target=lambda: err.append(p.stderr.read()), daemon=True)      # pełny bufor błędów zatrzymałby apt
    t.start()
    with os.fdopen(r, errors="replace") as f:
        for line in f:
            s = parse_status(line)
            if s and s != last:
                last = s
                out(type="progress", stage=s[0], pct=s[1])
    rc = p.wait()
    t.join(5)
    if rc:
        return {"ok": False, "error": last_error("".join(err))}
    apt("clean", opts=opts)
    return {"ok": True}


# ---- bez roota
def check_program(repo=None):
    """Zmiany na GitHubie, których tester jeszcze nie ma: lista opisów; None = brak kopii repozytorium albo brak połączenia."""
    repo = repo or REPO
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_SSH_COMMAND": "ssh -oBatchMode=yes -oConnectTimeout=10"}
    try:
        if subprocess.run(["git", "-C", repo, "fetch", "-q"], env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=60).returncode:
            return None
        r = subprocess.run(["git", "-C", repo, "log", "--format=%s", "HEAD..@{upstream}"], capture_output=True, text=True, timeout=20)
        return r.stdout.splitlines() if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def net_id(gw_mac):
    return hashlib.sha256(("lantester " + gw_mac.lower()).encode()).hexdigest()[:16] if gw_mac else None


_state = None                       # ekran główny pyta co sekundę – z karty czytamy raz


def load():
    global _state
    if _state is None:
        _state = _read()
    return {"home": list(_state["home"]), "checked": _state["checked"]}


def _read():
    try:
        with open(STATE) as f:
            d = json.load(f)
        return {"home": [x for x in d.get("home") or [] if isinstance(x, str)], "checked": float(d.get("checked") or 0)}
    except (OSError, ValueError, TypeError, AttributeError):
        return {"home": [], "checked": 0.0}


def save(d):
    global _state
    _state = {"home": list(d["home"]), "checked": d["checked"]}
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE + ".tmp", "w") as f:
        json.dump(d, f)
    os.replace(STATE + ".tmp", STATE)


if __name__ == "__main__":
    if sys.argv[1:] not in (["--check"], ["--install"]):
        sys.exit(__doc__)
    try:
        res = check() if sys.argv[1] == "--check" else install()
    except (OSError, subprocess.SubprocessError) as e:
        res = {"ok": False, "error": "przekroczony czas" if isinstance(e, subprocess.TimeoutExpired) else type(e).__name__}
    out(type="done", **res)

#!/usr/bin/env python3
"""Aktualizacje (aktualizacje.py) bez roota i bez zmian w systemie – udawany apt-get i dwa małe repozytoria:
python3 testy/test_aktualizacje.py"""
import json
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, ROOT)
import aktualizacje as A  # noqa: E402

bad = 0


def check(name, got, want):
    global bad
    bad += got != want
    print("ok " if got == want else "ŹLE", name, "" if got == want else f"– jest {got!r}, ma być {want!r}")


SIM = """Reading package lists...
Inst libc6 [2.41-12] (2.41-12+deb13u1 Debian-Security:13/stable-security [arm64]) []
Inst linux-image-6.18-v8 (1:6.18.2-1 Raspberry Pi Foundation:stable [arm64])
Inst tzdata [2025b-4] (2026a-0 Debian:13.3/stable [all])
Conf libc6 (2.41-12+deb13u1 Debian-Security:13/stable-security [arm64])
"""
pk = A.parse_sim(SIM)
check("lista pakietów", [(x["name"], x["old"], x["security"]) for x in pk],
      [("libc6", "2.41-12", True), ("linux-image-6.18-v8", None, False), ("tzdata", "2025b-4", False)])
check("postęp pobierania", A.parse_status("dlstatus:3:42.9:Retrieving file 3 of 7"), ("pobieram", 42))
check("postęp instalacji", A.parse_status("pmstatus:libc6:100.0:Installed libc6"), ("instaluję", 100))
check("inny wiersz", A.parse_status("pmconffile:/etc/x:0:pytanie"), None)
check("błąd apt", A.last_error("W: coś\nE: Failed to fetch http://x\nE: drugi"), "Failed to fetch http://x")

tmp = tempfile.mkdtemp()
fake = os.path.join(tmp, "bin")
os.mkdir(fake)
FAKE = """#!/bin/bash
echo "$*" >> %s/wywolania
for a in "$@"; do case "$a" in APT::Status-Fd=*) FD="${a#*=}";; esac; done
case " $* " in
  *" update "*) [ -f %s/brak_sieci ] && { echo "E: Failed to fetch lista" >&2; exit 100; }; exit 0;;
  *" -s "*) cat %s/sim;;
  *" clean "*) exit 0;;
  *) for i in 10 60 100; do echo "dlstatus:1:$i.0:x" >&$FD; done; sleep 0.7
     for i in 20 50 100; do echo "pmstatus:p:$i.0:x" >&$FD; sleep 0.1; done; touch %s/koniec;;
esac
""" % ((tmp,) * 4)
for n, body in (("apt-get", FAKE), ("dpkg", "#!/bin/bash\nexit 0\n")):
    with open(os.path.join(fake, n), "w") as f:
        f.write(body)
    os.chmod(os.path.join(fake, n), 0o755)
with open(os.path.join(tmp, "sim"), "w") as f:
    f.write(SIM)
A.ENV["PATH"] = fake + ":" + A.ENV["PATH"]
os.environ["PATH"] = fake + ":" + os.environ["PATH"]
check("sprawdzenie", len(A.check()["packages"]), 3)
open(os.path.join(tmp, "brak_sieci"), "w").close()
check("sprawdzenie bez internetu", A.check(), {"ok": False, "error": "Failed to fetch lista"})

RUN = f"import sys; sys.path.insert(0, {ROOT!r}); import aktualizacje as A; A.ENV['PATH'] = {A.ENV['PATH']!r}; A.out(type='done', **A.install())"
r = subprocess.run([sys.executable, "-c", RUN], capture_output=True, text=True)
lines = [json.loads(x) for x in r.stdout.splitlines()]
check("instalacja: koniec", lines[-1], {"type": "done", "ok": True})
check("instalacja: etapy", [(x["stage"], x["pct"]) for x in lines[:-1]],
      [("pobieram", 10), ("pobieram", 60), ("pobieram", 100), ("instaluję", 20), ("instaluję", 50), ("instaluję", 100)])
calls = open(os.path.join(tmp, "wywolania")).read()
check("nigdy full-upgrade, zostają nasze pliki", ("full-upgrade" in calls, "--force-confold" in calls), (False, True))
# aplikacja znika w trakcie: instalacja ma dojść do końca
os.remove(os.path.join(tmp, "koniec"))
p = subprocess.Popen([sys.executable, "-c", RUN], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
p.stdout.readline()
p.stdout.close()
p.terminate()
check("zamknięcie aplikacji: kod", p.wait(10), 0)
check("zamknięcie aplikacji: instalacja skończona", os.path.exists(os.path.join(tmp, "koniec")), True)


def git(*a, cwd=tmp):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *a], cwd=cwd, check=True, capture_output=True)


git("init", "-q", "-b", "main", "zrodlo")
src = os.path.join(tmp, "zrodlo")
git("commit", "-q", "--allow-empty", "-m", "pierwsza", cwd=src)
git("clone", "-q", src, "kopia")
check("program aktualny", A.check_program(os.path.join(tmp, "kopia")), [])
git("commit", "-q", "--allow-empty", "-m", "nowa funkcja", cwd=src)
check("nowsza wersja programu", A.check_program(os.path.join(tmp, "kopia")), ["nowa funkcja"])
check("brak repozytorium", A.check_program(os.path.join(tmp, "nie_ma")), None)

A.STATE, A._state = os.path.join(tmp, "stan.json"), None
check("stan na początku", A.load(), {"home": [], "checked": 0.0})
nid = A.net_id("AA:BB:CC:00:11:22")
now = time.time()
A.save({"home": [nid], "checked": now})
A._state = None
check("stan zapisany", A.load(), {"home": [nid], "checked": now})
check("bez adresu MAC w pliku", "bb" in open(A.STATE).read().lower().split(nid)[0], False)
check("ta sama brama = ten sam skrót", A.net_id("aa:bb:cc:00:11:22"), nid)
print("\nwszystko dobrze" if not bad else f"\nbłędów: {bad}")
sys.exit(bool(bad))

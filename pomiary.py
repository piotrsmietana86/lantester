#!/usr/bin/env python3
"""Zapisane pomiary gniazd: plik na gniazdo, folder na dzień, wysyłka do prywatnego repo raportów.

Na testerze:  ~/.local/share/lantester/gniazda/RRRR-MM-DD/GGMMSS_salon-1.json
W repo:       pomiary/RRRR-MM-DD/… + README.md z tabelą dnia

  python3 pomiary.py --wyslij     wysyła wszystko, co jeszcze nie poszło
"""
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata

HOME = os.path.expanduser("~")
BASE = os.path.join(HOME, ".local/share/lantester/gniazda")
REPO_DIR = os.path.join(HOME, "lantester-raporty")
DAY = re.compile(r"\d{4}-\d\d-\d\d")


def slug(name):
    s = unicodedata.normalize("NFKD", name.replace("ł", "l").replace("Ł", "L"))
    s = s.encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:40] or "gniazdo"


def summarize(results):
    """Najważniejsze rzeczy z wyniku testu – do listy i tabeli."""
    by = {r["name"]: r for r in results if r}

    def det(n):
        return (by.get(n) or {}).get("details") or {}
    sw, link = det("Switch (LLDP)"), det("Link")
    n = {s: [r["name"] for r in results if r and r["status"] == s] for s in ("OK", "UWAGA", "BŁĄD")}
    return {"status": "BŁĄD" if n["BŁĄD"] else "UWAGA" if n["UWAGA"] else "OK",
            "ok": len(n["OK"]), "total": len(results), "warn": n["UWAGA"], "fail": n["BŁĄD"],
            "speed": re.sub(r"\D", "", str(link.get("speed") or "")),
            "switch": sw.get("system_name") or "", "switch_mac": sw.get("chassis_mac") or "",
            "port": sw.get("port_label") or "", "poe": sw.get("_poe_short") or "", "ip": det("Adres IP").get("ip") or ""}


def num(v):
    return f"{v:.0f}" if v >= 100 else f"{v:.1f}".replace(".", ",")


def fmt_long(s):
    """Czas trwania: „45 s”, „12 min 05 s”, „2 h 10 min”."""
    s = int(s)
    if s < 60:
        return f"{s} s"
    return f"{s // 60} min {s % 60:02d} s" if s < 3600 else f"{s // 3600} h {s % 3600 // 60:02d} min"


def speed_text(rec, mode):
    """„456 ↓ / 74 ↑ Mb/s” dla mode = internet albo lan; pusty, gdy nie mierzono."""
    res = ((rec.get("extra") or {}).get("predkosc_" + mode) or {}).get("results") or {}
    parts = [f"{num(res[k]['mbps'])} {a}" for k, a in (("down", "↓"), ("up", "↑")) if k in res]
    return " / ".join(parts) + " Mb/s" if parts else ""


def ping_text(rec):
    """„10 min 00 s, 2 przerwy (14 s)”; pusty, gdy nie mierzono."""
    p = (rec.get("extra") or {}).get("ping")
    if not p:
        return ""
    n, lost = len(p["outages"]), [p[k]["lost"] for k in ("gateway", "internet") if p[k]["lost"] < p[k]["sent"]]
    if n:
        what = f"{n} {'przerwa' if n == 1 else 'przerwy' if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else 'przerw'}"
        what += f" ({fmt_long(sum(o['seconds'] for o in p['outages']))})"
    else:
        what = "nic nie odpowiada" if not lost else "pojedyncze straty" if any(lost) else "bez strat"
    return f"{fmt_long(p['duration_s'])}, {what}"


def save(name, when, duration_s, results, clock_ok=True, extra=None):
    """Zapisuje pomiar (when = „RRRR-MM-DD GG:MM:SS”, chwila końca testu).
    extra: pomiary na żądanie z tego samego gniazda – ping, predkosc_internet, predkosc_lan.

    Ten sam test zapisany drugi raz pod inną nazwą = zmiana nazwy, nie drugi wpis.
    """
    day, hms = when.split(" ")
    ident = hms.replace(":", "")
    folder = os.path.join(BASE, day)
    os.makedirs(folder, exist_ok=True)
    rec = {"name": name, "time": when, "clock_ok": clock_ok, "duration_s": duration_s,
           **summarize(results), "results": results, "extra": extra or {}}
    path = os.path.join(folder, f"{ident}_{slug(name)}.json")
    for old in os.listdir(folder):                        # uwagi wpisane wcześniej zostają
        if old.startswith(ident + "_") and old.endswith(".json"):
            try:
                with open(os.path.join(folder, old)) as f:
                    rec["note"] = json.load(f).get("note") or ""
            except (OSError, ValueError):
                pass
    _write(path, rec)
    for old in os.listdir(folder):
        if old.startswith(ident + "_") and os.path.join(folder, old) != path:
            os.remove(os.path.join(folder, old))
    unmark_sent(path)
    return path


def save_walk(name, when, duration_s, walk, clock_ok=True):
    """Obchód z Wi-Fi (2026-12-26) obok gniazd: ta sama lista, uwagi, wysyłka i raport PDF. Zapis po każdym miejscu do tego samego pliku.
    walk = {"ssid", "connected", "places": ocenione przez obchod.review}"""
    day, hms = when.split(" ")
    folder = os.path.join(BASE, day)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{hms.replace(':', '')}_{slug(name)}.json")
    n = {s: [p["name"] for p in walk["places"] if p["status"] == s] for s in ("OK", "UWAGA", "BŁĄD")}
    rec = {"kind": "obchod", "name": name, "time": when, "clock_ok": clock_ok, "duration_s": duration_s,
           "status": "BŁĄD" if n["BŁĄD"] else "UWAGA" if n["UWAGA"] else "OK", "ok": len(n["OK"]), "total": len(walk["places"]),
           "warn": n["UWAGA"], "fail": n["BŁĄD"], "speed": "", "switch": "", "switch_mac": "", "port": "", "poe": "", "ip": "",
           "results": [], "extra": {}, "walk": walk}
    try:
        with open(path) as f:
            rec["note"] = json.load(f).get("note") or ""
    except (OSError, ValueError):
        pass
    _write(path, rec)
    unmark_sent(path)
    return path


def is_walk(rec):
    return rec.get("kind") == "obchod"


def _write(path, rec):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(rec, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def set_note(path, text):
    """Uwagi do zapisanego gniazda, np. wynik z innego przyrządu."""
    with open(path) as f:
        rec = json.load(f)
    rec["note"] = text
    _write(path, rec)
    unmark_sent(path)


def unsent_pdfs():
    sent = sent_set()
    days = [d for d in os.listdir(BASE) if DAY.fullmatch(d)] if os.path.isdir(BASE) else []
    return [p for d in days for f in os.listdir(os.path.join(BASE, d)) if f.endswith(".pdf")
            for p in [f"{d}/{f}"] if p not in sent]


def load(limit=300):
    """Pomiary od najnowszego; każdy ma dodatkowo „path” i „sent”."""
    out, sent = [], sent_set()
    days = sorted((d for d in os.listdir(BASE) if DAY.fullmatch(d)), reverse=True) if os.path.isdir(BASE) else []
    for d in days:
        for f in sorted(os.listdir(os.path.join(BASE, d)), reverse=True):
            if not f.endswith(".json"):
                continue
            path = os.path.join(BASE, d, f)
            try:
                with open(path) as fh:
                    rec = json.load(fh)
            except (OSError, ValueError):
                continue
            rec.update(path=path, sent=f"{d}/{f}" in sent)
            out.append(rec)
            if len(out) >= limit:
                return out
    return out


def suggest(recs, today, when=None):
    """Podpowiedź nazwy: ten sam test → jego nazwa; „salon 1” → „salon 2”; pierwszy w dniu → „gniazdo 1”."""
    recs = [r for r in recs if not is_walk(r)]
    same = next((r for r in recs if r["time"] == when), None)
    if same:
        return same["name"]
    day = [r for r in recs if r["time"].startswith(today)]
    if not day:
        return "gniazdo 1"
    used = {r["name"].lower() for r in day}
    m = re.fullmatch(r"(.*?)(\d+)", day[0]["name"])
    return next_number(m or re.fullmatch(r"(.*?)(\d+)", day[0]["name"] + " 1"), used)


def next_number(m, used):
    """Następna wolna nazwa po „salon 1” (m = dopasowanie nazwy i numeru, used = zajęte, małymi literami)."""
    base, n = m.group(1), int(m.group(2)) + 1
    while f"{base}{n}".lower() in used:
        n += 1
    return f"{base}{n}"


# ---------------------------------------------------------------- wysyłka
def sent_set():
    try:
        with open(os.path.join(BASE, "wyslane.json")) as f:
            return set(json.load(f))
    except (OSError, ValueError):
        return set()


def _write_sent(items):
    tmp = os.path.join(BASE, "wyslane.json.tmp")
    with open(tmp, "w") as f:
        json.dump(sorted(items), f)
    os.replace(tmp, tmp[:-4])


def unmark_sent(path):
    s, key = sent_set(), os.path.relpath(path, BASE)
    if key in s:
        _write_sent(s - {key})


def day_table(day, recs):
    """README.md dnia – GitHub pokazuje go od razu po wejściu do folderu."""
    def c(x):
        return str(x or "–").replace("|", "\\|").replace("\n", " ")
    more = [(head, fn) for head, fn in (("Internet", lambda r: speed_text(r, "internet")),
                                        ("Sieć lokalna", lambda r: speed_text(r, "lan")), ("Długi ping", ping_text))
            if any(fn(r) for r in recs)]                   # kolumny tylko wtedy, gdy ktoś to mierzył
    L = [f"# Pomiary gniazd · {day}", "",
         "| Godzina | Gniazdo | Switch | Port | Link | Adres IP | Wynik | " + "".join(h + " | " for h, _ in more) + "Uwagi |",
         "|---" * (8 + len(more)) + "|"]
    for r in sorted(recs, key=lambda r: r["time"]):
        icon = {"OK": "✅", "UWAGA": "⚠️", "BŁĄD": "❌"}[r["status"]]
        notes = ([r["note"]] if r.get("note") else []) + ["błąd: " + x for x in r["fail"]] + ["uwaga: " + x for x in r["warn"]]
        if not r.get("clock_ok", True):
            notes.append("zegar testera nie był ustawiony")
        L.append(f"| {r['time'][11:16]} | **{c(r['name'])}** | {c(r['switch'] or r['switch_mac'])} | {c(r['port'])} | "
                 f"{r['speed'] + ' Mb/s' if r['speed'] else '–'} | {c(r['ip'])} | {icon} {r['ok']}/{r['total']} OK | "
                 + "".join(c(fn(r)) + " | " for _, fn in more) + f"{c(', '.join(notes))} |")
    for r in sorted(recs, key=lambda r: r["time"]):
        outs = ((r.get("extra") or {}).get("ping") or {}).get("outages") or []
        if outs:
            L += ["", f"### Przerwy: {c(r['name'])}", ""] + [
                f"- {o['start'][11:]}: {fmt_long(o['seconds'])}, {o['cause']}" for o in outs[:50]]
            if len(outs) > 50:
                L.append(f"- … i {len(outs) - 50} kolejnych")
    for r in filter(is_walk, recs):
        L += ["", f"### {c(r['name'])}", ""] + [f"- {c(p['name'])}: {p['status']}, {p['signal']} dBm, {c(p['text'])}" for p in r["walk"]["places"]]
    return "\n".join(L) + "\n"


def _git(*args, ssh="", timeout=60):
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0",
           "GIT_SSH_COMMAND": "ssh -o BatchMode=yes -o ConnectTimeout=8 " + ssh}
    p = subprocess.run(["git", "-C", REPO_DIR, *args], capture_output=True, text=True, timeout=timeout, env=env)
    return p.returncode, (p.stdout + p.stderr).strip()


def _mtime(path):
    try:
        return os.stat(path).st_mtime_ns
    except OSError:
        return None


def _has_ipv4(ifname):
    try:
        out = subprocess.run(["ip", "-4", "-o", "addr", "show", "dev", ifname], capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return " inet " in out


def send():
    """Zwraca (kod, komunikat): 0 = wysłane."""
    recs = load(100000)
    copied = {}                                       # plik → czas zmiany w chwili kopiowania
    todo = [r for r in recs if not r["sent"]]
    pdfs = unsent_pdfs()
    if not todo and not pdfs:
        return 0, "Wszystko jest już wysłane"
    if not os.path.isdir(os.path.join(REPO_DIR, ".git")):
        return 1, "Brak repozytorium raportów na testerze (report_setup.sh, potem report.sh)"
    for day in sorted({r["time"][:10] for r in todo} | {p[:10] for p in pdfs}):
        dst = os.path.join(REPO_DIR, "pomiary", day)
        os.makedirs(dst, exist_ok=True)
        mine = [r for r in recs if r["time"][:10] == day]
        names = {os.path.basename(r["path"]) for r in mine}
        idents = {n.split("_")[0] for n in names}
        for old in os.listdir(dst):                       # ten sam pomiar pod dawną nazwą
            if old.endswith(".json") and old not in names and old.split("_")[0] in idents:
                os.remove(os.path.join(dst, old))
        for r in mine:
            copied[r["path"]] = _mtime(r["path"])
            shutil.copyfile(r["path"], os.path.join(dst, os.path.basename(r["path"])))
        for p in pdfs:
            if p[:10] == day:
                shutil.copyfile(os.path.join(BASE, p), os.path.join(dst, p[11:]))
        with open(os.path.join(dst, "README.md"), "w") as f:
            f.write(day_table(day, mine))
    _git("add", "-A", "pomiary")
    if _git("diff", "--cached", "--quiet", "--", "pomiary")[0]:
        rc, out = _git("-c", "user.name=lan-tester", "-c", "user.email=lan-tester@localhost", "commit", "-qm",
                       f"Pomiary gniazd: {len(todo)}, raporty PDF: {len(pdfs)}", "--", "pomiary")
        if rc:
            return 1, "Nie udało się przygotować wysyłki: " + out[-150:]
    # Kabel może być w sieci bez internetu – wtedy druga próba idzie przez Wi-Fi, o ile jest połączone (zwykle radio jest wyłączone).
    for ssh in [""] + (["-B wlan0"] if _has_ipv4("wlan0") else []):
        try:
            rc, out = _git("-c", "user.name=lan-tester", "-c", "user.email=lan-tester@localhost",
                           "pull", "-q", "--rebase", "--autostash", ssh=ssh)
            if rc == 0:
                rc, out = _git("push", "-q", ssh=ssh)
        except subprocess.TimeoutExpired:
            rc = 1
        if rc == 0:
            # gniazdo zmienione w trakcie wysyłki (np. dopisany ping) poszło w starej wersji – zostaje do wysłania
            done = {os.path.relpath(p, BASE) for p, t in copied.items() if t is not None and _mtime(p) == t}
            _write_sent(sent_set() | done | set(pdfs))
            return 0, "Wysłano na GitHub\n" + ", ".join(x for x in (f"gniazda: {len(todo)}" if todo else "", f"raporty PDF: {len(pdfs)}" if pdfs else "") if x)
    return 1, "Nie udało się połączyć z GitHubem\nwepnij kabel z internetem – wyniki czekają"


if __name__ == "__main__":
    if sys.argv[1:] != ["--wyslij"]:
        sys.exit(__doc__)
    code, text = send()
    print(text)
    sys.exit(code)

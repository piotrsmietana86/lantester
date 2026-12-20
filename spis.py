"""Spis urządzeń każdej sieci i porównanie skanu „Sąsiedzi” z poprzednimi wizytami (bez roota).

Sieć = MAC bramy + podsieć. Gdy brama jest wirtualna (VRRP/HSRP – ten sam MAC u wielu klientów) albo jej nie ma, liczy się
podsieć i MAC switcha z LLDP albo wspólne urządzenia; gdy MAC bramy jest inny, ale ≥ połowa urządzeń się zgadza – to ta sama sieć
z wymienionym routerem. Wizyta = skany bez przerwy dłuższej niż 12 h; porównanie zawsze z tym, co było znane przed bieżącą wizytą,
a skany jednej wizyty się sumują (ARP łapie tylko urządzenia, które akurat odpowiadają).
Pliki: ~/.local/share/lantester/spis/*.json – w sejfie, bo to MAC-i i adresy klienta.
"""
import hashlib
import json
import os
import time

DIR = os.path.expanduser("~/.local/share/lantester/spis")
VISIT_GAP_S = 12 * 3600
SAME_SHARE = 0.5                       # tyle urządzeń musi się zgadzać, żeby uznać sieć za tę samą bez zgodnej bramy


def random_mac(mac):
    """Adres „lokalnie administrowany” – tak wyglądają losowe MAC-i telefonów i laptopów (prywatność Wi-Fi)."""
    try:
        return bool(int(mac.split(":")[0], 16) & 0x02)
    except (ValueError, IndexError):
        return False


def virtual_gw(mac):
    """MAC routerów zapasowych (VRRP, HSRP) powtarza się u wielu klientów – nie identyfikuje sieci."""
    m = (mac or "").lower()
    return m.startswith(("00:00:5e:00:01:", "00:00:5e:00:02:", "00:00:0c:07:ac:", "00:00:0c:9f:f"))


def _fixed(hosts, known=None):
    """{MAC: host} bez testera i losowych MAC-ów. Karta komputera z kablem i Wi-Fi odpowiada na oba jego adresy –
    zostaje adres zapisany w spisie (`known`: {MAC: dane}), a bez niego pierwszy, żeby nie liczyć „zmiany adresu”."""
    out = {}
    for h in hosts:
        m = h.get("mac")
        if not m or "ten tester" in (h.get("vendor") or "") or random_mac(m):
            continue
        if m not in out or h["ip"] == ((known or {}).get(m) or {}).get("ip"):
            out[m] = h
    return out


def _load_all():
    out = []
    try:
        names = os.listdir(DIR)
    except OSError:
        return out
    for n in names:
        if n.endswith(".json"):
            try:
                with open(os.path.join(DIR, n)) as f:
                    out.append(json.load(f))
            except (OSError, ValueError):
                pass
    return out


def _save(rec):
    os.makedirs(DIR, exist_ok=True)
    path = os.path.join(os.path.realpath(DIR), rec["id"] + ".json")     # spis to dowiązanie do sejfu
    with open(path + ".tmp", "w") as f:
        json.dump(rec, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(path + ".tmp", path)


def _share(rec, macs):
    known = set(rec.get("devices") or {})
    return len(macs & known) / len(macs) if macs else 0.0


def find(net, switch, macs, recs):
    """(spis tej sieci albo None, czy router wymieniony)."""
    gw, sub = (net or {}).get("gw") or "", (net or {}).get("sub") or ""
    same_sub = [r for r in recs if r.get("sub") == sub]
    if gw and not virtual_gw(gw):
        for r in same_sub:
            if r.get("gw") == gw:
                return r, False
    elif switch:
        for r in same_sub:
            if switch in (r.get("switches") or []):
                return r, False
    best = max(same_sub, key=lambda r: _share(r, macs), default=None)
    if best and len(macs) >= 3 and _share(best, macs) >= SAME_SHARE:
        return best, bool(gw and best.get("gw") and gw != best["gw"] and not virtual_gw(gw))
    return None, False


def update(hosts, net, switch=None, now=None):
    """Dopisuje skan do spisu sieci i zwraca porównanie z poprzednimi wizytami (słownik dla `merge`); None bez sieci."""
    if not net or not net.get("sub") or hosts is None:
        return None
    now = now or time.time()
    rnd = sum(1 for h in hosts if random_mac(h.get("mac") or ""))
    rec, router_changed = find(net, switch, set(_fixed(hosts)), _load_all())
    cur = _fixed(hosts, rec and rec.get("devices"))
    if rec is None:
        key = f"{net.get('gw')}|{net['sub']}|{now}"
        rec = {"id": hashlib.sha1(key.encode()).hexdigest()[:16], "gw": net.get("gw") or "", "sub": net["sub"],
               "switches": [], "visits": 0, "visit_start": 0, "last": 0, "devices": {}, "base": {}}
    if now - rec.get("last", 0) > VISIT_GAP_S:            # nowa wizyta: zamrożony stan sprzed niej
        rec["visits"] = rec.get("visits", 0) + 1
        rec["visit_start"] = now
        rec["prev_visit"] = rec.get("last") or None
        rec["base"] = {m: dict(d) for m, d in rec["devices"].items()}
    old_gw = rec.get("gw")
    if router_changed or (net.get("gw") and not virtual_gw(net["gw"]) and not rec.get("gw")):
        rec["gw"] = net["gw"]
    if switch and switch not in rec["switches"]:
        rec["switches"] = (rec["switches"] + [switch])[-8:]
    devs, vs = rec["devices"], rec["visit_start"]
    for m, h in cur.items():
        d = devs.setdefault(m, {"first": now, "visits": 0})
        if d.get("last", 0) < vs:                         # pierwszy raz w tej wizycie
            d["visits"] = d.get("visits", 0) + 1
            if d.get("last"):
                d["prev_last"] = d["last"]                # ostatnio widziane przed tą wizytą (historia, 2026-12-20)
        d.update(ip=h["ip"], vendor=h.get("vendor") or "", last=now)
        if h.get("name"):
            d["name"] = h["name"]
    rec["last"] = now
    _save(rec)
    res = compare(rec, cur, rnd, router_changed)
    res["id"], res["visits_total"] = rec["id"], rec["visits"]
    res["history"] = {m: {k: d[k] for k in ("first", "prev_last", "visits", "label", "note") if d.get(k)} for m, d in devs.items()}
    if router_changed:                                    # stary router na adresie bramy to nie podmiana, tylko wymiana
        res["replaced"] = [x for x in res["replaced"] if x["old_mac"] != old_gw]
    return res


def set_label(rec_id, mac, label, note):
    """Własna nazwa i notatka urządzenia w spisie tej sieci (prośba Piotra 2026-12-20) – w sejfie, jak cały spis."""
    rec = next((r for r in _load_all() if r.get("id") == rec_id), None)
    if not rec:
        return False
    d = rec["devices"].setdefault(mac, {"first": time.time(), "visits": 0})
    for k, v in (("label", label), ("note", note)):
        if v:
            d[k] = v
        else:
            d.pop(k, None)
    _save(rec)
    return True


def stable(d, visits_before):
    """Urządzenie stałe: widziane w co najmniej 2 wizytach i w ≥ 60% z nich (kamera, drukarka, rejestrator)."""
    return visits_before >= 2 and d.get("visits", 0) >= 2 and d["visits"] >= 0.6 * visits_before


def compare(rec, cur, rnd=0, router_changed=False):
    base, devs, vs = rec.get("base") or {}, rec["devices"], rec["visit_start"]
    before = rec["visits"] - 1                            # wizyt przed obecną
    res = {"first": not base, "since": rec.get("prev_visit"), "visits": before, "random": rnd,
           "router_changed": router_changed, "new": [], "missing": [], "moved": [], "replaced": []}
    if not base:
        res["known"] = len(devs)
        return res
    for m, h in cur.items():
        b = base.get(m)
        if not b:
            res["new"].append({"mac": m, "ip": h["ip"], "vendor": h.get("vendor") or "", "name": h.get("name") or ""})
        elif b.get("ip") and b["ip"] != h["ip"]:
            res["moved"].append({"mac": m, "old": b["ip"], "ip": h["ip"], "vendor": h.get("vendor") or ""})
    for m, b in base.items():
        if devs.get(m, {}).get("last", 0) < vs:           # nie było go w żadnym skanie tej wizyty
            res["missing"].append({"mac": m, "ip": b.get("ip"), "vendor": b.get("vendor") or "", "name": b.get("name") or "", "last": b.get("last"),
                                   "stable": stable(b, before)})
            gone_ip = b.get("ip")
            now_on_ip = next((x for x, h in cur.items() if h["ip"] == gone_ip), None)
            if now_on_ip and stable(b, before):
                res["replaced"].append({"ip": gone_ip, "old_mac": m, "mac": now_on_ip, "vendor": cur[now_on_ip].get("vendor") or "",
                                        "old_vendor": b.get("name") or b.get("vendor") or ""})
    res["missing"].sort(key=lambda x: (not x["stable"], x.get("ip") or ""))
    return res


def warn(res):
    return bool(res and (any(x["stable"] for x in res["missing"]) or res["replaced"]))


def date_text(t):
    return time.strftime("%d.%m.%Y", time.localtime(t)) if t else "?"


def short(res):
    """Jedna linia na kafelek (≤ 18 znaków)."""
    if res["first"]:
        return "nowa sieć: spisano"
    n, m = len(res["new"]), sum(1 for x in res["missing"] if x["stable"])
    t = " · ".join([f"nowe {n}"] * bool(n) + [f"brak {m}"] * bool(m)) or "bez zmian"
    return t + " · MAC!" if res["replaced"] and len(t) <= 9 else t + " !" if res["replaced"] else t


def summary(res):
    if res["first"]:
        n = res.get("known", 0)
        w = "urządzenie" if n == 1 else "urządzenia" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else "urządzeń"
        return f"pierwszy skan tej sieci – zapamiętano {n} {w}"
    stab = [x for x in res["missing"] if x["stable"]]
    p = [f"od wizyty {date_text(res['since'])}: nowe {len(res['new'])}, brak {len(res['missing'])}"
         + (f" (stałe {len(stab)})" if stab else "")]
    if res["moved"]:
        p.append(f"zmiana adresu {len(res['moved'])}")
    if res["replaced"]:
        p.append("inny MAC na adresie stałego urządzenia: " + ", ".join(x["ip"] for x in res["replaced"]))
    if res["router_changed"]:
        p.append("router wymieniony")
    if res["random"]:
        p.append(f"losowe MAC (telefony) {res['random']} – nie porównywane")
    return " · ".join(p)


def merge(arp, res):
    """Dopisuje porównanie do wyniku „Sąsiedzi” (kafelek, podsumowanie, stan)."""
    if not res or not arp:
        return arp
    st = arp["status"]
    if warn(res) and st in ("OK", "POMINIĘTO"):
        st = "UWAGA"
    L = (arp.get("short") or arp["summary"]).split("\n")
    L = L[:1] + [short(res)] + L[1:]
    return {**arp, "status": st, "summary": arp["summary"] + " · " + summary(res), "short": "\n".join(L[:5]), "changes": res}

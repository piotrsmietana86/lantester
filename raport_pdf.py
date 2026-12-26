"""Raport PDF dla klienta z zapisanych gniazd jednego dnia (używa aplikacja; bez roota).

Nie zawiera listy urządzeń, adresów MAC ani zewnętrznego adresu IP – dokument trafia do obcych rąk.
"""
import html
import json
import os
import re
import time

from PySide6.QtCore import QMarginsF, QRectF, QSizeF, Qt
from PySide6.QtGui import (QAbstractTextDocumentLayout, QColor, QFont, QPageLayout, QPageSize, QPainter, QPalette,
                           QPdfWriter, QTextDocument)

import pomiary

CONF = os.path.expanduser("~/.config/lantester/raport.json")
COLOR = {"OK": "#1a7f37", "UWAGA": "#9a6700", "BŁĄD": "#cf222e"}
WORD = {"OK": "sprawne", "UWAGA": "z uwagami", "BŁĄD": "z błędami"}
MONTHS = ("stycznia lutego marca kwietnia maja czerwca lipca sierpnia września października listopada grudnia").split()
DPI = 300
# Testy w raporcie: nazwa w silniku → nazwa dla klienta. Kolejność jak na ekranie.
TESTS = {"Link": "Połączenie", "Autonegocjacja": "Uzgadnianie prędkości", "Błędy karty": "Błędy transmisji",
         "Switch (LLDP)": "Przełącznik i port", "VLAN": "VLAN", "Serwery DHCP": "Serwery DHCP",
         "Sąsiedzi (ARP)": "Urządzenia w sieci", "Adres IP": "Przydzielony adres", "Brama": "Router (brama)",
         "Internet": "Internet", "IPv6": "IPv6", "DNS i porty": "Nazwy (DNS) i strony",
         "Własne cele": "Wskazane urządzenia"}
PAGE_ROWS = 55                         # tyle wierszy mieści strona szczegółów


def load_conf():
    try:
        with open(CONF) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_conf(d):
    os.makedirs(os.path.dirname(CONF), exist_ok=True)
    path = os.path.realpath(CONF)                  # dowiązanie do sejfu ma zostać dowiązaniem
    with open(path + ".tmp", "w") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(path + ".tmp", path)


def day_text(day):
    y, m, d = day.split("-")
    return f"{int(d)} {MONTHS[int(m) - 1]} {y}"


def e(x):
    return html.escape(str(x if x not in (None, "") else "–"))


def public(text):
    """Skrót testu bez adresów MAC."""
    return re.sub(r"\b(?:[0-9a-f]{2}:){5}[0-9a-f]{2}\b", "", str(text), flags=re.I).replace(" ·  · ", " · ").strip(" ·")


def port_of(r):
    return " · ".join(x for x in (r.get("switch"), r.get("port"), r.get("poe")) if x)


def head(text, size, top, new_page=False):
    """Nagłówek; h1–h3 Qt skaluje po swojemu, więc zwykły akapit z podanym rozmiarem."""
    brk = "page-break-before: always; " if new_page else ""
    return (f"<p style='{brk}margin-top: {0 if new_page else top}px; margin-bottom: 14px;'>"
            f"<span style='font-size: {size}pt; font-weight: 600;'>{text}</span></p>")


def extra_rows(r):
    """Porty wychodzące i uwagi bezpieczeństwa z „Usług” (A na liście Sąsiedzi) – (etykieta, stan, tekst). 2026-12-19"""
    ex, rows = r.get("extra") or {}, []
    link = next((x for x in r.get("results") or [] if x and x["name"] == "Link"), {})
    if link.get("status") == "OK" and (link.get("details") or {}).get("_port_limit"):      # port 100 Mb/s (2026-12-24)
        rows.append(("Okablowanie", "", "Łącze 100 Mb/s używa dwóch z czterech par kabla. Pozostałe dwie nie były sprawdzone – "
                                        "przed wymianą przełącznika na 1 Gb/s sprawdzić kabel."))
    eg = ex.get("porty_wychodzace")
    if eg:
        txt = ("zablokowane: " + ", ".join(map(str, eg["blocked"])) if eg.get("blocked") else "wszystkie sprawdzone przechodzą")
        rows.append(("Porty wychodzące", eg.get("status", ""), txt + (f" ({eg['error']})" if eg.get("error") else "")))
    cz = ex.get("czuwanie")                         # czuwanie (2026-12-20): zdarzenia z godziną, bez MAC-ów
    if cz:
        import re
        import time as _t
        bad = [e for e in cz.get("events") or [] if e.get("level") in ("BŁĄD", "UWAGA")]
        st = "BŁĄD" if any(e["level"] == "BŁĄD" for e in bad) else "UWAGA" if bad else "OK"
        h, m = divmod(round(cz.get("secs", 0) / 60), 60)
        txt = f"od {cz.get('start', '')}, {h} h {m} min: " + (f"zdarzeń {len(bad)}" if bad else "bez zdarzeń")
        def nomac(t):
            t = re.sub(r"(?i)\b[0-9a-f]{2}(:[0-9a-f]{2}){5}\b", "", t)
            return re.sub(r"\s*\(był\s*\)|:\s*$", "", re.sub(r"MAC:\s*", "MAC ", t)).strip()
        lines = [f"{_t.strftime('%H:%M', _t.localtime(e['t']))} {nomac(e['text'])}" for e in bad[:12]]
        rows.append(("Czuwanie", st, txt + ("; " + "; ".join(lines) if lines else "") + (" …" if len(bad) > 12 else "")))
    vl = ex.get("vlany")                            # test w VLAN-ach (2026-12-20)
    if vl:
        parts = []
        for m in vl.get("vlans") or []:
            srv = m.get("servers") or []
            parts.append(f"VLAN {m['id']}: " + (", ".join(f"DHCP {x['server']}, oferta {x.get('offer')}" for x in srv) if srv else "brak DHCP"))
        bad = any(not m.get("servers") or len(m["servers"]) > 1 for m in vl.get("vlans") or [])
        rows.append(("Test w VLAN-ach", "UWAGA" if bad else "OK", "; ".join(parts)))
    tr = ex.get("trasa")                            # trasa z jakością przeskoków (2026-12-20)
    if tr:
        rows.append(("Trasa do internetu", tr.get("status", ""), f"pomiar {tr.get('seconds', 0)} s: {tr.get('text', '')}"))
    dn = ex.get("dns_porownanie")                   # porównanie serwerów DNS (2026-12-20)
    if dn:
        loc = [x for x in dn.get("rows") or [] if x.get("local")]
        txt = "; ".join(f"{x['server']}: {x['warm'] or 0:.0f} / {x['cold'] or 0:.0f} ms" for x in loc) or "sieć nie podała serwera"
        rows.append(("Serwery DNS", dn.get("status", ""), txt + " (znane / nowe nazwy)" + ("; " + "; ".join(dn["warnings"]) if dn.get("warnings") else "")))
    cs = ex.get("czas")                             # zgodność czasu (2026-12-24)
    if cs:
        loc = "; ".join(f"{x['server']}: {x['text']}" for x in cs.get("rows") or [] if x.get("local"))
        rows.append(("Czas w sieci", cs.get("status", ""), "; ".join(cs.get("warnings") or []) or loc or "internetowe serwery czasu dostępne"))
    iz = ex.get("izolacja")                         # izolacja gości (2026-12-24)
    if iz:
        rows.append(("Izolacja sieci gości", iz.get("status", ""), "; ".join(iz.get("warnings") or []) or iz.get("summary", "")))
    zn = ex.get("znikniete")                        # „Co zniknęło?” (2026-12-24): próby z nazwami, bez nazw i adresów urządzeń
    if zn:
        import rodzaj
        parts = []
        for p in zn.get("rounds") or []:
            kinds = ", ".join(rodzaj.summary([d.get("kind") or "inne" for d in p["devices"]]))
            parts.append(f"{p['name']}: urządzeń {len(p['devices'])} ({kinds})" + (f", nie wróciło do końca pomiaru: {p['missing']}" if p.get("missing") else ""))
        rows.append(("Próby odłączania", "", "; ".join(parts)))
    sw = next((x for x in r.get("results") or [] if x and x["name"] == "Switch (LLDP)"), {})
    if (sw.get("details") or {}).get("firmware_age"):
        rows.append(("Oprogramowanie przełącznika", "UWAGA", sw["details"]["firmware_age"]))
    rb = ex.get("rozgloszenia")                     # pomiar na żywo (2026-12-20)
    if rb:
        st = "BŁĄD" if rb.get("loop_s") or rb.get("peak", 0) >= 1500 else "UWAGA" if rb.get("peak", 0) >= 300 else "OK"
        mins = max(1, round(rb.get("secs", 0) / 60))
        rows.append(("Rozgłoszenia w sieci", st, f"pomiar {mins} min: średnio {rb.get('avg', 0):.0f}/s, najwięcej {rb.get('peak', 0)}/s"
                     + (f"; pętla przez {rb['loop_s']} s" if rb.get("loop_s") else "")))
    done = set()
    for ip, u in sorted((ex.get("uslugi") or {}).items()):
        if u.get("warnings"):
            done.add(ip)
            rows.append((f"Bezpieczeństwo: {u.get('name') or ip} ({ip})", "UWAGA", "; ".join(u["warnings"])))
    for v in ex.get("producenci") or []:           # rozpoznane protokołem producenta (Hikvision…), bez numeru seryjnego
        if v.get("warnings") and v["ip"] not in done:
            done.add(v["ip"])
            rows.append((f"Bezpieczeństwo: {v['vendor']} {v.get('model') or ''} ({v['ip']})".replace("  ", " "), "UWAGA",
                         "; ".join(v["warnings"])))
    return rows


def title(recs):
    return "Raport z pomiarów sieci" + (" LAN" if not any(map(pomiary.is_walk, recs)) else " Wi-Fi" if all(map(pomiary.is_walk, recs)) else " LAN i Wi-Fi")


FOOT_WALK = ("<p class='m'><br>Zasięg mierzony anteną testera, wewnątrz jego obudowy. Telefon albo laptop może mieć w tym samym miejscu "
             "sygnał o kilka dBm inny.</p>")


def walk_summary(r):
    import obchod
    return obchod.summary(r["walk"]["places"])


def walk_html(walks, gap):
    """Obchód z Wi-Fi (2026-12-26): miejsca od najsłabszego, nadajniki literami zamiast MAC-ów."""
    if not walks:
        return []
    import obchod
    H = []
    for r in walks:
        w = r["walk"]
        H.append(head(f"Zasięg Wi-Fi: {e(w['ssid'])}", 12, gap(40)))
        H.append("<p class='m'>Od najsłabszego miejsca. " + ("Pomiar po połączeniu z siecią." if w["connected"] else "Sam sygnał, bez łączenia z siecią.")
                 + " Sygnał od –67 dBm w górę jest dobry, poniżej –75 dBm bardzo słaby.</p>")
        con = w["connected"]
        heads = ["Miejsce", "Wynik", "Sygnał"] + ["Router odpowiada", "Zgubione"] * con + ["Nadajnik", "Uwagi"]
        H.append("<table class='t' width='100%' style='border-collapse: collapse; border-color: #c4ccd4;' cellspacing='0' cellpadding='4' border='1'><thead><tr>"
                 + "".join(f"<th align='left' bgcolor='#e8edf3'>{h}</th>" for h in heads) + "</tr></thead>")
        for p in obchod.ranked(w["places"]):
            row = [f"<b>{e(p['name'])}</b>", f"<span style='color:{COLOR[p['status']]}'><b>{p['status']}</b></span>",
                   e(f"{p['signal']} dBm" if p["signal"] is not None else None)]
            row += [e(f"{p['rtt']:.1f} ms".replace(".", ",") if p.get("rtt") is not None else None),
                    e(f"{p['loss']}%" if p.get("loss") is not None else None)] if con else []
            row += [e(obchod.where(p).removeprefix("nadajnik ")), e(p["text"])]
            H.append("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>")
        H.append("</table>")
        if r.get("note"):
            H.append(f"<p>Uwagi: {e(r['note'])}</p>")
    return H


def build_html(recs, day, client, author, compact=False):
    """compact: bez przejść do nowej strony – gdy całość mieści się na jednej (1–2 gniazda)."""
    recs = sorted(recs, key=lambda r: r["time"])
    every, walks = recs, [r for r in recs if pomiary.is_walk(r)]
    recs = [r for r in recs if not pomiary.is_walk(r)]
    gap = (lambda px: px // 3) if compact else (lambda px: px)     # na jednej stronie mniejsze odstępy
    n = {s: sum(r["status"] == s for r in recs) for s in COLOR}
    H = [head(title(every), 18, 0), "<table cellpadding='3'>"]
    for k, v in (("Klient / obiekt", client), ("Data pomiarów", day_text(day)), ("Wykonawca", author)):
        if v:
            H.append(f"<tr><td><span class='m'>{k}:</span></td><td><b>{e(v)}</b></td></tr>")
    H.append("</table>" + head("Podsumowanie", 12, gap(40)))
    if recs:
        H.append("<p>Sprawdzone gniazda: <b>%d</b>" % len(recs))
        H += [f" · <span style='color:{COLOR[s]}'><b>{n[s]}</b> {WORD[s]}</span>" for s in COLOR if n[s]]
        H.append("</p>")
    for r in walks:
        H.append(f"<p>Zasięg Wi-Fi „{e(r['walk']['ssid'])}”: miejsc {r['total']}, <span style='color:{COLOR[r['status']]}'>{e(walk_summary(r))}</span></p>")
    if not all(r.get("clock_ok", True) for r in every):
        H.append("<p class='m'>Zegar testera nie był ustawiony przy części pomiarów – data i godzina mogą być błędne.</p>")
    if not recs:
        return "".join(H + walk_html(walks, gap) + [FOOT_WALK])
    net, lan = any(pomiary.speed_text(r, "internet") for r in recs), any(pomiary.speed_text(r, "lan") for r in recs)
    heads = ["Gniazdo", "Godz.", "Wynik", "Łącze", "Przełącznik i port"] + ["Internet"] * net + ["Sieć lokalna"] * lan + ["Uwagi"]
    H.append("<table class='t' width='100%' style='border-collapse: collapse; border-color: #c4ccd4;' cellspacing='0' cellpadding='5' border='1'><thead><tr>" +
             "".join(f"<th align='left' bgcolor='#e8edf3'>{h}</th>" for h in heads) + "</tr></thead>")
    for r in recs:
        row = [f"<b>{e(r['name'])}</b>", r["time"][11:16], f"<span style='color:{COLOR[r['status']]}'><b>{r['status']}</b></span>",
               e(r["speed"] and r["speed"] + " Mb/s"), e(port_of(r))]
        row += [e(pomiary.speed_text(r, "internet"))] * net + [e(pomiary.speed_text(r, "lan"))] * lan + [e(r.get("note"))]
        H.append("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>")
    H.append("</table>")

    bad = [(r, x) for r in recs for x in r["results"] if x and x["status"] in ("UWAGA", "BŁĄD")]
    bad += [(r, {"status": st, "name": lab, "summary": txt}) for r in recs for lab, st, txt in extra_rows(r) if st in ("UWAGA", "BŁĄD")]
    if bad:
        H.append(head("Co wymaga uwagi", 12, gap(50)))
        for r, x in bad:
            H.append(f"<p><span style='color:{COLOR[x['status']]}'><b>{x['status']}</b></span> · <b>{e(r['name'])}</b> · "
                     f"{e(TESTS.get(x['name'], x['name']))}: {e(public(x['summary']))}</p>")

    H += walk_html(walks, gap)
    H.append(head("Wyniki szczegółowe", 12, gap(40) if compact else 0, new_page=not compact))
    used = 3
    for r in recs:
        rows = []
        for x in filter(None, r["results"]):
            rows.append((TESTS.get(x["name"], x["name"]), x["status"], public(x["summary"])))
            rows += [("\u00a0\u00a0\u00a0" + t["name"], t["status"], f"{t['text']} · {t['addr']}") for t in x.get("targets") or []]
        for label, text in (("Prędkość internetu", pomiary.speed_text(r, "internet")),
                            ("Prędkość w sieci lokalnej", pomiary.speed_text(r, "lan")), ("Długi test ciągłości", pomiary.ping_text(r)),
                            ("Uwagi", r.get("note"))):
            if text:
                rows.append((label, "", text))
        rows += [(a, st, public(t)) for a, st, t in extra_rows(r)]
        outs = ((r.get("extra") or {}).get("ping") or {}).get("outages") or []
        need = 4 + sum(max(1, -(-len(t) // 70), -(-len(a) // 30)) for a, _, t in rows) + (2 if outs else 0)
        H.append(head(f"{e(r['name'])} <span style='color:{COLOR[r['status']]}'>· {r['status']}</span>", 10, gap(45),
                      new_page=not compact and used + need > PAGE_ROWS))     # tabela gniazda nie dzieli się między strony
        used = need if used + need > PAGE_ROWS else used + need
        H.append("<table class='t' width='100%' style='border-collapse: collapse; border-color: #c4ccd4;' cellspacing='0' cellpadding='2' border='1'>")
        for label, st, text in rows:
            H.append(f"<tr><td width='28%'>{e(label)}</td><td width='14%'><span style='color:{COLOR.get(st, '#57606a')}'>{st}</span></td>"
                     f"<td width='58%'>{e(text)}</td></tr>")
        H.append("</table>")
        if outs:
            H.append("<p class='m'>Przerwy: " + "; ".join(
                f"{o['start'][11:]} – {pomiary.fmt_long(o['seconds'])} ({e(o['cause'])})" for o in outs[:20]) +
                (f"; i {len(outs) - 20} kolejnych" if len(outs) > 20 else "") + "</p>")
    H.append("<p class='m'><br>Pomiary sprawdzają działanie sieci na gnieździe w chwili testu. "
             "Raport nie jest certyfikatem okablowania według norm ISO/IEC 11801 ani TIA‑568.</p>")
    return "".join(H + [FOOT_WALK] * bool(walks))


CSS = """p { margin-top: 3px; margin-bottom: 3px; } .m { color: #57606a; } .t td, .t th { font-size: 8pt; }"""


def build(recs, day, client, author, path):
    """Tworzy PDF A4; zwraca liczbę stron."""
    tmp = path + ".tmp"
    w = QPdfWriter(tmp)
    w.setResolution(DPI)
    w.setPageLayout(QPageLayout(QPageSize(QPageSize.PageSizeId.A4), QPageLayout.Orientation.Portrait, QMarginsF(15, 14, 15, 12),
                                QPageLayout.Unit.Millimeter))
    w.setTitle(title(recs) + (f" – {client}" if client else ""))
    w.setCreator("lantester")
    page = QRectF(0, 0, w.width(), w.height())
    foot_h = DPI * 0.3
    body = QSizeF(page.width(), page.height() - foot_h)
    doc = QTextDocument()
    doc.documentLayout().setPaintDevice(w)
    doc.setDocumentMargin(0)
    base = QFont("DejaVu Sans")
    base.setPointSizeF(9)
    doc.setDefaultFont(base)
    doc.setDefaultStyleSheet(CSS)
    doc.setPageSize(body)
    doc.setHtml(build_html(recs, day, client, author, compact=True))
    if doc.pageCount() > 1:                            # nie mieści się na jednej stronie – szczegóły od nowej
        doc.setHtml(build_html(recs, day, client, author))
    n = doc.pageCount()
    p = QPainter(w)
    if not p.isActive():
        raise OSError(5, "nie można utworzyć pliku")
    foot = QFont("DejaVu Sans")
    foot.setPointSizeF(7.5)
    for i in range(n):
        if i:
            w.newPage()
        p.save()
        p.translate(0, -i * body.height())
        ctx = QAbstractTextDocumentLayout.PaintContext()
        ctx.clip = QRectF(0, i * body.height(), body.width(), body.height() - 5)   # bez skrawka następnej strony
        pal = QPalette()                               # ciemny motyw aplikacji nie może trafić na papier
        pal.setColor(QPalette.ColorRole.Text, QColor("#1f2328"))
        ctx.palette = pal
        p.setClipRect(ctx.clip)
        doc.documentLayout().draw(p, ctx)
        p.restore()
        p.setFont(foot)
        p.setPen(QColor("#57606a"))
        r = QRectF(0, page.height() - foot_h * 0.7, page.width(), foot_h * 0.7)
        p.drawText(r, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom, " · ".join(x for x in (client, day_text(day)) if x))
        p.drawText(r, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom, f"strona {i + 1} z {n}")
    p.end()
    with open(tmp, "rb") as f:
        os.fsync(f.fileno())
    os.replace(tmp, path)
    return n


def create(day, client, author):
    """Raport z gniazd danego dnia, zapisany obok nich. Zwraca (ścieżka, liczba gniazd, liczba stron)."""
    recs = [r for r in pomiary.load(100000) if r["time"].startswith(day)]
    if not recs:
        raise OSError(2, "brak pomiarów z tego dnia")
    name = "raport_" + (pomiary.slug(client) if client else time.strftime("%H%M%S")) + f"_{day}.pdf"
    path = os.path.join(pomiary.BASE, day, name)
    n = build(recs, day, client, author, path)
    pomiary.unmark_sent(path)
    return path, len(recs), n

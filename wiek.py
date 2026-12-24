"""Wiek oprogramowania urządzeń (prośba Piotra 2026-12-24) – tylko z tego, co urządzenie samo podaje i co da się ustalić na pewno.

Data w wersji albo opisie (Hikvision, Dahua, XMeye, UniFi, Cisco, jądro Linuksa) = wiek wprost. Sam numer wersji tylko wtedy, gdy
granica jest pewna: RouterOS, Dropbear (rok jest w numerze), bardzo stare OpenSSH, serwery WWW Windows bez wsparcia. Zwykłe numery
OpenSSH, Apache czy nginx celowo bez uwagi: systemy łatają stare wersje bez zmiany numeru i alarm byłby fałszywy.
"""
import re
import time

OLD_YEARS = 3                       # oprogramowanie starsze = uwaga „sprawdź aktualizację”
OLD_LIB_YEARS = 8                   # pojedynczy program (SSH) żyje dłużej niż całe oprogramowanie urządzenia
MONTHS = {m: i for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
IIS = {5: "Windows 2000/XP", 6: "Windows Server 2003", 7: "Windows Server 2008 lub Windows 7", 8: "Windows Server 2012"}


def years(date):
    """Pełne lata od daty (RRRR, MM, DD); None, gdy data zła albo z przyszłości (nieustawiony zegar testera)."""
    try:
        if not (1 <= date[1] <= 12 and 1 <= date[2] <= 31):
            return None
        t = time.mktime((*date, 0, 0, 0, 0, 0, -1))
    except (OverflowError, ValueError):
        return None
    age = (time.time() - t) / (365.25 * 86400)
    return age if 0 < age < 40 else None


def _lat(n):
    return "lata" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else "lat"


def old(date):
    age = years(date)
    if age and age > OLD_YEARS:
        return f"oprogramowanie z {date[0]} r. (ponad {int(age)} {_lat(int(age))}) – sprawdź aktualizację u producenta"
    return None


def ubnt_date(fw):
    """„UVC.S2L.v4.69.55.67.0_230127.1313”, „…v8.7.11.46972.220614.0420” → data kompilacji (RR MM DD . GGMM na końcu)."""
    m = re.search(r"[._](\d{2})(\d{2})(\d{2})\.\d{4}$", fw or "")
    d = m and (2000 + int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return d if d and 1 <= d[1] <= 12 and 1 <= d[2] <= 31 else None


def routeros(text):
    """MNDP: „7.16.1 (stable) 2024-10-10 14:03:32” – data wprost; starsze podają sam numer: 6.49.7 i 7.6 są z października 2022."""
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", text or "")
    if m:
        return old(tuple(map(int, m.groups())))
    m = re.match(r"\s*(\d+)\.(\d+)(?:\.(\d+))?", text or "")
    if not m:
        return None
    v = tuple(int(x or 0) for x in m.groups())
    if v < (6, 42, 1):
        return (f"RouterOS {m.group(0).strip()} ma znaną lukę Winbox (CVE-2018-14847), przez którą można odczytać hasła – "
                "zaktualizuj i zmień hasła")
    if (v < (6, 49, 7) and v[:2] != (6, 48)) or (v[0] == 7 and v < (7, 6, 0)):
        if years((2022, 10, 1)) and years((2022, 10, 1)) > OLD_YEARS:
            return f"RouterOS {m.group(0).strip()} jest sprzed października 2022 r. – sprawdź aktualizację"
    return None


def from_descr(text):
    """Opis systemu z LLDP, CDP albo SNMP: data kompilacji Cisco IOS lub jądra Linuksa."""
    t = text or ""
    m = re.search(r"Compiled \w{3} (\d{1,2})-(\w{3})-(\d{2,4})", t)
    if m and m.group(2).lower() in MONTHS:
        y = int(m.group(3))
        return old((y if y > 1000 else 1900 + y if y >= 90 else 2000 + y, MONTHS[m.group(2).lower()], int(m.group(1))))
    m = re.search(r"\b(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun) (\w{3}) +(\d{1,2}) \d\d:\d\d:\d\d (?:[A-Z+\-\d]{2,6} )?(\d{4})\b", t)
    if m and m.group(1).lower() in MONTHS:
        return old((int(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2))))
    return None


def from_service(x):
    """Uwagi z tego, co usługa mówi o sobie (wpis z uslugi.scan)."""
    out, port, info, srv = [], x.get("port"), x.get("info") or "", x.get("server") or ""
    m = re.search(r"dropbear_(20\d\d)\.", info)
    if m:
        n = time.localtime().tm_year - int(m.group(1))
        if OLD_LIB_YEARS < n < 40:
            out.append(f"program SSH z {m.group(1)} r. (Dropbear, {n} {_lat(n)}) – stare oprogramowanie, sprawdź aktualizację")
    m = re.search(r"OpenSSH_(?:for_Windows_)?(\d+)\.(\d+)", info)
    if m and (int(m.group(1)), int(m.group(2))) < (7, 0):
        out.append(f"bardzo stary program SSH (OpenSSH {m.group(1)}.{m.group(2)}, sprzed 2015 r.) – sprawdź aktualizację")
    m = re.search(r"Microsoft-IIS/(\d+)", srv)
    if m and int(m.group(1)) in IIS:
        out.append(f"{IIS[int(m.group(1))]} – system bez aktualizacji bezpieczeństwa Microsoftu")
    if re.match(r"Boa/", srv):
        out.append("serwer WWW Boa – nierozwijany od 2005 r., częsty w starych kamerach; nie wystawiać do internetu")
    if re.search(r"Apache/(1\.|2\.[02]\.)", srv):
        out.append("serwer WWW Apache 2.2 lub starszy – bez wsparcia od 2018 r.")
    tls = (x.get("cert") or {}).get("tls")
    if tls in ("SSLv3", "TLSv1", "TLSv1.1"):
        out.append(f"szyfrowanie strony (port {port}) najwyżej {tls.replace('TLSv1', 'TLS 1').replace('SSLv', 'SSL ')} – wycofane, "
                   "nowe przeglądarki mogą odmówić połączenia")
    return out

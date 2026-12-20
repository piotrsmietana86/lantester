"""Rodzaj urządzenia z listy Sąsiedzi (prośba Piotra 2026-12-20): kamera, drukarka, komputer…

Bez roota i bez własnych pytań do sieci – składa to, co tester już wie: producenta karty (OUI), usługi ogłaszane przez mDNS,
typ z UPnP i WS-Discovery, protokoły producentów (Hikvision, Dahua…), model, nazwę, otwarte porty (A „Usługi”),
bramę i switch z LLDP. Pewność zależy od źródła: usługi i protokoły producentów są pewne, sam producent karty – zgadywanie.
"""
import re

# kolejność = kolejność w podsumowaniu
KINDS = ("router", "switch", "punkt dostępowy", "rejestrator", "kamera", "drukarka", "NAS", "komputer", "telefon lub komputer",
         "TV i multimedia", "automatyka", "sprzęt sieciowy", "inne")
PLURAL = {"router": "routery", "switch": "switche", "punkt dostępowy": "punkty dostępowe", "rejestrator": "rejestratory",
          "kamera": "kamery", "drukarka": "drukarki", "NAS": "NAS-y", "komputer": "komputery",
          "telefon lub komputer": "telefony/komputery", "TV i multimedia": "TV i multimedia", "automatyka": "automatyka",
          "sprzęt sieciowy": "sprzęt sieciowy", "inne": "nieznane"}

# usługi mDNS (avahi-browse -k) → rodzaj
MDNS = (("_ipp._tcp", "drukarka"), ("_ipps._tcp", "drukarka"), ("_printer._tcp", "drukarka"), ("_pdl-datastream._tcp", "drukarka"),
        ("_uscan._tcp", "drukarka"), ("_scanner._tcp", "drukarka"),
        ("_rtsp._tcp", "kamera"), ("_onvif", "kamera"),
        ("_googlecast._tcp", "TV i multimedia"), ("_airplay._tcp", "TV i multimedia"), ("_raop._tcp", "TV i multimedia"),
        ("_spotify-connect._tcp", "TV i multimedia"), ("_androidtvremote", "TV i multimedia"), ("_sonos._tcp", "TV i multimedia"),
        ("_hap._tcp", "automatyka"), ("_shelly._tcp", "automatyka"), ("_esphomelib._tcp", "automatyka"), ("_hue._tcp", "automatyka"),
        ("_home-assistant._tcp", "automatyka"), ("_matter", "automatyka"), ("_miio._udp", "automatyka"),
        ("_companion-link._tcp", "telefon lub komputer"), ("_apple-mobdev2._tcp", "telefon lub komputer"),
        ("_rdlink._tcp", "telefon lub komputer"),
        ("_adisk._tcp", "NAS"), ("_afpovertcp._tcp", "NAS"), ("_nut._tcp", "NAS"), ("_synology", "NAS"), ("_qdiscover", "NAS"),
        ("_smb._tcp", "komputer"), ("_device-info._tcp", "komputer"), ("_workstation._tcp", "komputer"), ("_ssh._tcp", "komputer"))

# typ z UPnP (deviceType) i WS-Discovery
UPNP = (("InternetGatewayDevice", "router"), ("WLANAccessPoint", "punkt dostępowy"), ("Printer", "drukarka"),
        ("MediaRenderer", "TV i multimedia"), ("MediaServer", "NAS"), ("DigitalSecurityCamera", "kamera"))
WSD = (("kamera ONVIF", "kamera"), ("rejestrator ONVIF", "rejestrator"), ("drukarka", "drukarka"), ("skaner", "drukarka"),
       ("komputer Windows", "komputer"))

# producent karty (OUI) → rodzaj; tylko producenci, którzy robią prawie wyłącznie jedną rzecz
VENDOR = ((r"hikvision|dahua|axis comm|hanwha|uniview|vivotek|mobotix|avigilon|provision-isr|reolink|ezviz|imou|foscam|"
           r"amcrest|milesight|tiandy|xiongmai", "kamera"),
          (r"brother|canon|epson|kyocera|lexmark|xerox|ricoh|konica|oki data|zebra tech|toshiba tec|pantum", "drukarka"),
          (r"synology|qnap|western digital|buffalo|asustor|terramaster|ugreen", "NAS"),
          (r"espressif|tuya|shelly|allterco|sonoff|itead|signify|philips lighting|xiaomi.*iot|lumi united|aqara|tp-link.*tapo|"
           r"siemens|schneider|wago|beckhoff|phoenix contact|honeywell|johnson controls|delta controls|distech|loxone|"
           r"saia|sauter|belimo|abb\b|crestron|knx|fibaro|ecobee", "automatyka"),
          (r"sonos|roku|lg electronics|hisense|tcl\b|vizio|denon|yamaha|bose\b", "TV i multimedia"),
          (r"intel|realtek|dell|lenovo|asustek|micro-star|giga-byte|gigabyte|hewlett packard enterprise|elitegroup|raspberry|"
           r"microsoft|liteon|azurewave|hon hai|wistron|quanta|compal|pegatron|framework", "komputer"),
          (r"apple|samsung|huawei|honor\b|oneplus|oppo\b|vivo\b|motorola|xiaomi|realme|fairphone|zte\b", "telefon lub komputer"),
          (r"ubiquiti|mikrotik|routerboard|cisco|aruba|juniper|netgear|zyxel|tp-link|d-link|edimax|ruckus|fortinet|"
           r"extreme|cambium|teltonika|draytek|juniper|meraki|linksys|tenda|mercusys|netis|grandstream", "sieć"))

PORTS = ((554, "kamera"), (37777, "rejestrator"), (9100, "drukarka"), (631, "drukarka"), (515, "drukarka"),
         (3389, "komputer"), (502, "automatyka"), (47808, "automatyka"), (102, "automatyka"))


def _by_text(t):
    """Model, nazwa, opis – słowa, które mówią same za siebie."""
    t = t.lower()
    for pat, k in ((r"\bnvr|\bdvr|\bxvr|unvr|ds-7\d|ds-9\d|ds-8\d|ivms|rejestrator|recorder", "rejestrator"),
                   (r"\bipc\b|ds-2c|ds-2d|\buvc|camera|kamera|\bcam\b|\bdome\b|bullet|turret|\bptz\b", "kamera"),
                   (r"printer|drukark|laserjet|officejet|deskjet|mfc-|dcp-|hl-l|ecotank|imagerunner|bizhub|ecosys", "drukarka"),
                   (r"\bnas\b|diskstation|ds\d{3,4}|ts-\d{3}|rackstation|my ?cloud", "NAS"),
                   (r"\buap\b|\bu6\b|\bu7\b|access point|\bap\b|\beap\d|\bwax\d|cap ac|\bwap\d", "punkt dostępowy"),
                   (r"\busw\b|switch|\bgs\d{3}|\bcss\d|\bcrs\d|sg\d{3}|catalyst|flex mini|\bswi?tch", "switch"),
                   (r"\besp[_-]|shelly|tasmota|sonoff|tuya|chime|esphome", "automatyka"),
                   (r"\budm\b|\budr\b|\bucg\b|\buxg\b|\busg\b|router|gateway|fritz|\brb\d|\bccr\d|dream machine|bramka", "router"),
                   (r"iphone|ipad|android|galaxy|pixel|redmi|telefon|phone", "telefon lub komputer"),
                   (r"macbook|imac|laptop|desktop|\bpc\b|-pc\b|windows|thinkpad|notebook", "komputer"),
                   (r"\btv\b|chromecast|bravia|webos|apple tv|shield|sonos|soundbar|roku|fire tv", "TV i multimedia")):
        if re.search(pat, t):
            return k
    return None


def classify(h, hints=(), gateway=None, switch=None, ports=(), proto=None):
    """Rodzaj jednego urządzenia. h: wiersz skanu ARP (ip, mac, vendor, name, model); hints: usługi mDNS, typ UPnP/WSD;
    switch: (MAC, adres) najbliższego switcha z LLDP; ports: otwarte porty z „Usług”; proto: protokół producenta."""
    v = (h.get("vendor") or "").lower()
    if "ten tester" in v:
        return None
    if gateway and h.get("ip") == gateway:
        return "router"
    if switch and (h.get("mac") in switch or h.get("ip") in switch):
        return "switch"
    text = " ".join(str(h.get(x) or "") for x in ("model", "name"))
    if proto in ("Hikvision SADP", "Dahua DHIP", "XMeye"):
        return _by_text(text) if _by_text(text) in ("rejestrator", "kamera") else "kamera"
    if proto == "Netgear NSDP":
        return "switch"
    low = [x.lower() for x in hints]
    for key, k in MDNS + UPNP + WSD:                 # mDNS / UPnP / WSD – urządzenie samo mówi, czym jest; ważniejsze pierwsze
        if any(key.lower() in x for x in low):
            return k
    k = _by_text(text)
    if k:
        return k
    for p, kk in PORTS:
        if p in ports:
            return kk
    for pat, kk in VENDOR:
        if re.search(r"\b(?:" + pat + ")", v):
            return "sprzęt sieciowy" if kk == "sieć" else kk
    mac = h.get("mac") or ""
    if len(mac) > 1 and int(mac[1], 16) & 2:        # losowy adres MAC (bit lokalny) – telefony i laptopy z ochroną prywatności
        return "telefon lub komputer"
    return "inne"


def summary(kinds, n=None):
    """„12 kamer, 3 drukarki…” – od najliczniejszych, pomijając nieznane na końcu."""
    cnt = {}
    for k in kinds:
        if k:
            cnt[k] = cnt.get(k, 0) + 1
    order = sorted((k for k in cnt if k != "inne"), key=lambda k: (-cnt[k], KINDS.index(k)))
    return [f"{PLURAL[k]} {cnt[k]}" for k in order[:n]] + ([f"nieznane {cnt['inne']}"] if cnt.get("inne") else [])

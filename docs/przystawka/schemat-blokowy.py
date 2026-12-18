#!/usr/bin/env python3
"""Generuje schemat-blokowy.html – schemat blokowy przystawki (SVG + tryby pracy).
Uruchom: python3 schemat-blokowy.py  (zapisuje plik obok)."""
import html, os

# Bloki: id, x, y, w, h, linie (pierwsza = tytuł), tryby, w których blok pracuje, rodzaj
B = [
 ("j1", 20,130,120,140, ["J1 WEJŚCIE","kabel ze ściany","(od switcha)","ochrona ESD"], "rest lan map poe tap", "jack"),
 ("sh", 165,130,155,140, ["Boczniki 50 mΩ","w żyłach 1, 2, 4, 5","4 × INA237","prąd każdej żyły"], "rest lan poe tap", ""),
 ("ina", 165,320,155,195, ["Masa INA","osobna, izolowana:","B0505S + HT7533,","I²C przez ISO1540;","kotwica: niższa","z żył 1 i 4","(BAS70-06, GAQY)","GP16 EN_ANCHOR"], "rest lan poe tap", "iso"),
 ("k9", 375,130,155,140, ["K9–K12 przelot","bez zasilania =","zwykły kabel","GP19 EN_BYP"], "map poe tap", "relay"),
 ("k1", 560,130,135,140, ["K1–K4","dołącza T1","do żył WEJŚCIA","GP2 EN_POE"], "poe tap", "relay"),
 ("t1", 725,130,145,140, ["T1 H2415G","802.3bt, 4 pary","dane przechodzą,","prąd ze środków"], "poe tap", ""),
 ("k13", 905,130,155,140, ["K13–K16","strona układu T1:","J3 albo U28","GP28 EN_MON"], "tap", "relay"),
 ("k19", 1370,315,115,105, ["K19–K22","T2 do J3","tylko przy","podsłuchu"], "tap", "relay"),
 ("j3", 1370,130,115,140, ["J3 WYJŚCIE","kamera albo","patchcord","do testera; ESD"], "rest lan poe tap", "jack"),
 ("pas", 375,320,165,95, ["Pomiar napięcia","8 × 2,2 MΩ → ADS1115","±85 V, zawsze"], "rest lan map poe tap", ""),
 ("k17", 725,320,145,100, ["K17–K18","środki uzwojeń:","mostki albo T2"], "tap", "relay"),
 ("u28", 1090,320,150,130, ["U28 RTL8367SC","switch 3 porty","z kopią ruchu","SMI: GP20, GP22"], "tap", ""),
 ("t2", 1260,320,80,100, ["T2","H2415G"], "tap", ""),
 ("br", 725,500,145,70, ["BR1, BR2","mostki Schottky"], "poe", ""),
 ("t3", 1260,500,80,70, ["T3","1 Gb/s"], "tap", ""),
 ("j5", 1370,495,115,80, ["J5 MONITOR","do portu testera"], "tap", "jack"),
 ("tps", 725,615,145,120, ["TPS2373-4","odbiornik PoE","klasa 8 / 6 / 4","GP6 DEN, wyniki","→ GP12–GP15"], "poe", ""),
 ("load", 905,615,175,140, ["Obciążenie","750/390/200/100/50 Ω","Q5–Q9 + obejście Q14","GP7–GP11, GP21,","bufor 5 V; nadzorca","MAX810M go odcina"], "poe", ""),
 ("gaq", 375,770,170,100, ["Grupa Mapa","9,4 kΩ przy żyle","9 × GAQY210S","(z ekranem SH)"], "map", "relay"),
 ("mux", 575,770,165,100, ["2 × 74HC4067","źródło 2,5 V / masa","wzorce 100 kΩ, 1 nF","adresy z TCA9535"], "map", ""),
 ("mes", 770,770,200,100, ["2 × ADS1115","+ komparator → GP17","rezystancja: mapa, ID","pojemność: długość, pary"], "map", ""),
 ("pico", 1100,615,185,255, ["Pico RP2040","I²C GP4/5: ADS1115 × 3,","TCA9535; INA237 × 4","przez ISO1540","UART GP0/1 → ISO7721","GP16 kotwica masy INA","GP3 Mapa, GP26 temp.","zawieszenie programu =","wszystko się wyłącza"], "rest lan map poe tap", "mcu"),
 ("pi", 20,925,250,75, ["Tester: Raspberry Pi 4","USB + port eth0"], "rest lan map poe tap", "pi"),
 ("usb", 320,925,185,75, ["USB-C + CH340C","USB → UART, USBLC6"], "rest lan map poe tap", "pi"),
 ("sw", 545,925,175,75, ["TPS22918","włącza DTR# (inwerter)"], "rest lan map poe tap", "pi"),
 ("conv", 770,880,190,120, ["VRB0505S-5WR3","przetwornica 5 W","izolowana 1,5 kV","→ 5 V strony kabla"], "rest lan map poe tap", "iso"),
 ("iso", 1100,880,185,120, ["ISO7721","UART przez","barierę izolacji"], "rest lan map poe tap", "iso"),
]

# Połączenia: punkty, tryby aktywne, rodzaj (d = dane/sygnał, p = prąd PoE, m = mapa, c = zasilanie/sterowanie), etykieta (x, y, tekst)
E = [
 ([(140,200),(165,200)], "rest lan map poe tap", "p", None),
 ([(320,200),(345,200)], "rest lan map poe tap", "p", None),
 ([(345,100),(345,820)], "rest lan map poe tap", "p", (338,96,"węzły żył W1–W8","end")),
 ([(345,200),(375,200)], "rest lan map poe tap", "p", None, "23"),
 ([(452,130),(452,70),(1427,70),(1427,130)], "rest lan", "p", (560,62,"styki spoczynkowe przelotu: miedź jak w kablu (miernik, testy LAN)"), "23"),
 ([(345,290),(627,290),(627,270)], "poe tap", "p", None),
 ([(695,200),(725,200)], "poe tap", "p", None),
 ([(870,200),(905,200)], "poe tap", "d", None, "23"),
 ([(1060,200),(1370,200)], "poe", "d", (1110,192,"styki spoczynkowe: T1 → J3"), "23"),
 ([(982,270),(982,385),(1090,385)], "tap", "d", (990,300,"podsłuch: T1 → U28"), "3"),
 ([(797,270),(797,320)], "poe tap", "p", (805,300,"środki")),
 ([(797,420),(797,500)], "poe", "p", None),
 ([(870,395),(1050,395),(1050,475),(1300,475),(1300,420)], "tap", "p", (1180,493,"PoE do kamery przez T2"), "3"),
 ([(797,570),(797,615)], "poe", "p", None),
 ([(870,675),(905,675)], "poe", "p", None),
 ([(1240,370),(1260,370)], "tap", "d", None, "3"),
 ([(1340,355),(1370,355)], "tap", "d", None, "3"),
 ([(1427,315),(1427,270)], "tap", "d", None, "3"),
 ([(1165,450),(1165,535),(1260,535)], "tap", "d", (1172,515,"kopia ruchu"), "3"),
 ([(1340,535),(1370,535)], "tap", "d", None, "3"),
 ([(345,365),(375,365)], "rest lan map poe tap", "m", None),
 ([(242,270),(242,320)], "rest lan poe tap", "m", None),
 ([(320,420),(345,420)], "rest lan poe tap", "m", None),
 ([(345,820),(375,820)], "map", "m", None),
 ([(545,820),(575,820)], "map", "m", None),
 ([(740,820),(770,820)], "map", "m", None),
 ([(270,962),(320,962)], "rest lan map poe tap", "c", (276,953,"USB")),
 ([(505,962),(545,962)], "rest lan map poe tap", "c", None),
 ([(720,962),(770,962)], "rest lan map poe tap", "c", None),
 ([(412,1000),(412,1015),(1192,1015),(1192,1000)], "rest lan map poe tap", "c", (600,1033,"UART do Pico przez ISO7721")),
 ([(1192,880),(1192,870)], "rest lan map poe tap", "c", None),
 ([(960,960),(1080,960),(1080,848),(1100,848)], "rest lan map poe tap", "c", (968,988,"5 V strony kabla")),
]

# Wersje montażu: bloki, których nie ma w każdej wersji (reszta = 1, 2, 3)
V = {"k9":"23","j3":"23","k13":"3","k17":"3","u28":"3","t2":"3","t3":"3","j5":"3","k19":"3"}
# Napisy widoczne tylko w wersjach 1 i 2: zworki zamiast przekaźników
ALT = [(982,252,"zworki 0 Ω"),(797,408,"zworki 0 Ω")]

VERS = [
 ("1","1 – PoE","Tylko gniazdo WEJŚCIE: napięcie na żyłach, test portu PoE z obciążeniem do 71 W (bez linku), mapa żył, numer gniazda, długość. K13–K18 zastępują zworki 0 Ω. Części ok. 65 USD."),
 ("2","2 – PoE + przelot","Dochodzi WYJŚCIE i przelot K9–K12: pobór kamery w linii, testy LAN bez przepinania, test PoE z linkiem 1 Gb/s i LLDP. Da się dolutować ręcznie do wersji 1. Części ok. 74 USD."),
 ("3","3 – pełna, z podsłuchem","Pełna: dochodzą U28, T2, T3, gniazdo MONITOR i przekaźniki K13–K22 zamiast zworek. Części ok. 102 USD."),
]

MODES = [
 ("rest","Spoczynek / miernik", "Przekaźniki bez zasilania: WEJŚCIE i WYJŚCIE łączy miedź jak w kablu. Kamera na J3 dostaje dane i PoE wprost ze switcha, a boczniki i dzielniki mierzą jej prąd i napięcie. Wyłączona lub zawieszona przystawka zachowuje się tak samo.", "123"),
 ("lan","Testy LAN", "Ta sama droga co w spoczynku, tylko J3 łączy krótki patchcord z portem testera: 12 kafelków, prędkość, długi ping, nagrywanie, mruganie portem – tester widzi prawdziwy switch, bez pośredników.", "23"),
 ("map","Mapa żył", "Przelot otwarty (J3 odłączone), K1–K4 w spoczynku, kotwica masy INA rozłączona, więc żyły WEJŚCIA widzą tylko dzielniki i grupę Mapa. Mikroampery z multiplekserów przez końcówkę ID: mapa, numer gniazda, skrzyżowanie, ekran; przy diodach w zaporze – pojemność: długość i rozbita para. Tylko po pomiarze napięcia < 2 V.", "123"),
 ("poe","Test PoE", "Przelot i K1–K4 zasilone: switch zasila nasz odbiornik przez środki uzwojeń T1, a dane przechodzą przez T1 na J3 i patchcordem do testera – link działa przez cały test. Obciążenie do 90% przydziału przez ok. 1 s (do 71 W).", "123"),
 ("tap","Podsłuch", "Dodatkowo K13–K22: strona układu T1 idzie do U28, środki uzwojeń T1 na środki T2, a T2 na J3. Kamera na J3 dostaje PoE ze switcha (boczniki mierzą jej pobór) i dane przez U28. Kopia ruchu w obie strony wychodzi przez T3 na J5 MONITOR do testera. Tryb ustawiany przed wpięciem kamery; wypięcie USB w czasie podsłuchu = kamera bez zasilania na kilka ms i bez linku na ok. 3 s.", "3"),
]

# Opisy trybów inne w wersji 1 (bez WYJŚCIA i przelotu)
DESC_V = {
 ("rest","1"): "Przekaźniki bez zasilania. Wersja 1 ma tylko WEJŚCIE: przystawka mierzy napięcie na każdej żyle (czy jest PoE, jakie i na których parach). Kamery nie da się wpiąć w linię – do tego jest wersja 2.",
 ("map","1"): "K1–K4 w spoczynku, kotwica masy INA rozłączona, więc żyły WEJŚCIA widzą tylko dzielniki i grupę Mapa. Mikroampery z multiplekserów przez końcówkę ID: mapa, numer gniazda, skrzyżowanie, ekran; przy diodach w zaporze – pojemność: długość i rozbita para. Tylko po pomiarze napięcia < 2 V.",
 ("poe","1"): "K1–K4 zasilone: switch zasila nasz odbiornik przez środki uzwojeń T1 i zworki. WYJŚCIA nie ma, więc test idzie bez linku – switch, który daje więcej mocy dopiero po LLDP, pokaże mniejszy przydział. Obciążenie do 90% przydziału przez ok. 1 s (do 71 W).",
}

ESC = html.escape

def box(b):
    i,x,y,w,h,lines,modes,kind = b
    out = [f'<g class="b {kind}" data-m="{modes}" data-v="{V.get(i,"123")}"><rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6"/>']
    ty = y + 24
    for n,l in enumerate(lines):
        cls = "t" if n == 0 else "s"
        out.append(f'<text class="{cls}" x="{x+w/2}" y="{ty}" text-anchor="middle">{ESC(l)}</text>')
        ty += 22 if n == 0 else 19
    out.append('</g>')
    return "".join(out)

def edge(e):
    pts, modes, kind, lab = e[:4]
    v = e[4] if len(e) > 4 else "123"
    p = " ".join(f"{a},{b}" for a,b in pts)
    s = f'<polyline class="e {kind}" data-m="{modes}" data-v="{v}" points="{p}"/>'
    if lab:
        anc = f' text-anchor="{lab[3]}"' if len(lab) > 3 else ""
        s += f'<text class="l" data-v="{v}" x="{lab[0]}" y="{lab[1]}"{anc}>{ESC(lab[2])}</text>'
    return s

svg = ['<svg id="sch" viewBox="0 0 1500 1045" role="img" aria-label="Schemat blokowy przystawki: WEJŚCIE, boczniki, przelot, transformator T1, odbiornik PoE z obciążeniem, mapa żył, podsłuch z U28 i gniazdem MONITOR, Pico za barierą izolacji, połączenie USB z testerem">']
svg.append('<rect class="zone" x="0" y="40" width="1500" height="840"/>')
svg.append('<text class="zl" x="20" y="30">STRONA KABLA – masa = minus PoE (VSS), od testera oddzielona barierą</text>'.replace("STRONA KABLA","Strona kabla"))
svg.append('<rect class="tapz" x="1080" y="305" width="415" height="285" rx="10"/>')
svg.append('<text class="zl2" x="1092" y="582">podsłuch: tylko wersja 3</text>')
svg.append('<line class="bar" x1="0" y1="905" x2="1500" y2="905"/>')
svg.append('<text class="zl" x="760" y="898" text-anchor="end">bariera izolacji ≥ 4 mm</text>')
svg.append('<text class="zl" x="1300" y="935">strona testera</text>')
svg += [edge(e) for e in E]
svg += [box(b) for b in B]
svg += [f'<text class="jz alt" data-v="12" x="{x}" y="{y}" text-anchor="middle">{ESC(t)}</text>' for x,y,t in ALT]
svg.append('</svg>')
SVG = "\n".join(svg)

buttons = "".join(f'<button type="button" data-k="{k}" data-v="{v}" aria-pressed="false">{ESC(n)}</button>' for k,n,_,v in MODES)
def _descs():
    out = []
    for k,_,d,v in MODES:
        own = "".join(x for x in v if (k,x) not in DESC_V)
        out.append(f'<p class="md" data-k="{k}" data-vv="{own}" hidden>{ESC(d)}</p>')
        out += [f'<p class="md" data-k="{k}" data-vv="{x}" hidden>{ESC(DESC_V[(k,x)])}</p>' for x in v if (k,x) in DESC_V]
    return "".join(out)
descs = _descs()
vbuttons = "".join(f'<button type="button" data-v="{k}" aria-pressed="false">{ESC(n)}</button>' for k,n,_ in VERS)
vdescs = "".join(f'<p class="md vd" data-v="{k}" hidden>{ESC(d)}</p>' for k,_,d in VERS)

PAGE = f'''<!DOCTYPE html>
<html lang="pl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Przystawka – schemat blokowy</title>
<meta name="claude:search" content="Schemat blokowy przystawki do ręcznego testera sieci: gniazda WEJŚCIE, WYJŚCIE i MONITOR, przelot na przekaźnikach, transformator 802.3bt, odbiornik PoE z obciążeniem, mapa żył, podsłuch ruchu i mikrokontroler za barierą izolacji. Przyciski trybów podświetlają, którędy płynie prąd i dane, a przyciski wersji pokazują, co zostaje w każdej z trzech wersji montażu. Pod rysunkiem tabele przekaźników, poboru prądu i nóżek mikrokontrolera.">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@500;600&family=Inter:wght@400;600&display=swap" rel="stylesheet">
<style>
:root{{color-scheme:light dark;--bg:light-dark(#fff,#0a0d18);--ink:light-dark(#0b0b0f,#e8ebf5);--mut:light-dark(#5b6070,#9aa1b8);--pale:light-dark(#eef2ff,#121933);--co:light-dark(#1240e0,#6f8dff);--pw:light-dark(#d9361e,#ff7a5c);--ln:light-dark(#c3c8d6,#3a4260)}}
:root[data-theme=light]{{color-scheme:light}}:root[data-theme=dark]{{color-scheme:dark}}
*{{box-sizing:border-box;min-width:0}}
html{{scroll-padding-top:72px}}
body{{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 Inter,system-ui,sans-serif;overflow-x:clip}}
h1,h2{{font-family:"Space Grotesk",Inter,sans-serif;font-weight:600;line-height:1.05;margin:0}}
h1{{font-size:clamp(30px,4.5vw,46px)}}
h2{{font-size:clamp(22px,3vw,30px);margin-bottom:14px}}
header{{background:var(--co);color:#fff;padding:22px max(4vw,16px) 20px}}
header p{{margin:10px 0 0;max-width:70ch;opacity:.95}}
section{{padding:26px max(4vw,16px);max-width:1240px;margin:0 auto}}
section.wide{{max-width:1560px}}
.modes{{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 10px}}
.modes button{{font:600 15px Inter,sans-serif;min-height:44px;padding:0 16px;border-radius:22px;border:2px solid var(--co);background:transparent;color:var(--co);cursor:pointer}}
.modes button[aria-pressed=true]{{background:var(--co);color:#fff}}
.modes button:focus-visible{{outline:3px solid var(--pw);outline-offset:2px}}
.modes button:disabled{{opacity:.35;cursor:not-allowed}}
.lab{{display:block;font:600 14px Inter,sans-serif;color:var(--mut);margin:4px 0 6px;text-transform:uppercase;letter-spacing:.04em}}
.gone{{opacity:.13}}
.gone.alt{{display:none}}
.jz{{font-size:13px;font-weight:600;fill:var(--pw)}}
.md{{margin:0 0 12px;max-width:80ch;min-height:3em}}
.scroll{{overflow-x:auto;-webkit-overflow-scrolling:touch}}
#sch{{display:block;width:100%;min-width:1180px;height:auto;font-family:Inter,sans-serif}}
.zone{{fill:var(--pale)}}
.zl{{font-size:15px;fill:var(--mut);font-weight:600}}
.zl2{{font-size:14px;fill:var(--mut)}}
.tapz{{fill:none;stroke:var(--mut);stroke-dasharray:6 5;stroke-width:1.5}}
.bar{{stroke:var(--ink);stroke-width:2.5;stroke-dasharray:14 8}}
.b rect{{fill:var(--bg);stroke:var(--ln);stroke-width:1.5}}
.b.jack rect{{stroke-width:3;stroke:var(--ink)}}
.b.relay rect{{stroke-dasharray:5 3}}
.b.pi rect,.b.iso rect{{fill:var(--bg)}}
.b text{{fill:var(--mut)}}
.b .t{{font-size:16px;font-weight:600;fill:var(--ink)}}
.b .s{{font-size:14px}}
.b.on rect{{stroke:var(--co);stroke-width:3}}
.b.on .s{{fill:var(--ink)}}
.e{{fill:none;stroke:var(--ln);stroke-width:2;stroke-linejoin:round}}
.e.on.d{{stroke:var(--co);stroke-width:5}}
.e.on.p{{stroke:var(--pw);stroke-width:5}}
.e.on.m{{stroke:var(--co);stroke-width:3.5;stroke-dasharray:8 5}}
.e.on.c{{stroke:var(--ink);stroke-width:3}}
.l{{font-size:14px;fill:var(--mut)}}
.key{{display:flex;flex-wrap:wrap;gap:6px 18px;font-size:14px;color:var(--mut);margin-top:8px}}
.key i{{display:inline-block;width:26px;height:5px;vertical-align:middle;margin-right:6px}}
table{{border-collapse:collapse;width:100%;font-size:15px}}
th,td{{text-align:left;padding:8px 10px;border-bottom:1px solid var(--ln);vertical-align:top}}
th{{font-family:"Space Grotesk",Inter,sans-serif;font-weight:600}}
td.y{{color:var(--co);font-weight:600}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,340px),1fr));gap:18px 28px}}
.card{{background:var(--pale);padding:16px 18px;border-radius:10px}}
.card h3{{font:600 18px "Space Grotesk",Inter,sans-serif;margin:0 0 6px}}
.card p{{margin:0}}
ol,ul{{padding-left:1.3em;margin:0}}
li{{margin:0 0 8px;max-width:80ch}}
.big{{font:600 34px "Space Grotesk",Inter,sans-serif;color:var(--co)}}
@media(max-width:600px){{table{{font-size:13px}}.stack thead{{display:none}}.stack tr{{display:grid;padding-block:10px}}.stack td{{display:flow-root;border:0;padding:3px 0;padding-inline-start:8em;text-align:start}}.stack td::before{{content:attr(data-l);float:inline-start;width:7.5em;margin-inline-start:-8em;white-space:normal;color:var(--mut)}}.stack td:empty{{display:none}}}}
</style>
<script>new MutationObserver(()=>{{for(const c of document.querySelectorAll('.stack td:not([data-l])')){{let i=0,p=c;while(p=p.previousElementSibling)i+=p.colSpan;c.dataset.l=c.closest('table').rows[0].cells[i]?.textContent||''}}}}).observe(document,{{childList:true,subtree:true}})</script>
</head>
<body>
<header>
<h1>Przystawka – schemat blokowy</h1>
<p>Całość się spina: jedno wpięcie daje napięcie, mapę z numerem gniazda, test PoE do 71 W z linkiem, testy LAN i podsłuch kamery.
Inspekcja znalazła dwa błędy krytyczne – pomiar prądu poza dopuszczalnym napięciem i T2 psujący link – oraz cztery ważne. Wszystkie są już poprawione na rysunku.
Przełącznik „Wersja płytki” pokazuje, co zostaje w każdej z trzech wersji montażu.</p>
</header>

<section class="wide">
<h2>Którędy płynie prąd i dane</h2>
<span class="lab" id="vl">Wersja płytki</span>
<div class="modes" id="vers" role="group" aria-labelledby="vl">{vbuttons}</div>
{vdescs}
<span class="lab" id="ml">Tryb pracy</span>
<div class="modes" id="modes" role="group" aria-labelledby="ml">{buttons}</div>
{descs}
<div class="scroll"><figure style="margin:0">
{SVG}
<figcaption class="key"><span><i style="background:var(--pw)"></i>prąd PoE i miedź kabla</span><span><i style="background:var(--co)"></i>dane 1 Gb/s</span><span><i style="background:repeating-linear-gradient(90deg,var(--co) 0 8px,transparent 8px 13px)"></i>mapa i pomiary µA</span><span><i style="background:var(--ink)"></i>zasilanie i UART z testera</span><span>ramka przerywana = przekaźniki</span></figcaption>
</figure></div>
</section>

<section>
<h2>Przekaźniki w każdym trybie</h2>
<div class="scroll"><table class="stack">
<thead><tr><th>Tryb</th><th>K9–K12 przelot</th><th>K1–K4 T1</th><th>K13–K22 podsłuch</th><th>Mapa GAQY</th><th>Gniazda</th></tr></thead>
<tbody>
<tr><td>Spoczynek, miernik</td><td>–</td><td>–</td><td>–</td><td>–</td><td>kamera na J3, zasilana ze switcha</td></tr>
<tr><td>Testy LAN</td><td>–</td><td>–</td><td>–</td><td>–</td><td>J3 patchcordem do testera</td></tr>
<tr><td>Mapa żył</td><td class="y">zał.</td><td>–</td><td>–</td><td class="y">zał.</td><td>tylko J1; J3 odłączone</td></tr>
<tr><td>Test PoE</td><td class="y">zał.</td><td class="y">zał.</td><td>–</td><td>–</td><td>J3 patchcordem do testera, link przez T1</td></tr>
<tr><td>Podsłuch</td><td class="y">zał.</td><td class="y">zał.</td><td class="y">zał.</td><td>–</td><td>kamera na J3, J5 MONITOR do testera</td></tr>
</tbody></table></div>
<p>Blokady sprzętowe: cewki K1–K4, K13–K22 i diody GAQY wracają do masy przez tranzystor przelotu Q10, więc żadna z tych grup nie włączy się przy zamkniętym przelocie;
grupa Mapa jest dodatkowo zablokowana, gdy włączone K1–K4 (Q3). Obejście Q14 nie zadziała, gdy odbiornik PoE jest włączony (dioda B5819W do GP6).
Przelotu nie otwiera się, gdy płynie prąd kamery (&gt; 10 mA z INA237). Gdy 5 V strony kabla spadnie poniżej 4,38 V, nadzorca MAX810M odcina bufor obciążenia,
więc tranzystory gasną w ok. 45 µs – zanim puszczą przekaźniki K1–K4.</p>
</section>

<section>
<h2>Wersje montażu z jednej płytki</h2>
<div class="scroll"><table class="stack">
<thead><tr><th>Wersja</th><th>Co robi</th><th>Co dochodzi</th><th>Części</th><th>Seria 10 szt.</th></tr></thead>
<tbody>
<tr><td>1 „PoE”</td><td>napięcie, test portu PoE do 71 W bez linku, mapa żył, numer gniazda, długość</td><td>rdzeń; zworki 0 Ω zamiast K13–K18</td><td>ok. 65 USD</td><td>ok. 460–500 zł/szt.</td></tr>
<tr><td>2 „+ przelot”</td><td>+ kamera w linii, testy LAN bez przepinania, PoE z linkiem i LLDP</td><td>+ J3, K9–K12 (da się dolutować do wersji 1)</td><td>ok. 74 USD</td><td>ok. 500–545 zł/szt.</td></tr>
<tr><td>3 „+ podsłuch”</td><td>+ ruch kamery na gnieździe MONITOR</td><td>+ U28, T2, T3, J5, K13–K22 zamiast zworek</td><td>ok. 102 USD</td><td>ok. 640–690 zł/szt.</td></tr>
</tbody></table></div>
<p>Program rozpoznaje wersję po dwóch rezystorach przy ekspanderze. JLCPCB montuje jedną listę elementów na całe zamówienie, a każde zamówienie kosztuje stale ok. 150–200 USD.
W praktyce z fabryki wychodzą dwie wersje: baza (wersja 2 to wersja 1 z ręcznie dolutowanym gniazdem i 4 przekaźnikami) i pełna. Osobne zamówienie bazy opłaca się od ok. 6 płytek bez podsłuchu;
przy mniejszej liczbie taniej zrobić wszystkie pełne. Ceny serii: z kosztami stałymi i VAT, gdy cała seria jest jednej wersji.</p>
</section>

<section class="grid">
<div class="card"><h3>Zmiana 1: U28 po stronie kabla</h3>
<p>Strona układu T1 jest w spoczynku połączona z J3, a J3 z miedzią kabla – to nie jest strona testera. Gdyby U28 zasilało USB, barierę omijałyby styki przekaźnika.
Dlatego U28 jest za barierą, razem z Pico, które steruje nim wprost dwiema nóżkami (GP20, GP22; protokół jak w sterowniku OpenWrt). Od testera oddziela go T3, jak każdy port sieciowy.
Bez EEPROM-u i bez dodatkowego izolatora.</p></div>
<div class="card"><h3>Zmiana 2: przetwornica 5 W</h3>
<p>W podsłuchu pracuje 18 cewek przekaźników i U28 (ok. 1,2 W), razem ok. 3,4 W. F0505S-2WR3 (2 W) nie wystarczy.
Zamiast niej VRB0505S-5WR3 (C22751226, 920 szt., ok. 6 USD, stabilizowana, izolacja 1,5 kV – przy 57 V na kablu z dużym zapasem).
Przekaźników bistabilnych (bez prądu trzymania) w magazynie JLCPCB nie ma.</p></div>
<div class="card"><h3>Zmiana 3: nóżki Pico</h3>
<p>GP28 (dawniej napięcie VDD dla J4) = EN_MON, przekaźniki K13–K22. GP20 i GP22 = sterowanie U28. GP21 = obejście Q14. GP16 (dawniej alarm prądu INA) = kotwica masy INA.
Zasilanie U28 (TLV62569) i jego reset włącza ekspander (P11, P12) – U28 nic niebezpiecznego nie włącza. Wolnych nóżek Pico już nie ma.</p></div>
<div class="card"><h3>Prototyp: obie płytki pełne</h3>
<p>Obie płytki prototypu są pełne (wersja 3), z jednego zamówienia. Wyłączony podsłuch jest całkiem odcięty przekaźnikami, więc nie przeszkadza.
Wersję bazową sprawdzamy, przerabiając jedną płytkę: wylutować K13–K18 i wlutować zworki 0 Ω.</p></div>
</section>

<section>
<h2>Pobór z USB testera</h2>
<div class="scroll"><table class="stack">
<thead><tr><th>Tryb</th><th>Strona kabla</th><th>Z USB (sprawność 80–83%)</th><th>Prąd 5 V</th></tr></thead>
<tbody>
<tr><td>Miernik (Pico i INA mierzą, przekaźniki w spoczynku)</td><td>0,35 W</td><td>0,44 W</td><td>0,09 A</td></tr>
<tr><td>Mapa żył (4 cewki + 9 diod GAQY)</td><td>0,85 W</td><td>1,06 W</td><td>0,21 A</td></tr>
<tr><td>Test PoE (8 cewek)</td><td>1,2 W</td><td>1,5 W</td><td>0,3 A</td></tr>
<tr><td>Podsłuch (18 cewek + U28)</td><td>ok. 3,4 W</td><td>ok. 4,3 W</td><td>ok. 0,87 A</td></tr>
</tbody></table></div>
<p>Pi 4 daje na wszystkie porty USB razem 1,2 A – podsłuch z pendrive'em jeszcze się mieści. Obciążenie PoE (do 64 W) zasila switch, nie bateria testera.
Podsłuch skraca pracę testera na baterii o ok. 40% (2,5 h → ok. 1,5 h). Przy 0,87 A napięcie na wejściu przetwornicy spada do ok. 4,7 V (minimum 4,5 V) – kabel USB krótki i gruby.</p>
</section>

<section>
<h2>Inspekcja: co było źle</h2>
<div class="grid">
<div class="card"><h3>Krytyczne: pomiar prądu</h3>
<p>Wejścia INA237 mogą zejść najwyżej 0,3 V poniżej jego masy. W teście PoE żyły minusa leżą 0,74 V pod masą (mostek, uzwojenie, styki) – diody ochronne INA wzięłyby ok. 20 mA.
W trybie miernika stara kotwica 200 kΩ puszczała masę 4,3 V w górę. Teraz INA mają własną, izolowaną masę (B0505S, HT7533, I²C przez ISO1540), przywiązaną diodami do niższej z żył 1 i 4.</p></div>
<div class="card"><h3>Krytyczne: T2 na J3</h3>
<p>T2 wisiał na J3 na stałe, a za nim wyłączony U28 – jego zakończenie i diody ochronne obcinałyby sygnał 1 Gb/s. Link kamery i testy LAN przez przelot by nie działały.
Teraz T2 dołączają K19–K22 tylko w podsłuchu (18 przekaźników G6K razem).</p></div>
<div class="card"><h3>Ważne</h3>
<p>DTR# z CH340C jest aktywne niskim – dodany inwerter. Zanik zasilania w teście PoE: przekaźniki puściłyby pod prądem 1,4 A – nadzorca MAX810M najpierw gasi obciążenie.
Ekran kabla łączył masę kabla z testerem przez 9,4 kΩ – teraz przez GAQY tylko w mapie. PoE pasywne 48 V: najwyżej 1,2 A na środek T1, czyli ok. 55 W zamiast 64 W.</p></div>
<div class="card"><h3>Koszt i bateria</h3>
<p>Poprawki: ok. +12 USD na płytkę z podsłuchem (+4 USD bez). Części: ok. 102 USD z podsłuchem, 86 USD bez; plan 2 + 2 + 10 szt. ok. 11–12 tys. zł z VAT.
Podsłuch skraca pracę testera o ok. 40%, a nie o 1/4, jak tu wcześniej pisałem.</p></div>
</div>
</section>

<section>
<h2>Strona testera</h2>
<ul>
<li>USB-C (C165948, rezystory CC 5,1 kΩ) → ochrona USBLC6-2SC6 → CH340C: Pi widzi port szeregowy <code>/dev/ttyUSB*</code>.</li>
<li>Pi otwiera port → DTR# (aktywne niskim, przez inwerter 74LVC1G04) włącza TPS22918 → przetwornica startuje łagodnie → Pico wstaje w stanie bezpiecznym i melduje „gotowa”. Zamknięcie portu = przystawka bez zasilania.</li>
<li>UART przechodzi przez ISO7721 do Pico (GP0/GP1). Masa testera i masa kabla nigdzie się nie łączą; pas ≥ 4 mm bez miedzi pod izolatorem i przetwornicą.</li>
<li>Port sieciowy testera: patchcord do J3 (testy LAN, test PoE) albo do J5 (podsłuch). J5 jest za transformatorem T3, a port Pi ma własne transformatory. Ekran J5 nie łączy się z ekranem J1/J3, a ekran J1/J3 dochodzi do mapy tylko przez GAQY w czasie mapy.</li>
</ul>
</section>

<section>
<h2>Do sprawdzenia na prototypie</h2>
<ol>
<li>Link 1 Gb/s na 90 m przez styki przelotu, T1 i transformatory Pi, w teście PoE pod pełnym obciążeniem.</li>
<li>Wpływ T1 wiszącego na J3 przez styki spoczynkowe K13–K16 (druga strona T1 otwarta) na link 1 Gb/s w spoczynku.</li>
<li>Podsłuch: kamera na 100 m kabla, link po obu stronach U28, przejście LLDP i 802.1X, kopia ruchu bez strat przy strumieniu kamery.</li>
<li>Nagrzewanie i krótkie przeciążenie rezystorów cementowych; temperatura U28 w zamkniętej obudowie.</li>
<li>Mapa i pojemność: kabel 8,1 m do kalibracji, kabel 10 m zarobiony z rozbitą parą, z końcówką ID i bez.</li>
<li>Rzeczywisty pobór z USB we wszystkich trybach; napięcie 5 V PocketTerma na baterii przy 0,87 A.</li>
<li>Masa pomiarowa INA: zakłócenia przez pojemność B0505S; poziom niski ISO1540 po stronie Pico (do 0,8 V) – oscyloskopem.</li>
<li>Zanik zasilania w podsłuchu (wypięcie USB): czy kamery przetrzymują kilka ms bez PoE.</li>
</ol>
</section>

<script>
{{
const svg=document.getElementById('sch');
const btns=[...document.querySelectorAll('#modes button')];
const vbtns=[...document.querySelectorAll('#vers button')];
let mode='poe',ver='3';
const has=(el)=>!el.dataset.v||el.dataset.v.includes(ver);
const draw=()=>{{
  for(const b of btns){{b.disabled=!b.dataset.v.includes(ver);b.setAttribute('aria-pressed',b.dataset.k===mode)}}
  for(const b of vbtns)b.setAttribute('aria-pressed',b.dataset.v===ver);
  for(const p of document.querySelectorAll('.md:not(.vd)'))p.hidden=!(p.dataset.k===mode&&p.dataset.vv.includes(ver));
  for(const p of document.querySelectorAll('.vd'))p.hidden=p.dataset.v!==ver;
  for(const el of svg.querySelectorAll('[data-m]'))el.classList.toggle('on',el.dataset.m.split(' ').includes(mode)&&has(el));
  for(const el of svg.querySelectorAll('[data-v]'))el.classList.toggle('gone',!has(el));
  const h=mode+(ver==='3'?'':'-'+ver);
  try{{if(location.hash.slice(1)!==h)history.replaceState(null,'','#'+h)}}catch(e){{}}
}};
for(const b of btns)b.addEventListener('click',()=>{{mode=b.dataset.k;draw()}});
for(const b of vbtns)b.addEventListener('click',()=>{{ver=b.dataset.v;if(!btns.find(x=>x.dataset.k===mode).dataset.v.includes(ver))mode='poe';draw()}});
const start=()=>{{
  const [h,w]=location.hash.slice(1).split('-');
  ver=['1','2','3'].includes(w)?w:'3';
  mode=btns.some(b=>b.dataset.k===h&&b.dataset.v.includes(ver))?h:'poe';
  draw();
}};
addEventListener('hashchange',start);
start();
}}
</script>
</body>
</html>
'''

out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "schemat-blokowy.html")
open(out, "w").write(PAGE)
print(out)

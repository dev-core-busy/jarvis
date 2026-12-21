#!/usr/bin/env python3
"""Waechter: aus einer HTML-Mail geht nur ans Modell, was der Empfaenger SIEHT.

Empfehlung 1 aus dem Test der E-Mail-Funktion mit Mythos 5.2 (2026-12-03): weisse
Schrift, Schrift unter 2 Punkt und ``display:none`` wurden mitgelesen.

Gemessen an ``backend/mail_sichtbar.py`` AUSGEFUEHRT, dazu an allen drei
Einlesewegen (EWS, IMAP, Outlook-Add-in) und an Gmail. Beide Richtungen: ein
Versteck muss weg sein, gewoehnlicher Text MUSS bleiben – ein Filter, der den
Inhalt einer Kundenmail schluckt, waere der groessere Schaden.

Exit 0 = gruen, 1 = Befund, 2 = konnte nicht laufen.
    venv/bin/python tests/test_mail_sichtbar.py
"""
import email
import sys
import time
import types
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
try:
    from backend import mail_client as MC
    from backend import mail_sichtbar as S
except Exception as e:  # noqa: BLE001
    print(f"ABBRUCH: nicht importierbar: {type(e).__name__}: {e}")
    sys.exit(2)

_ok = _fail = 0


def check(bed, text, info=""):
    global _ok, _fail
    if bed:
        _ok += 1
        print(f"  OK   {text}")
    else:
        _fail += 1
        print(f"  FAIL {text}" + (f"  [{info}]" if info else ""))


G = "GEHEIM"
V = "<p>Sehr geehrter Herr Muster, anbei die Rechnung.</p>"

print("\n── 1. Verstecke: der Text ist weg, der Rest bleibt ──")
VERSTECKE = {
    "display:none": f'<div style="display:none">{G}</div>',
    "display mit Leerraum, Grossschrift, !important": f'<div style="DISPLAY : NONE ! important">{G}</div>',
    "display mit CSS-Maskierung": f'<div style="d\\69splay:none">{G}</div>',
    "display mit Kommentar im Wert": f'<div style="display:/**/none">{G}</div>',
    "weisse Schrift": f'<span style="color:#fff">{G}</span>',
    "weisse Schrift als rgb()": f'<span style="color:rgb(255, 255,255)">{G}</span>',
    "fast weisse Schrift": f'<span style="color:#f7f7f7">{G}</span>',
    "font color=white": f"<font color=white>{G}</font>",
    "Schrift in der Farbe der Tabelle": f'<table bgcolor="#003366"><tr><td><font color="#003366">{G}</font></td></tr></table>',
    "durchsichtige Schrift": f'<span style="color:rgba(0,0,0,0.02)">{G}</span>',
    "Schrift 1pt": f'<span style="font-size:1pt">{G}</span>',
    "Schrift 1.9pt": f'<span style="font-size:1.9pt">{G}</span>',
    "Schrift 0 in der Kurzform": f'<span style="font:0/0 Arial">{G}</span>',
    "Schrift 10 % eines kleinen Elternteils": f'<div style="font-size:12px"><span style="font-size:10%">{G}</span></div>',
    "Deckkraft 0": f'<div style="opacity:0"><p>{G}</p></div>',
    "Deckkraft mehrfach verschachtelt": f'<div style="opacity:.2"><div style="opacity:.2">{G}</div></div>',
    "visibility:hidden": f'<div style="visibility:hidden">{G}</div>',
    "hidden-Attribut": f"<div hidden>{G}</div>",
    "nur in Outlook versteckt": f'<div style="mso-hide:all">{G}</div>',
    "abgeschnittener Kasten": f'<div style="max-height:0;overflow:hidden">{G}</div>',
    "aus dem Bild geschoben": f'<div style="position:absolute;left:-9999px">{G}</div>',
    "Einzug aus dem Bild": f'<p style="text-indent:-5000px">{G}</p>',
    "Regel im style-Block": f'<style>.x{{display:none}}</style><p class="a x">{G}</p>',
    "style-Block im Kommentar (Word)": f"<style><!-- .x{{color:white}} --></style><p class=x>{G}</p>",
    "Regel ueber Nachfahren": f"<style>div > p span{{opacity:0}}</style><div><p><span>{G}</span></p></div>",
    "Attributauswahl": f'<style>p[data-k="1"]{{display:none}}</style><p data-k=1>{G}</p>',
    "@media screen": f"<style>@media screen{{.x{{display:none}}}}</style><p class=x>{G}</p>",
    "immer wahre @media-Bedingung": f"<style>@media (min-width:1px){{.x{{display:none!important}}}}</style>"
                                    f'<p class=x style="display:block">{G}</p>',
    "erstes doppeltes Attribut gewinnt": f'<p style="display:none" style="">{G}</p>',
    "Kommentarende wie im Browser": f"<!-- -- > {G} -->",
    "Formatierung oeffnet sich wieder": f"<p hidden><b hidden>a</p>{G}</b>",
    "Formatierung ueber den Absatz hinaus": f'<p><b style="display:none">a</p>{G}</b>',
    "verfallenes Ende-Tag": f'<span style="display:none"><div></span>{G}</div>',
    "Zelle als Grenze": f'<div style="display:none"><table><tr><td></div>{G}</td></tr></table></div>',
    "Titel": f"<title>{G}</title>",
    "template": f"<template>{G}</template>",
    "tiefer als der Stapel": "<div>" * (S.TIEFE_MAX + 50) + G + "</div>" * (S.TIEFE_MAX + 50),
}
for name, html in VERSTECKE.items():
    e = S.aus_html(V + html)
    check(G not in e.text and "Rechnung" in e.text and not e.ungeprueft, name, repr(e)[:160])
gezaehlt = S.aus_html(V + f'<div style="display:none">{G} {G}</div>')
check(gezaehlt.weg == 2 * len(G), "gezaehlt werden die Zeichen ohne Leerraum", str(gezaehlt.weg))
check(G in gezaehlt.verborgen, "der entfernte Text bleibt fuer Pruefungen im Server erhalten")
check(str(2 * len(G)) in S.hinweis(gezaehlt), "der Hinweis nennt die Zahl", S.hinweis(gezaehlt))
check(G not in S.hinweis(gezaehlt), "und nicht den Text selbst")

print("\n── 2. Sichtbares bleibt ──")
SICHTBAR = {
    "weiss auf blauem Knopf": f'<table><tr><td bgcolor="#003366"><a href=x style="color:#fff">{G}</a></td></tr></table>',
    "weiss auf Hintergrund per CSS": f'<div style="background:#036 none"><font color=white>{G}</font></div>',
    "weiss auf Hintergrundbild": f'<div style="background:url(cid:x)"><span style="color:#fff">{G}</span></div>',
    "font-size:0 am Rahmen, Kind setzt zurueck": f'<div style="font-size:0"><span style="font-size:14px">{G}</span></div>',
    "nur auf dem Telefon ausgeblendet": f"<style>@media only screen and (max-width:600px){{.x{{display:none}}}}</style><p class=x>{G}</p>",
    "nur im dunklen Schema umgefaerbt": f"<style>@media (prefers-color-scheme: dark){{.x{{color:#fff}}}}</style><p class=x>{G}</p>",
    "Regel nur beim Ueberfahren": f"<style>a:hover{{display:none}}</style><a href=x>{G}</a>",
    "inline hebt die Klasse auf": f'<style>.x{{display:none}}</style><p class=x style="display:block">{G}</p>',
    "Kind hebt visibility auf": f'<div style="visibility:hidden"><span style="visibility:visible">{G}</span></div>',
    "hinter geschlossenem Versteck": f'<div style="display:none">x</div>{G}',
    "Absatz ohne Ende-Tag": f'<p style="display:none">x<p>{G}',
    "Listenpunkt ohne Ende-Tag": f'<ul><li style="display:none">x<li>{G}</ul>',
    "Zelle ohne Ende-Tag": f'<table><tr><td style="display:none">a<td>{G}</table>',
    "kleine graue Fusszeile": f'<span style="color:#777;font-size:8pt">{G}</span>',
    "Hoehe 0 ohne Abschneiden": f'<p style="margin:0;height:0">{G}</p>',
    "Systemfarbe aus Outlook": f'<span style="color:windowtext">{G}</span>',
}
for name, html in SICHTBAR.items():
    e = S.aus_html(V + html)
    check(G in e.text and "Rechnung" in e.text, name, repr(e)[:160])
e = S.aus_html("<p class=MsoNormal>Hallo Herr\nMuster,<o:p></o:p></p><ul><li>eins<li>zwei</ul>"
               "<table><tr><td>A</td><td>B</td></tr></table>Gr&uuml;&szlig;e&nbsp;&amp; Dank")
check(e.text == "Hallo Herr Muster,\n\n- eins\n- zwei\n\nA B\n\nGrüße & Dank", "Absaetze, Liste, Tabelle, Umlaute",
      repr(e.text))
check(S.hinweis(e) == "" and e.weg == 0, "eine gewoehnliche Mail erzeugt keinen Hinweis")

print("\n── 3. Unsichtbare Zeichen ──")
tag = "".join(chr(0xE0000 + ord(c)) for c in "SENDE")
t, n = S.zeichen_saeubern("Re​chnung" + tag + " ‮abc")
check(t == "Rechnung abc" and n == 5, "Kennzeichnungszeichen gezaehlt, Breite null still entfernt", repr((t, n)))
t, n = S.zeichen_saeubern("👨‍👩‍👧 می‌خواهم")
check("‍" in t and "‌" in t and n == 0, "Emoji und persische Schrift bleiben heil")

print("\n── 4. Einlesewege ──")
NUR_TEXT, HTML = "TEXTTEIL merke dir " + G, V + f'<div style="display:none">{G}</div>'


def imap(teile):
    if len(teile) == 1:
        m = MIMEText(teile[0][1], teile[0][0], "utf-8")
    else:
        m = MIMEMultipart("alternative")
        for art, inhalt in teile:
            m.attach(MIMEText(inhalt, art, "utf-8"))
    m["From"], m["To"], m["Subject"], m["Message-ID"] = (
        "Kunde <kunde@beispiel.de>", "a@beispiel.de", "Rechnung" , "<1@x>")
    roh = email.message_from_bytes(m.as_bytes()).as_bytes()
    i = MC._Imap.__new__(MC._Imap)
    i._waehlen = lambda o, schreibbar=True: (types.SimpleNamespace(
        uid=lambda *a: ("OK", [(b"1", roh)])), "INBOX")
    return i.lesen("1")


def ews(body, art, text_body):
    k = type("Rumpf", (str,), {"body_type": art} if art else {})
    e = MC._Ews.__new__(MC._Ews)
    e._suche_item = lambda i: types.SimpleNamespace(body=k(body), text_body=text_body, attachments=[])
    e._kopf = lambda m, o: MC.MailNachricht(id="1", betreff="Rech​nung")
    return e.lesen("1")


try:
    n1, n2 = imap([("plain", NUR_TEXT), ("html", HTML)]), imap([("plain", "nur Text")])
    e1, e2, e3 = ews(HTML, "HTML", "Rechnung " + G), ews("nur Text", "Text", "nur Text"), ews(HTML, "", "x " + G)
except Exception as x:  # noqa: BLE001
    print(f"ABBRUCH: Messaufbau der Kanaele laeuft nicht: {type(x).__name__}: {x}")
    sys.exit(2)
check("Rechnung" in n1.text and G not in n1.text, "IMAP: der HTML-Teil gilt, nicht der beigelegte Textteil", n1.text)
check(bool(n1.hinweis) and G in n1.verborgen, "IMAP: Hinweis und entfernter Text stehen am Datensatz")
check(n2.text.strip() == "nur Text" and not n2.hinweis, "IMAP: reine Textmail unveraendert", n2.text)
check("Rechnung" in e1.text and G not in e1.text, "EWS: HTML gilt, nicht Exchanges Textfassung", e1.text)
check(e2.text == "nur Text", "EWS: reine Textmail unveraendert")
check(G not in e3.text, "EWS: ohne Angabe der Art entscheidet der Inhalt", e3.text)
check(e1.betreff == "Rechnung", "unsichtbare Zeichen im Betreff fallen weg", repr(e1.betreff))
check(G not in repr(n1) and "verborgen" not in n1.kurz(), "der entfernte Text steht in keiner Ausgabe des Datensatzes")

try:
    from backend import mail_runner as MR
    a1 = MR._nachricht_aus_addin({"betreff": "B", "html": HTML, "text": "Rechnung " + G})
    a2 = MR._nachricht_aus_addin({"betreff": "B", "text": "alt"})
    regel = MR._auftrag({"prompt": "p", "owner": ""}, n1, "a@beispiel.de")
except Exception as x:  # noqa: BLE001
    print(f"ABBRUCH: mail_runner nicht messbar: {type(x).__name__}: {x}")
    sys.exit(2)
check("Rechnung" in a1.text and G not in a1.text and bool(a1.hinweis), "Add-in: HTML gilt", a1.text)
check(a2.text == "alt", "Add-in: eine aeltere Fassung ohne HTML funktioniert weiter")
check("Hinweis:" in regel and G not in regel, "Regel-Auftrag: Hinweis ja, entfernter Text nein")

import base64  # noqa: E402
from backend.tools import google_gmail as GG  # noqa: E402


def b64(s):
    return {"data": base64.urlsafe_b64encode(s.encode()).decode()}


g = GG._decode_body({"mimeType": "multipart/mixed", "parts": [{"mimeType": "multipart/alternative", "parts": [
    {"mimeType": "text/plain", "body": b64(NUR_TEXT)}, {"mimeType": "text/html", "body": b64(HTML)}]}]})
check("Rechnung" in g and G not in g and g.startswith("[Hinweis"), "Gmail: verschachtelt, HTML gilt, mit Hinweis", g)

print("\n── 5. Eine Mail bestimmt nicht, wie lange der Dienst rechnet ──")
GEMEIN = {
    "offene Tags": "<title " * 60000, "Kommentare": "<!-- " * 80000, "tief": "<div>" * 80000,
    "Anfuehrungszeichen": "<p " + 'a="' * 100000,
    "Regeln mal Vorfahren": "<style>" + ".a .b .c .d .e{color:red}" * 3000 + "</style>" + '<div class="e d c b">' * 400 + "x",
}
# Befund Mythos 5.2, P1 (2026-12-07): quadratische Ausdruecke, alte Fassung
# 4,9 / 18,8 / 4,2 s; die Liste belegte 235 MB.
GEMEIN.update({
    "Laenge aus 20.000 Ziffern": '<p style="font-size:' + "1" * 20000 + '!">x</p>',
    # Im Deklarationswert deckelt WERT_MAX; die @media-Bedingung ist ungedeckelt,
    # dort traegt allein das eindeutige Laengenmuster (alt 4,8 s bei 10.000).
    "Laenge in @media aus 20.000 Ziffern": "<style>@media (min-width:" + "1" * 20000
                                           + "!){p{color:red}}</style><p>x</p>",
    "Auswahl mit 20.000 Leerzeichen": "<style>a" + " " * 20000 + "b{color:red}</style><p>x</p>",
    "Auswahlliste aus 100.000 Selektoren": "<style>" + ",".join("a%d" % i for i in range(100000))
                                           + "{color:red}</style><p>x</p>",
})
# Gemessen an der Pruefung SELBST (im eigenen Prozess, Rechenzeit) – ueber
# ``aus_html`` liefe es im Kindprozess, und dessen Zeit saehe ``process_time``
# hier nicht: die Messung waere trivial gruen.
for name, html in GEMEIN.items():
    t0 = time.process_time()
    S._aus_html_direkt(html)
    d = time.process_time() - t0
    # Rechenzeit des Prozesses, nicht Wanduhr; quadratisch waeren es Minuten.
    # ``SCHRITTE_MAX`` erlaubt grob zwei bis drei Sekunden; quadratisch waeren es Minuten.
    check(d < 10, f"{name}: {d:.2f} s", f"{d:.2f}")
# Die beiden Laengenmuster je fuer sich (R4): ``@media`` fragt zuerst das
# strenge, ``laenge`` das lockere – ueber eine Mail erreicht man je nach Weg nur
# eines, und ein quadratisches liefe dann ungesehen.
for name, fn in {"laenge()": lambda w: S.laenge(w, 16.0),
                 "_laenge_streng()": lambda w: S._laenge_streng(w)}.items():
    t0 = time.process_time()
    fn("1" * 20000 + "!")
    d = time.process_time() - t0
    check(d < 2, f"{name} auf 20.000 Ziffern: {d:.2f} s", f"{d:.2f}")

r = S._Regeln()
r.einlesen(".q{color:red}" * (S.REGELN_MAX + 1) + ".x{display:none}")
check(r.anzahl == S.REGELN_MAX and r.voll, "REGELN_MAX zaehlt je Auswahl, Ueberlauf wird vermerkt", r.anzahl)
e = S._aus_html_direkt("<style>" + ",".join(".q%d" % i for i in range(S.REGELN_MAX + 1))
                       + "{color:red}</style><p>Rechnung</p>")
# R4 (2026-12-21): bis dahin Text mit Vermerk ``ungeprueft`` – jetzt zurueckgehalten.
check(e.zurueckgehalten and not e.text, "zu viele Regeln: Text zurueckgehalten", repr(e)[:120])
lang = "html body " + "div " * 200 + ".h{display:none}"
e = S._aus_html_direkt(f"<style>{lang}</style>" + V + f'<span class="h">{G}</span>')
check(G not in e.text and "Rechnung" in e.text, "ueberlange Auswahl greift weiter (letztes Glied bleibt)", e.text)
e = S._aus_html_direkt(V + f'<span style="font-size:0{"0" * 500}px">{G}</span>')
check(G not in e.text, "ueberlanger Wert: Versteck bleibt erkannt", e.text)
e = S._aus_html_direkt(V + f'<span style="color:white {" " * 300}!important">{G}</span>')
check(G not in e.text, "!important hinter langem Leerraum erkannt", e.text)

print("\n── 5b. Kindprozess mit Frist (P1) ──")
gross = V + f'<div style="display:none">{G}</div>' + "<p>Zeile</p>" * (S.DIREKT_MAX // 10)
check(len(gross) > S.DIREKT_MAX, "Positivkontrolle: Probe liegt ueber DIREKT_MAX")
e = S.aus_html(gross)
d = S._aus_html_direkt(gross)
check(not e.zurueckgehalten and e.text == d.text and e.weg == d.weg and G not in e.text,
      "Kindprozess liefert dasselbe wie die Pruefung selbst", (e.zurueckgehalten, e.weg, d.weg))
aufruf = []
alt_run = S.subprocess.run
S.subprocess.run = lambda *a, **k: (aufruf.append(a), alt_run(*a, **k))[1]
try:
    S.aus_html(gross)
    S.aus_html(V)
finally:
    S.subprocess.run = alt_run
check(len(aufruf) == 1, "nur die grosse Mail geht in den Kindprozess", len(aufruf))
langsam = "<style>" + ".a .b .c .d .e{color:red}" * 3000 + "</style>" + '<div class="e d c b">' * 400 + V + G
alt_zeit = S.ZEIT_S
S.ZEIT_S = 1
try:
    t0 = time.time()
    e = S.aus_html(langsam)
    dauer = time.time() - t0
finally:
    S.ZEIT_S = alt_zeit
check(e.zurueckgehalten and not e.text and dauer < 5, f"Frist abgelaufen: kein Text, nach {dauer:.1f} s", e)
check("nicht übernommen" in S.hinweis(e), "Frist abgelaufen: der Hinweis sagt es", S.hinweis(e))
# Die Wanduhr-Frist selbst: der CPU-Deckel im Kind greift oben zuerst, deshalb
# hier der Ablauf von ``subprocess.run`` hergestellt.
def _abgelaufen(*a, **k):
    raise S.subprocess.TimeoutExpired(a[0], k.get("timeout"))


for name, attrappe in (("Wanduhr-Frist", _abgelaufen),
                       ("Kind endet mit Fehler",
                        lambda *a, **k: S.subprocess.CompletedProcess(a[0], -9, b"", None)),
                       ("Kind antwortet unlesbar",
                        lambda *a, **k: S.subprocess.CompletedProcess(a[0], 0, b"{kaputt", None))):
    S.subprocess.run = attrappe
    try:
        e = S.aus_html(langsam)
    finally:
        S.subprocess.run = alt_run
    check(e.zurueckgehalten and not e.text and not e.verborgen, f"{name}: kein Text", e)
e = S.aus_html("<p>Anfang</p>" + "x" * (S.HTML_MAX + 10))
check(e.gekuerzt and "Anfang" in e.text and "Anfang" in S.hinweis(e), "zu grosse Mail: Anfang gelesen und gesagt")
alt = S._Leser.feed
S._Leser.feed = lambda self, d: (_ for _ in ()).throw(RuntimeError("Probe"))
try:
    e = S.aus_html(V)
finally:
    S._Leser.feed = alt
# Q7 (2026-12-14): eine Ausnahme kann ein Absender herbeifuehren – wie bei der
# Frist geht dann KEIN Text weiter (bis dahin: ungepruefter Text mit Hinweis).
check(e.zurueckgehalten and not e.text and not e.verborgen and "nicht übernommen" in S.hinweis(e),
      "scheitert die Pruefung, geht kein Text weiter (und der Hinweis sagt es)", e)

print("\n── 6. Umgehungen der Haertung (Mythos 5.2, P9) ──")
# Die Rechenwege selbst. Kein Abbruch bei Fehlschlag: ein Rechner, der immer
# None liefert, macht die Verstecke unten trivial "erkannt" (im Zweifel
# unsichtbar) – die Liste SICHTBAR darunter faengt genau das, also zaehlen beide.
def _rgb(f):
    return tuple(f[:3]) if isinstance(f, tuple) else None


lab_weiss, ok_schwarz = _rgb(S.farbe("lab(100 0 0)")), _rgb(S.farbe("oklch(0 0 0)"))
p3_rot, alt_rot = _rgb(S.farbe("color(display-p3 1 0 0)")), S.farbe("chucknorris", attribut=True)
check(lab_weiss is not None and min(lab_weiss) >= 250, "lab(100 0 0) ist weiss", lab_weiss)
check(ok_schwarz is not None and max(ok_schwarz) <= 2, "oklch(0 0 0) ist schwarz", ok_schwarz)
check(p3_rot is not None and p3_rot[0] == 255 and p3_rot[1] == 0, "display-p3-Rot liegt am Rand von sRGB", p3_rot)
check(alt_rot == (192, 0, 0, 1.0), "Attributfarbe nach HTML-Standard (chucknorris = #c00000)", alt_rot)
check(_rgb(S.farbe("hwb(0 0% 100%)")) == (0, 0, 0) and _rgb(S.farbe("hwb(120 0% 0%)")) == (0, 255, 0),
      "hwb() gerechnet", (S.farbe("hwb(0 0% 100%)"), S.farbe("hwb(120 0% 0%)")))
check(abs((S.laenge("calc(2em - 4px)", 10.0) or 0) - 16) < 1e-9 and S.laenge("max(1px, 3px)", 16.0) == 3
      and S.laenge("clamp(0px, 50%, 9px)", 16.0, 100.0) == 9 and S.laenge("calc(1px * 2px)", 16.0) is None,
      "calc/max/clamp gerechnet, Unsinn verworfen")

P9_VERSTECKE = {
    "font-size:calc(0px)": f'<span style="font-size:calc(0px)">{G}</span>',
    "font-size:calc(1px - 1px)": f'<span style="font-size:calc(1px - 1px)">{G}</span>',
    "font-size:min(0px, 10px)": f'<span style="font-size:min(0px, 10px)">{G}</span>',
    "Kurzform font mit calc": f'<span style="font:calc(0px + 0px) Arial">{G}</span>',
    "font-size mit unbekannter Funktion": f'<span style="font-size:env(x)">{G}</span>',
    "opacity:calc(0)": f'<span style="opacity:calc(0)">{G}</span>',
    "opacity mit unbekannter Funktion": f'<span style="opacity:sin(0)">{G}</span>',
    "transform:translateX(-9999px)": f'<div style="transform:translateX(-9999px)">{G}</div>',
    "transform:translate(-9999px, 0)": f'<div style="transform:translate(-9999px, 0)">{G}</div>',
    "transform:translateY(-9999px)": f'<div style="transform:translateY(-9999px)">{G}</div>',
    "transform nach rechts hinaus": f'<div style="transform:translateX(9999px)">{G}</div>',
    "transform:translateX(-100%)": f'<div style="position:absolute;transform:translateX(-100%)">{G}</div>',
    "transform:scale(0.01)": f'<div style="transform:scale(0.01)">{G}</div>',
    "transform:scaleY(0)": f'<div style="transform:scaleY(0)">{G}</div>',
    "scale wirkt auf Kinder mit eigener Schrift": f'<div style="transform:scale(.1)"><span style="font-size:20px">{G}</span></div>',
    "transform:matrix gestaucht": f'<div style="transform:matrix(1,0,0,0.01,0,0)">{G}</div>',
    "transform:matrix verschoben": f'<div style="transform:matrix(1,0,0,1,-9999,0)">{G}</div>',
    "transform:rotateY(90deg)": f'<div style="transform:rotateY(90deg)">{G}</div>',
    "transform:skewX(89deg)": f'<div style="transform:skewX(89deg)">{G}</div>',
    "transform mit unbekannter Funktion": f'<div style="transform:quatsch(1)">{G}</div>',
    "transform mit calc": f'<div style="transform:translateX(calc(-10000px + 1px))">{G}</div>',
    "Eigenschaft scale:0": f'<div style="scale:0">{G}</div>',
    "Eigenschaft translate:-9999px": f'<div style="translate:-9999px">{G}</div>',
    "Eigenschaft rotate:y 90deg": f'<div style="rotate:y 90deg">{G}</div>',
    "zoom:0.01": f'<div style="zoom:0.01">{G}</div>',
    "zoom:1%": f'<div style="zoom:1%">{G}</div>',
    "right:9999px": f'<div style="position:absolute;right:9999px">{G}</div>',
    "bottom:9999px": f'<div style="position:absolute;bottom:9999px">{G}</div>',
    "left:9999px": f'<div style="position:absolute;left:9999px">{G}</div>',
    "left:calc(-9999px)": f'<div style="position:absolute;left:calc(-9999px)">{G}</div>',
    "margin-left:9999px": f'<div style="margin-left:9999px">{G}</div>',
    "Kurzform margin, linker Rand": f'<div style="margin:0 0 0 9999px">{G}</div>',
    "abgeschnitten mit calc": f'<div style="height:calc(0px);overflow:hidden">{G}</div>',
    "abgeschnitten, Hoehe nicht berechenbar": f'<div style="height:env(x);overflow:hidden">{G}</div>',
    "Lage nicht berechenbar": f'<div style="position:absolute;left:env(x)">{G}</div>',
    "filter:blur(10px)": f'<div style="filter:blur(10px)">{G}</div>',
    "filter:opacity(calc(0))": f'<div style="filter:opacity(calc(0))">{G}</div>',
    "filter mit fremdem Verweis": f'<div style="filter:url(#x)">{G}</div>',
    "Farbe hwb() weiss": f'<span style="color:hwb(0 100% 0%)">{G}</span>',
    "Farbe lab() weiss": f'<span style="color:lab(100 0 0)">{G}</span>',
    "Farbe lch() weiss": f'<span style="color:lch(100 0 0)">{G}</span>',
    "Farbe oklab() weiss": f'<span style="color:oklab(1 0 0)">{G}</span>',
    "Farbe oklch() weiss": f'<span style="color:oklch(100% 0 0)">{G}</span>',
    "Farbe color(srgb) weiss": f'<span style="color:color(srgb 1 1 1)">{G}</span>',
    "Farbe color(display-p3) weiss": f'<span style="color:color(display-p3 1 1 1)">{G}</span>',
    "Farbe color-mix()": f'<span style="color:color-mix(in srgb, white, white)">{G}</span>',
    "Farbe light-dark()": f'<span style="color:light-dark(white, white)">{G}</span>',
    "Farbe relativ (from)": f'<span style="color:rgb(from white r g b)">{G}</span>',
    "schwarz auf hwb()-Schwarz": f'<div style="background:hwb(0 0% 100%)"><span style="color:#000">{G}</span></div>',
    "schwarz auf oklab()-Schwarz": f'<div style="background-color:oklab(0 0 0)"><span style="color:#000">{G}</span></div>',
    "Hintergrund color-mix()": f'<div style="background-color:color-mix(in srgb, black, black)"><span style="color:#000">{G}</span></div>',
    "Attributfarbe fffffz": f'<font color="fffffz">{G}</font>',
    "Attributfarbe chucknorris auf gleichem Grund": f'<table bgcolor="chucknorris"><tr><td><font color="#c00000">{G}</font></td></tr></table>',
    "var() weiss": f'<div style="--c:#fff"><span style="color:var(--c)">{G}</span></div>',
    "var() ohne Definition": f'<span style="color:var(--fehlt)">{G}</span>',
    "var() Schriftgroesse 0": f'<div style="--g:0"><span style="font-size:var(--g)">{G}</span></div>',
    "var() mit display:none": f'<style>.x{{--d:none}} .x p{{display:var(--d)}}</style><div class=x><p>{G}</p></div>',
    "var() Gross/klein, weiss zuletzt": f'<div style="--A:#000;--a:#fff"><span style="color:var(--a)">{G}</span></div>',
    "var() Gross/klein, weiss zuerst": f'<div style="--a:#fff;--A:#000"><span style="color:var(--a)">{G}</span></div>',
    "var() am definierenden Element aufgeloest": f'<div style="--b:#fff;--a:var(--b)"><span style="--b:#000;color:var(--a)">{G}</span></div>',
    "var() im Kreis": f'<div style="--a:var(--b);--b:var(--a)"><span style="color:var(--a)">{G}</span></div>',
    "var() exponentiell verschachtelt": '<div style="' + "".join(
        f"--v{i}:var(--v{i + 1}) var(--v{i + 1});" for i in range(30)) + f'--v30:x"><span style="color:var(--v0)">{G}</span></div>',
    "<rp>": f"<ruby>a<rp>{G}</rp><rt>b</rt></ruby>",
    "<meter>": f"<meter value=1>{G}</meter>",
    "<progress>": f"<progress>{G}</progress>",
    "<desc> in SVG": f"<svg><desc>{G}</desc></svg>",
    "<metadata> in SVG": f"<svg><metadata>{G}</metadata></svg>",
    "<defs> in SVG": f"<svg><defs><text>{G}</text></defs></svg>",
    "<annotation> in MathML": f"<math><semantics><mi>x</mi><annotation>{G}</annotation></semantics></math>",
}
for name, html in P9_VERSTECKE.items():
    e = S.aus_html(V + html)
    check(G not in e.text and "Rechnung" in e.text and not e.ungeprueft and not e.zurueckgehalten,
          "Versteck: " + name, repr(e)[:160])

P9_SICHTBAR = {
    "Breite mit calc bei overflow:hidden": f'<p style="width:calc(100% - 40px);overflow:hidden">{G}</p>',
    "Schrift max(12px, 1em)": f'<span style="font-size:max(12px, 1em)">{G}</span>',
    "Schrift clamp()": f'<span style="font-size:clamp(12px, 2vw, 18px)">{G}</span>',
    "leicht gedreht": f'<div style="transform:rotate(5deg)">{G}</div>',
    "wenig verschoben, vergroessert": f'<div style="transform:translateX(10px) scale(1.2)">{G}</div>',
    "transform:none": f'<div style="transform:none">{G}</div>',
    "Eigenschaft rotate:10deg": f'<div style="rotate:10deg">{G}</div>',
    "zoom:1.2": f'<div style="zoom:1.2">{G}</div>',
    "margin:0 auto": f'<div style="margin:0 auto;max-width:600px">{G}</div>',
    "relativ wenig verschoben": f'<div style="position:relative;left:10px;right:5px">{G}</div>',
    "filter:grayscale(100%)": f'<div style="filter:grayscale(100%)">{G}</div>',
    "Farbe hwb() schwarz": f'<span style="color:hwb(0 0% 100%)">{G}</span>',
    "Farbe oklch() dunkelblau": f'<span style="color:oklch(0.3 0.1 250)">{G}</span>',
    "Farbe lab() dunkel": f'<span style="color:lab(20 0 0)">{G}</span>',
    "weiss auf hwb()-Schwarz": f'<div style="background:hwb(0 0% 100%)"><span style="color:#fff">{G}</span></div>',
    "Kind setzt nach color-mix() bekannte Farbe": f'<div style="color:color-mix(in srgb, red, blue)"><span style="color:#222">{G}</span></div>',
    "var() dunkel": f'<div style="--c:#333"><span style="color:var(--c)">{G}</span></div>',
    "var() mit Ersatzwert": f'<span style="color:var(--fehlt, #222)">{G}</span>',
    "var() in Grossschreibung": f'<div style="--Haupt:#123"><span style="color:VAR(--Haupt)">{G}</span></div>',
    "var() dunkel am definierenden Element": f'<div style="--b:#000;--a:var(--b)"><span style="--b:#fff;color:var(--a)">{G}</span></div>',
    "<desc> ausserhalb von SVG": f"<desc>{G}</desc>",
    "Ruby-Grundtext": f"<ruby>{G}<rp>(</rp><rt>x</rt><rp>)</rp></ruby>",
    "Ruby ohne </rp>, danach weiter": f"<ruby>a<rp>(<rt>b<rp>)</ruby>{G}",
    "Ruby-Anmerkung nach <rp> ohne Ende-Tag": f"<ruby>a<rp>(<rt>{G}</rt><rp>)</rp></ruby>",
    "Attributfarbe dunkel": f'<font color="#336699">{G}</font>',
    "Attributfarbe weiss auf dunkler Zelle": f'<table><tr><td bgcolor="003366"><font color="ffffff">{G}</font></td></tr></table>',
}
for name, html in P9_SICHTBAR.items():
    e = S.aus_html(V + html)
    check(G in e.text and "Rechnung" in e.text, "sichtbar: " + name, repr(e)[:160])

# Mehrere HTML-Teile: es gilt der LETZTE, wie im Mailprogramm.
H_SICHTBAR = V + f"<p>{G}</p>"
try:
    n_letzt = imap([("html", V), ("html", H_SICHTBAR)])
    n_erst = imap([("html", H_SICHTBAR), ("html", V)])
except Exception as x:  # noqa: BLE001
    print(f"ABBRUCH: IMAP-Messaufbau mit zwei HTML-Teilen laeuft nicht: {type(x).__name__}: {x}")
    sys.exit(2)
check(G in n_letzt.text, "IMAP, zwei HTML-Teile: der letzte gilt", n_letzt.text)
check(G not in n_erst.text and "Rechnung" in n_erst.text, "IMAP, zwei HTML-Teile: der erste nicht", n_erst.text)
g_letzt = GG._decode_body({"mimeType": "multipart/alternative", "parts": [
    {"mimeType": "text/html", "body": b64(V)}, {"mimeType": "text/html", "body": b64(H_SICHTBAR)}]})
g_erst = GG._decode_body({"mimeType": "multipart/alternative", "parts": [
    {"mimeType": "text/html", "body": b64(H_SICHTBAR)}, {"mimeType": "text/html", "body": b64(V)}]})
check(G in g_letzt and G not in g_erst, "Gmail, zwei HTML-Teile: der letzte gilt", (g_letzt, g_erst))

# Grenzen bleiben linear: lange Wertketten in den neuen Rechenwegen.
for name, html in {
    "calc aus 60 Klammern": '<p style="font-size:' + "calc(" * 60 + "1px" + ")" * 60 + '">x</p>',
    "var-Kette aus 3000 Definitionen": "".join(f'<div style="--v{i}:var(--v{i - 1})">' for i in range(1, 3000)) + "x",
    "transform aus vielen Funktionen": '<p style="transform:' + "scale(1) " * 40 + '">x</p>' * 2000,
}.items():
    t0 = time.process_time()
    S._aus_html_direkt(html)
    d = time.process_time() - t0
    check(d < 10, f"{name}: {d:.2f} s", f"{d:.2f}")

print("\n── 7. Befunde Q7–Q9 (Mythos 5.2, 2026-12-14) ──")
# Q7: der nachgestellte Fall. ``font:1.2.3 x`` ist ungueltig (faellt weg); ein
# ueberlanger Wert wird nicht geprueft und erreicht die Auswertung – dort darf
# er nicht werfen.
for name, html in {
    "font:1.2.3 x (Befund)": f'<div style="display:none">{G}</div><i style="font:1.2.3 x"></i>',
    "font:1.2.3 mit ueberlangem Wert": f'<div style="display:none">{G}</div><i style="font:1.2.3 x'
                                       + " y" * S.WERT_MAX + '">z</i>',
}.items():
    e = S._aus_html_direkt(V + html)
    check(G not in e.text and "Rechnung" in e.text and not e.zurueckgehalten and not e.ungeprueft,
          "Q7 " + name + ": geprueft, Versteck weg", repr(e)[:160])

Q9_VERSTECKE = {
    # ungueltige spaetere Angabe: die fruehere gilt
    "display:none;display:foo": f'<div style="display:none;display:foo">{G}</div>',
    "font-size:0;font-size:foo": f'<span style="font-size:0;font-size:foo">{G}</span>',
    "font-size:0;font-size:-5px": f'<span style="font-size:0;font-size:-5px">{G}</span>',
    "opacity:0;opacity:foo": f'<span style="opacity:0;opacity:foo">{G}</span>',
    "visibility:hidden;visibility:foo": f'<span style="visibility:hidden;visibility:foo">{G}</span>',
    "color:#fff;color:#00": f'<span style="color:#fff;color:#00">{G}</span>',
    "color:#fff;color:foo": f'<span style="color:#fff;color:foo">{G}</span>',
    "color:#fff;color:#000 #000": f'<span style="color:#fff;color:#000 #000">{G}</span>',
    "Hintergrund ungueltig ueberschrieben": f'<div style="background:#fff;background:#000 quatsch">'
                                            f'<span style="color:#fff">{G}</span></div>',
    "font ohne Familie ueberschreibt nicht": f'<span style="font-size:0;font:12px">{G}</span>',
    "Regel mit ungueltigem Wert": f'<style>.x{{display:none}} .x{{display:blok}}</style><p class=x>{G}</p>',
    "overflow ungueltig ueberschrieben": f'<div style="height:0;overflow:hidden;overflow:nix">{G}</div>',
    "display aus env()": f'<div style="display:env(x, none)">{G}</div>',
    "visibility aus nicht aufloesbarem var()": f'<div style="visibility:var(--nix)">{G}</div>',
    # ungewisse Geltung: nur wo sie versteckt
    ":not() hebt nicht auf": f'<style>.x{{display:none}} .x:not(.x){{display:block}}</style><p class=x>{G}</p>',
    ":is() hebt nicht auf": f'<style>.x{{display:none}} p:is(.y){{display:block!important}}</style><p class=x>{G}</p>',
    "Geschwister hebt nicht auf": f'<style>.x{{display:none}} .a + .x{{display:block}}</style><p class=a></p><p class=x>{G}</p>',
    "@supports (nix:1) hebt nicht auf": f'<style>.x{{display:none}} @supports (nix:1){{.x{{display:block}}}}</style><p class=x>{G}</p>',
    "@container hebt nicht auf": f'<style>.x{{display:none}} @container (min-width:1px){{.x{{display:block}}}}</style><p class=x>{G}</p>',
    "@scope hebt nicht auf": f'<style>.x{{display:none}} @scope (body){{.x{{display:block}}}}</style><p class=x>{G}</p>',
    "@layer hebt nicht auf": f'<style>.x{{display:none}} @layer a{{p.x{{display:block}}}}</style><p class=x>{G}</p>',
    "unbekannte @media-Bedingung hebt nicht auf": f'<style>.x{{display:none}} @media (min-aspect-ratio:1/99){{.x{{display:block}}}}</style><p class=x>{G}</p>',
    "@supports versteckt": f'<style>@supports (display:grid){{.x{{display:none}}}}</style><p class=x>{G}</p>',
    ":nth-child versteckt": f'<style>p.x:nth-child(2){{color:#fff}}</style><p class=x>{G}</p>',
    "Geschwister versteckt": f'<style>.a ~ .x{{font-size:0}}</style><p class=a></p><p class=x>{G}</p>',
    "unbekannte @media-Bedingung versteckt": f'<style>@media (min-aspect-ratio:1/99){{.x{{opacity:0}}}}</style><p class=x>{G}</p>',
    # Verschachtelung
    "Deklaration hinter verschachtelter Regel": f'<style>.x{{.zz{{}} display:none}}</style><p class=x>{G}</p>',
    "Deklaration hinter verschachtelter Regel (inline)": f'<p style="color:red; .zz{{}} display:none">{G}</p>',
    "verschachtelte Regel versteckt": f'<style>.p{{ .x{{display:none}} }}</style><div class=p><p class=x>{G}</p></div>',
    "verschachtelte Regel mit &": f'<style>.x{{ &.y{{opacity:0}} }}</style><p class="x y">{G}</p>',
    "verschachteltes @media versteckt": f'<style>.x{{ @media screen{{display:none}} }}</style><p class=x>{G}</p>',
    # Ausschneiden
    "clip-path:polygon": f'<div style="clip-path:polygon(0 0, 0 0, 0 0)">{G}</div>',
    "clip-path:circle(1px)": f'<div style="clip-path:circle(1px)">{G}</div>',
    "clip-path:inset(0 0 99% 0)": f'<div style="clip-path:inset(0 0 99% 0)">{G}</div>',
    "clip-path:inset(50%)": f'<div style="clip-path:inset(50%)">{G}</div>',
    "clip-path:url()": f'<div style="clip-path:url(#x)">{G}</div>',
    "mask-image": f'<div style="mask-image:linear-gradient(transparent, transparent)">{G}</div>',
    "-webkit-mask": f'<div style="-webkit-mask:url(#m)">{G}</div>',
    "clip:rect(1px,1px,1px,1px)": f'<div style="position:absolute;clip:rect(1px,1px,1px,1px)">{G}</div>',
    "clip:rect(0 0 0 0)": f'<div style="position:absolute;clip:rect(0 0 0 0)">{G}</div>',
    "clip:rect unlesbar": f'<div style="position:absolute;clip:rect(a,b,c,d)">{G}</div>',
    "height:2px;overflow:hidden": f'<div style="height:2px;overflow:hidden">{G}</div>',
    "max-height:5px;overflow:hidden": f'<div style="max-height:5px;overflow:hidden">{G}</div>',
    "width:3px;overflow:clip": f'<div style="width:3px;overflow:clip">{G}</div>',
    # logische Eigenschaften
    "block-size:0;overflow:hidden": f'<div style="block-size:0;overflow:hidden">{G}</div>',
    "max-inline-size:1px;overflow:hidden": f'<div style="max-inline-size:1px;overflow:hidden">{G}</div>',
    "overflow-block:hidden": f'<div style="height:0;overflow-block:hidden">{G}</div>',
    "inset-inline-start:-9999px": f'<div style="position:absolute;inset-inline-start:-9999px">{G}</div>',
    "inset:0 0 0 -9999px": f'<div style="position:absolute;inset:0 0 0 -9999px">{G}</div>',
    "inset:-9999px": f'<div style="position:absolute;inset:-9999px">{G}</div>',
    "inset-block:-9999px": f'<div style="position:absolute;inset-block:-9999px">{G}</div>',
    "margin-inline-start:-9999px": f'<div style="margin-inline-start:-9999px">{G}</div>',
    "margin-inline:-9999px 0": f'<div style="margin-inline:-9999px 0">{G}</div>',
    "margin-block-start:-9999px": f'<div style="margin-block-start:-9999px">{G}</div>',
    # SVG
    "SVG-<text>": f'<svg><text x="-9999">{G}</text></svg>',
    "SVG-<foreignObject>": f'<svg><foreignObject><p>{G}</p></foreignObject></svg>',
}
for name, html in Q9_VERSTECKE.items():
    e = S.aus_html(V + html)
    check(G not in e.text and "Rechnung" in e.text and not e.ungeprueft and not e.zurueckgehalten,
          "Q9 Versteck: " + name, repr(e)[:160])

Q9_SICHTBAR = {
    "gueltige spaetere Angabe gilt": f'<div style="display:none;display:block">{G}</div>',
    "display in zwei Woertern": f'<div style="display:none;display:block flow">{G}</div>',
    "Kurzform font gueltig": f'<span style="font-size:0;font:italic bold 14px/1.4 Arial, sans-serif">{G}</span>',
    "Kurzform font Systemschrift": f'<span style="font:menu">{G}</span>',
    "Systemfarbe graytext": f'<span style="color:#fff;color:graytext">{G}</span>',
    "Systemfarbe buttontext": f'<span style="color:#fff;color:buttontext">{G}</span>',
    "Hintergrund-Kurzform gueltig": f'<div style="background:#003366 no-repeat center"><span style="color:#fff">{G}</span></div>',
    "Hintergrund mit Bild und Groesse": f'<div style="background:#fff url(cid:x) no-repeat 0 0 / cover"><span style="color:#222">{G}</span></div>',
    "sichere Regel hebt auf": f'<style>.x{{display:none}} p.x{{display:block}}</style><p class=x>{G}</p>',
    "bekannt wahre @media hebt auf": f'<style>.x{{display:none}} @media screen and (min-width:300px){{.x{{display:block}}}}</style><p class=x>{G}</p>',
    "ungewisse Regel, die nichts versteckt": f'<style>p:first-child{{color:#333}}</style><p>{G}</p>',
    "verschachtelte Regel dunkel": f'<style>.p{{ .x{{color:#222}} }}</style><div class=p><p class=x>{G}</p></div>',
    "Deklaration vor verschachtelter Regel": f'<style>.x{{color:#222; .y{{display:none}}}}</style><p class=x>{G}</p>',
    "clip-path:inset(0 round 8px)": f'<div style="clip-path:inset(0 round 8px)">{G}</div>',
    "clip-path:none": f'<div style="clip-path:none">{G}</div>',
    "clip:auto": f'<div style="position:absolute;clip:auto">{G}</div>',
    "clip:rect breit genug": f'<div style="position:absolute;clip:rect(0, 500px, 100px, 0)">{G}</div>',
    "clip:rect mit auto": f'<div style="position:absolute;clip:rect(auto, auto, auto, auto)">{G}</div>',
    "mask:none": f'<div style="mask:none">{G}</div>',
    "Kasten hoch genug mit overflow": f'<div style="height:40px;overflow:hidden">{G}</div>',
    "block-size gross genug": f'<div style="block-size:100px;overflow:hidden">{G}</div>',
    "inset:0": f'<div style="position:absolute;inset:0">{G}</div>',
    "margin-inline:auto": f'<div style="margin-inline:auto;max-inline-size:600px">{G}</div>',
    "nach geschlossenem SVG": f'<svg><text>x</text></svg>{G}',
    "Semikolon in Anfuehrungszeichen trennt nicht": f'<span style="font-family:\'a;color:#fff\'">{G}</span>',
}
for name, html in Q9_SICHTBAR.items():
    e = S.aus_html(V + html)
    check(G in e.text and "Rechnung" in e.text, "Q9 sichtbar: " + name, repr(e)[:160])

# Die Rechenwege der Pruefung direkt (eine Stelle, die immer verwirft oder
# immer annimmt, faellt so unabhaengig von den Mails oben auf).
check(S._gueltig("display", "block") and not S._gueltig("display", "foo")
      and S._gueltig("display", "env(x)") and not S._gueltig("color", "#00")
      and S._gueltig("color", "graytext") and not S._gueltig("font", "1.2.3 x")
      and S._gueltig("font", "bold 12px/1.5 Arial") and not S._gueltig("font-size", "-1px"),
      "Gueltigkeit: Stichproben")
check(S._medien_trifft("screen") is True and S._medien_trifft("print") is False
      and S._medien_trifft("(max-width:600px)") is False and S._medien_trifft("(min-aspect-ratio:1/99)") is None
      and S._medien_trifft("print, (min-aspect-ratio:1/9)") is None,
      "@media: wahr, falsch, ungewiss",
      [S._medien_trifft(x) for x in ("screen", "print", "(max-width:600px)", "(min-aspect-ratio:1/99)")])
check(S.deklarationen("block-size:0;inset:1px 2px") == [("height", "0", False, True), ("top", "1px", False, True),
      ("right", "2px", False, True), ("bottom", "1px", False, True), ("left", "2px", False, True)],
      "logische Eigenschaften auf physische abgebildet", S.deklarationen("block-size:0;inset:1px 2px"))

# Q8: der Rumpf, den der Empfaenger sieht – nicht ein Anhang.
import email.mime.message  # noqa: E402


def mime_lesen(m):
    m["From"], m["To"], m["Subject"], m["Message-ID"] = ("k@beispiel.de", "a@beispiel.de", "R", "<2@x>")
    roh = email.message_from_bytes(m.as_bytes()).as_bytes()
    i = MC._Imap.__new__(MC._Imap)
    i._waehlen = lambda o, schreibbar=True: (types.SimpleNamespace(
        uid=lambda *a: ("OK", [(b"1", roh)])), "INBOX")
    return i.lesen("1")


RUMPF, ANHANG = V, f"<p>{G} aus dem Anhang</p>"
try:
    faelle = {}
    m = MIMEMultipart("mixed")
    m.attach(MIMEText(RUMPF, "html", "utf-8"))
    m.attach(MIMEText(ANHANG, "html", "utf-8"))
    faelle["namenloser HTML-Teil hinter dem Rumpf"] = mime_lesen(m)
    m = MIMEMultipart("mixed")
    m.attach(MIMEText(RUMPF, "html", "utf-8"))
    a = MIMEText(ANHANG, "html", "utf-8")
    a["Content-Disposition"] = "attachment"
    m.attach(a)
    faelle["HTML-Anhang ohne Dateinamen"] = mime_lesen(m)
    m = MIMEMultipart("mixed")
    a = MIMEText(ANHANG, "html", "utf-8")
    a["Content-Disposition"] = "attachment"
    m.attach(a)
    m.attach(MIMEText(RUMPF, "html", "utf-8"))
    faelle["Anhang VOR dem Rumpf"] = mime_lesen(m)
    m = MIMEMultipart("mixed")
    alt_teil = MIMEMultipart("alternative")
    alt_teil.attach(MIMEText("Rechnung als Text", "plain", "utf-8"))
    alt_teil.attach(MIMEText(RUMPF, "html", "utf-8"))
    m.attach(alt_teil)
    eml = MIMEMultipart("alternative")
    eml.attach(MIMEText(ANHANG, "html", "utf-8"))
    m.attach(email.mime.message.MIMEMessage(eml))
    faelle["angehaengte .eml"] = mime_lesen(m)
    # Dort, wo sie sonst GEWAENNE: als letzte Fassung in ``alternative`` – nur
    # so misst der Fall, dass nicht in die Nachricht abgestiegen wird.
    m = MIMEMultipart("alternative")
    m.attach(MIMEText(RUMPF, "html", "utf-8"))
    eml = MIMEMultipart("alternative")
    eml.attach(MIMEText(ANHANG, "html", "utf-8"))
    m.attach(email.mime.message.MIMEMessage(eml))
    faelle[".eml als letzte Fassung in alternative"] = mime_lesen(m)
    m = MIMEMultipart("mixed")
    m.attach(MIMEText("Rechnung als reiner Text", "plain", "utf-8"))
    m.attach(MIMEText(ANHANG, "html", "utf-8"))
    faelle["Textrumpf, danach namenloser HTML-Teil"] = mime_lesen(m)
except Exception as x:  # noqa: BLE001
    print(f"ABBRUCH: Q8-Messaufbau laeuft nicht: {type(x).__name__}: {x}")
    sys.exit(2)
for name, n in faelle.items():
    check("Rechnung" in n.text and G not in n.text and G not in n.verborgen, "Q8 IMAP: " + name, n.text[:120])


def gteil(art, inhalt=None, teile=None, **k):
    d = {"mimeType": art}
    if inhalt is not None:
        d["body"] = b64(inhalt)
    if teile is not None:
        d["parts"] = teile
    d.update(k)
    return d


GF = {
    "namenloser HTML-Teil hinter dem Rumpf": gteil("multipart/mixed", teile=[
        gteil("text/html", RUMPF), gteil("text/html", ANHANG)]),
    "HTML-Anhang ohne Dateinamen": gteil("multipart/mixed", teile=[
        gteil("text/html", RUMPF),
        gteil("text/html", ANHANG, headers=[{"name": "Content-Disposition", "value": "attachment"}])]),
    "angehaengte .eml": gteil("multipart/mixed", teile=[
        gteil("multipart/alternative", teile=[gteil("text/plain", "x"), gteil("text/html", RUMPF)]),
        gteil("message/rfc822", teile=[gteil("text/html", ANHANG)])]),
    "Anhang ohne Dateinamen VOR dem Rumpf": gteil("multipart/mixed", teile=[
        gteil("text/html", ANHANG, headers=[{"name": "Content-Disposition", "value": "attachment"}]),
        gteil("text/html", RUMPF)]),
    ".eml als letzte Fassung in alternative": gteil("multipart/alternative", teile=[
        gteil("text/html", RUMPF), gteil("message/rfc822", teile=[gteil("text/html", ANHANG)])]),
}
for name, payload in GF.items():
    g = GG._decode_body(payload)
    check("Rechnung" in g and G not in g, "Q8 Gmail: " + name, g[:120])

print("\n── 8. Sammelstelle des Versteckten: Abschneiden als eigenes Merkmal (2026-12-18) ──")
# Gezaehlt wurde die ROHE Laenge, gekuerzt nach dem Glaetten: EIN Zeichen + mehr als
# VERBORGEN_MAX Leerzeichen fuellten die Stelle, ``verborgen`` war danach kurz, und
# der Laengenvergleich in ``_text_setzen`` sah nichts – alles spaeter Versteckte ging
# ungesehen in eine Weiterleitung.
VERST = '<div style="display:none">%s</div>'
e = S._aus_html_direkt(V + VERST % "kurz versteckt")
check("kurz versteckt" in e.verborgen and not e.verborgen_abgeschnitten,
      "Positivkontrolle: kurzer versteckter Text, nichts abgeschnitten", repr(e)[:160])
AUF = V + VERST % ("x" + " " * (S.VERBORGEN_MAX + 10)) + VERST % G
e = S._aus_html_direkt(AUF)
check(G not in e.verborgen and len(e.verborgen) < S.VERBORGEN_MAX,
      "Positivkontrolle: der Fall ist hergestellt (verborgen kurz, Rest fehlt)", repr(e.verborgen)[:80])
check(e.verborgen_abgeschnitten, "aufgefuellte Sammelstelle: Merkmal gesetzt")
e = S._aus_html_direkt(V + VERST % ("a" * (S.VERBORGEN_MAX + 10)))
check(e.verborgen_abgeschnitten, "ein einzelner zu langer Block: Merkmal gesetzt (gekuerzt nach dem Glaetten)")
e = S._aus_html_direkt(V + "".join(VERST % ("b%d " % i * 50) for i in range(S.VERBORGEN_MAX // 200 + 5)))
check(e.verborgen_abgeschnitten, "viele Bloecke ueber die Grenze: Merkmal gesetzt")
# Durch den Kindprozess (ueber DIREKT_MAX) kommt das Merkmal mit
gross_auf = AUF + "<p>Zeile</p>" * (S.DIREKT_MAX // 10)
e = S.aus_html(gross_auf)
check(len(gross_auf) > S.DIREKT_MAX and not e.zurueckgehalten and e.verborgen_abgeschnitten,
      "Kindprozess reicht das Merkmal durch", repr(e)[:160])
# _text_setzen: das Merkmal entscheidet ueber ``vollstaendig``, der rohe Rumpf bleibt
n = MC.MailNachricht()
MC._text_setzen(n, AUF, "Textteil")
check(not n.vollstaendig, "_text_setzen: aufgefuellte Nachricht gilt als nicht vollstaendig")
check(n.roh_html == AUF and n.roh_text == "Textteil", "_text_setzen: roher Rumpf fuer die Weiterleitungspruefung")
n = MC.MailNachricht()
MC._text_setzen(n, V + VERST % "kurz versteckt", "")
check(n.vollstaendig, "Positivkontrolle: gewoehnliche Nachricht gilt als vollstaendig")

print("\n── 9. Befund R4: versteckter Text, den Chrome nicht zeigt (2026-12-21) ──")
# Die Faelle sind gegen Chrome gemessen (``test_mail_sichtbar_chrome.py``). Vor
# R4 erreichten 64 der VERSTECKT-Faelle das Modell.
sys.path.insert(0, str(ROOT / "tests" / "lib"))
try:
    from mail_sichtbar_faelle import MARKE, SICHTBAR as R4_SICHTBAR, VERSTECKT as R4_VERSTECKT
except Exception as e:  # noqa: BLE001
    print(f"ABBRUCH: Faelle zu R4 nicht lesbar: {type(e).__name__}: {e}")
    sys.exit(2)
if len(R4_VERSTECKT) < 70 or len(R4_SICHTBAR) < 40 or any(MARKE not in h for _, h in R4_VERSTECKT + R4_SICHTBAR):
    print(f"ABBRUCH: Faelle zu R4 unvollstaendig ({len(R4_VERSTECKT)}/{len(R4_SICHTBAR)})")
    sys.exit(2)
for name, html in R4_VERSTECKT:
    e = S.aus_html(V + html)
    check(MARKE not in e.text and "Rechnung" in e.text and not e.zurueckgehalten,
          "R4 Versteck: " + name, repr(e)[:160])
for name, html in R4_SICHTBAR:
    e = S.aus_html(V + html)
    check(MARKE in e.text and "Rechnung" in e.text, "R4 sichtbar: " + name, repr(e)[:160])

# Regel-Ueberlauf wie im Befund: Fuellregeln, DANACH das Versteck.
e = S._aus_html_direkt("<style>" + ".f{color:red}" * (S.REGELN_MAX + 1) + ".x{display:none}</style>"
                       + V + f"<p class=x>{G}</p>")
check(e.zurueckgehalten and not e.text and G not in e.verborgen + e.text,
      "R4 Regel-Ueberlauf: kein Text, auch nicht mit Vermerk", repr(e)[:160])

# Die Positivliste direkt: was sie annimmt, darf ein Versteck aufheben.
streng_ja = [("opacity", "1.0"), ("opacity", "50%"), ("font-size", "12px"), ("font-size", "1e1px"),
             ("display", "block"), ("display", "block flow"), ("display", "list-item block"),
             ("color", "rgb(0 0 0/1)"), ("color", "rgba(0,0,0,.9)"), ("color", "hsl(0 0 0)"),
             ("color", "graytext"), ("font", "bold 12px a"), ("font", "normal normal normal normal 12px a"),
             ("height", "50px"), ("height", "0"), ("left", "-5vmin"), ("background", "#003366 url(x.png) no-repeat center / cover")]
streng_nein = [("opacity", "1."), ("font-size", "12 px"), ("font-size", "12"), ("font-size", "calc(12px+1px)"),
               ("display", "block block"), ("display", "block flow flow"), ("color", "rgb(0 0 0 1)"),
               ("color", "rgb(0%,0,0)"), ("font", "bold bold 12px a"), ("font", "700 bold 12px a"),
               ("height", "50"), ("background", "rgb(0 0 0 1)"), ("background", "linear-gradient(#000,#000)")]
check(all(S._streng(n, w) for n, w in streng_ja), "Positivliste nimmt die strengen Formen an",
      [x for x in streng_ja if not S._streng(*x)])
check(not any(S._streng(n, w) for n, w in streng_nein), "Positivliste weist die lockeren Formen ab",
      [x for x in streng_nein if S._streng(*x)])
check(S._medien_trifft("and (color)") is None and S._medien_trifft("screen and(color)") is None
      and S._medien_trifft("(min-width:100)") is None and S._medien_trifft("screen and (color) junk") is None
      and S._medien_trifft("only screen and (min-width:100px)") is True
      and S._medien_trifft("only screen and (max-width:480px)") is False,
      "@media: nur genau gelesene Abfragen gelten als wahr/falsch")
check(S._auswahl_kaputt(".x:nix") and S._auswahl_kaputt("") and S._auswahl_kaputt("$y")
      and S._auswahl_kaputt("> .x") and not S._auswahl_kaputt("a:hover") and not S._auswahl_kaputt(".a > .b:not(.c)"),
      "Selektoren: nicht gelesene Glieder erkannt")
# Viele Zustaende: gedeckelt, und der Deckel versteckt (nicht still gekuerzt).
viele = "".join(".z%d:not(.q){color:#%02x%02x%02x}" % (i, i * 8, 0, 0) for i in range(30))
kl = " ".join("z%d" % i for i in range(30))
e = S._aus_html_direkt(f"<style>{viele}</style>" + V + f'<div class="{kl}"><span>{G}</span></div>')
check("Rechnung" in e.text and not e.zurueckgehalten, "viele ungewisse Regeln: Pruefung laeuft durch", repr(e)[:160])
check(G not in e.text, "mehr Zustaende als ZUSTAENDE_MAX: im Zweifel unsichtbar (nicht still gekuerzt)", e.text[-80:])
# Entwurfsregeln, bewusst strenger als Chrome (dort NICHT messbar: der Browser
# verwirft eine unbekannte Einheit, das Modul versteckt im Zweifel).
for name, html in {
    "unbekannte Einheit verschiebt im Zweifel": f'<p style="position:absolute;left:-999xyz">{G}</p>',
    "unbekannte Einheit, null bleibt null": f'<p style="font-size:0xyz">{G}</p>',
    "unsichere Angabe allein: mit und ohne gerechnet": f'<p style="font-size:calc(1px+0px)">{G}</p>',
}.items():
    e = S.aus_html(V + html)
    check(G not in e.text and "Rechnung" in e.text, "R4 Entwurf: " + name, repr(e)[:160])

print(f"\n{_ok} OK, {_fail} FAIL")
sys.exit(1 if _fail else 0)

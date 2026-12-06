"""Steuerung von kleinanzeigen.de per Playwright.

Kleinanzeigen hat keine offizielle API. Der Agent bedient deshalb einen echten Browser mit
deinem eingeloggten Profil. Ändert Kleinanzeigen sein Seitenlayout, müssen ggf. die
SELEKTOREN unten angepasst werden (mit --debug werden Screenshots in debug/ gespeichert).
"""
import random
import re
import time
from pathlib import Path

from playwright.sync_api import TimeoutError as PwTimeout
from playwright.sync_api import sync_playwright

BASIS = "https://www.kleinanzeigen.de"
PROFIL = Path(__file__).with_name("browser-profil")
DEBUG = Path(__file__).with_name("debug")

SELEKTOREN = {
    "treffer": "article.aditem",
    "treffer_preis": ".aditem-main--middle--price-shipping--price",
    "treffer_titel": "h2 a, .text-module-begin a, a.ellipsis",
    "treffer_text": ".aditem-main--middle--description",
    "treffer_ort": ".aditem-main--top--left",
    "anzeige_titel": "#viewad-title",
    "anzeige_preis": "#viewad-price",
    "anzeige_text": "#viewad-description-text",
    "anzeige_details": "#viewad-details",
    "anzeige_ort": "#viewad-locality",
    "anzeige_verkaeufer": "#viewad-contact",
    "anzeige_versand": "#boxedarticle--details--shipping, .boxedarticle--details--shipping",
    "nachricht_button": "text=/Nachricht schreiben/i",
    "nachricht_textfeld": "textarea[name='message'], #viewad-contact-message, textarea",
    "nachricht_senden": "button:has-text('Nachricht senden'), button[type='submit']:has-text('Senden')",
    "cookie_ok": "#gdpr-banner-accept, button:has-text('Alle akzeptieren')",
    "postfach_eintrag": "[data-testid*='conversation'], li[class*='conversation'], a[href*='conversationId']",
    "chat_bereich": "main",
    "eingeloggt": "a[href*='m-meine-anzeigen'], #user-email, [data-testid='user-menu']",
}


def pause(min_s=2.0, max_s=6.0):
    time.sleep(random.uniform(min_s, max_s))


def preis_zahl(text: str | None) -> float | None:
    if not text:
        return None
    m = re.search(r"(\d[\d.]*)(?:,(\d{1,2}))?\s*€", text)
    if not m:
        return None
    return float(m.group(1).replace(".", "") + "." + (m.group(2) or "0"))


class Kleinanzeigen:
    def __init__(self, sichtbar: bool = False, debug: bool = False):
        self.debug = debug
        self._pw = sync_playwright().start()
        self.ctx = self._pw.chromium.launch_persistent_context(
            str(PROFIL),
            headless=not sichtbar,
            locale="de-DE",
            viewport={"width": 1280, "height": 900},
        )
        self.page = self.ctx.pages[0] if self.ctx.pages else self.ctx.new_page()

    def schliessen(self):
        self.ctx.close()
        self._pw.stop()

    # ------------------------------------------------------------------ Hilfen
    def _oeffnen(self, url: str):
        self.page.goto(url, wait_until="domcontentloaded", timeout=45000)
        pause(1.5, 3.5)
        try:
            self.page.locator(SELEKTOREN["cookie_ok"]).first.click(timeout=2000)
        except PwTimeout:
            pass

    def _text(self, sel: str) -> str:
        loc = self.page.locator(sel).first
        try:
            return loc.inner_text(timeout=2500).strip()
        except PwTimeout:
            return ""

    def _debug(self, name: str):
        if self.debug:
            DEBUG.mkdir(exist_ok=True)
            stempel = time.strftime("%Y%m%d-%H%M%S")
            self.page.screenshot(path=str(DEBUG / f"{stempel}-{name}.png"), full_page=True)
            (DEBUG / f"{stempel}-{name}.html").write_text(self.page.content(), encoding="utf-8")

    # ------------------------------------------------------------------ Login
    def login_interaktiv(self):
        self._oeffnen(BASIS + "/m-einloggen.html")
        print("Bitte im geöffneten Browserfenster bei Kleinanzeigen einloggen.")
        input("Wenn du eingeloggt bist, hier Enter drücken … ")
        print("Eingeloggt bleibt gespeichert in", PROFIL)

    def ist_eingeloggt(self) -> bool:
        self._oeffnen(BASIS + "/m-nachrichten.html")
        return "m-einloggen" not in self.page.url

    # ------------------------------------------------------------------ Suche
    @staticmethod
    def such_url(begriff: str, min_preis: float, max_preis: float, seite: int) -> str:
        preis = f"preis:{int(min_preis)}:{int(max_preis)}"
        teile = [f"s-{preis}"]
        if seite > 1:
            teile.append(f"seite:{seite}")
        if begriff:
            teile.append(begriff.strip().replace(" ", "-"))
        teile.append("k0")
        return BASIS + "/" + "/".join(teile)

    def suche(self, url: str) -> list[dict]:
        self._oeffnen(url)
        self._debug("suche")
        s = SELEKTOREN
        treffer = self.page.eval_on_selector_all(
            s["treffer"],
            """(els, s) => els.map(e => {
                const q = sel => { const x = e.querySelector(sel); return x ? x.innerText.trim() : '' };
                const link = e.getAttribute('data-href') || (e.querySelector('a') || {}).getAttribute?.('href') || '';
                return {
                    ad_id: e.getAttribute('data-adid') || '',
                    url: link,
                    titel: q(s.treffer_titel),
                    preis_text: q(s.treffer_preis),
                    kurztext: q(s.treffer_text),
                    ort: q(s.treffer_ort),
                };
            })""",
            s,
        )
        ergebnis = []
        for t in treffer:
            if not t["ad_id"] or not t["url"]:
                continue  # Werbeplätze
            t["url"] = t["url"] if t["url"].startswith("http") else BASIS + t["url"]
            t["preis"] = preis_zahl(t["preis_text"])
            ergebnis.append(t)
        return ergebnis

    def details(self, url: str) -> dict:
        self._oeffnen(url)
        self._debug("anzeige")
        s = SELEKTOREN
        verkaeufer = self._text(s["anzeige_verkaeufer"])
        preis_text = self._text(s["anzeige_preis"])
        return {
            "titel": self._text(s["anzeige_titel"]),
            "preis_text": preis_text,
            "preis": preis_zahl(preis_text),
            "beschreibung": self._text(s["anzeige_text"])[:4000],
            "details": self._text(s["anzeige_details"]),
            "versand": self._text(s["anzeige_versand"]),
            "ort": self._text(s["anzeige_ort"]),
            "verkaeufer": verkaeufer[:500],
            "privat": "gewerblich" not in verkaeufer.lower(),
            "url": url,
        }

    # ------------------------------------------------------------------ Nachrichten
    def sende_an_anzeige(self, url: str, text: str) -> bool:
        """Erste Nachricht über das Kontaktformular der Anzeige."""
        if self.page.url != url:
            self._oeffnen(url)
        s = SELEKTOREN
        try:
            feld = self.page.locator(s["nachricht_textfeld"]).first
            if not feld.is_visible():
                self.page.locator(s["nachricht_button"]).first.click(timeout=5000)
                pause(1, 2)
                feld = self.page.locator(s["nachricht_textfeld"]).first
            feld.click(timeout=5000)
            feld.fill("")
            feld.type(text, delay=random.randint(25, 60))  # menschlich tippen
            pause(0.8, 2)
            self.page.locator(s["nachricht_senden"]).first.click(timeout=5000)
            pause(2, 4)
            self._debug("gesendet")
            return True
        except PwTimeout:
            self._debug("senden-fehler")
            print("  ! Konnte Nachricht nicht senden (Selektoren prüfen, --debug nutzen)")
            return False

    def postfach_texte(self, max_unterhaltungen: int = 25):
        """Öffnet die neuesten Unterhaltungen im Postfach und liefert (index, seitentext)."""
        self._oeffnen(BASIS + "/m-nachrichten.html")
        pause(2, 4)
        self._debug("postfach")
        eintraege = self.page.locator(SELEKTOREN["postfach_eintrag"])
        anzahl = min(eintraege.count(), max_unterhaltungen)
        for i in range(anzahl):
            try:
                eintraege.nth(i).click(timeout=5000)
                pause(1.5, 3)
                yield i, self.page.locator(SELEKTOREN["chat_bereich"]).first.inner_text(timeout=5000)
            except PwTimeout:
                continue

    def antworte_im_postfach(self, index: int, text: str) -> bool:
        """Antwortet in der Unterhaltung Nummer `index` (wie von postfach_texte geliefert)."""
        self._oeffnen(BASIS + "/m-nachrichten.html")
        pause(2, 3)
        try:
            self.page.locator(SELEKTOREN["postfach_eintrag"]).nth(index).click(timeout=5000)
            pause(1.5, 3)
            feld = self.page.locator("textarea").last
            feld.click(timeout=5000)
            feld.type(text, delay=random.randint(25, 60))
            pause(0.8, 2)
            knopf = self.page.locator("button:has-text('Senden'), button[aria-label*='enden']")
            if knopf.count():
                knopf.first.click(timeout=3000)
            else:
                feld.press("Enter")
            pause(2, 3)
            self._debug("antwort")
            return True
        except PwTimeout:
            self._debug("antwort-fehler")
            print("  ! Konnte Antwort nicht senden (Selektoren prüfen, --debug nutzen)")
            return False

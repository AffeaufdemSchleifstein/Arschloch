"""Alles, wofür Claude gebraucht wird: Anzeigen bewerten und verhandeln."""
import json
from typing import Literal

import anthropic
from pydantic import BaseModel

client = anthropic.Anthropic()  # liest ANTHROPIC_API_KEY bzw. `ant auth login`

VERHALTENSREGELN = """\
Du verhandelst auf Kleinanzeigen im Namen deines Nutzers, um gebrauchte Artikel günstig zu kaufen.

Regeln, die immer gelten:
- Freundlich, locker, per Du/Sie wie der Verkäufer, kurze Nachrichten (1–4 Sätze), wie ein echter Mensch
  auf Kleinanzeigen schreibt. Keine Floskeln wie "Sehr geehrte Damen und Herren", keine Emojis-Flut.
- Ehrlich bleiben: Erfinde keine Geschichten (kein "bin Student", kein "für mein krankes Kind"), keine
  erfundenen Konkurrenzangebote und keine falschen Behauptungen über Mängel. Zulässige Argumente:
  Barzahlung, schnelle/flexible Abholung, unkomplizierte Abwicklung, tatsächliche Marktpreise vergleichbarer
  Artikel, sichtbares Alter/Gebrauchsspuren laut Anzeige, Versandaufwand fällt weg.
- Nie mehr bieten als die Schmerzgrenze. Gebote steigen nur in kleiner werdenden Schritten.
- Keine Zahlungs-, Adress- oder Kontodaten nennen, nichts überweisen, keine Links anklicken lassen.
  Bei Fragen zu Zahlung/Treffpunkt: "Klären wir gerne, sobald wir uns einig sind."
- Wenn der Verkäufer genervt ist oder klar Nein sagt: höflich bedanken und aufhören.
- Kein Spam: Nicht drängeln, keine mehrfachen Nachrichten hintereinander.
"""


class Bewertung(BaseModel):
    kaufen: bool
    grund: str
    funktioniert_laut_anzeige: bool
    marktwert_eur: float
    startgebot_eur: float
    schmerzgrenze_eur: float
    erste_nachricht: str


class Zug(BaseModel):
    verkaeufer_status: Literal[
        "keine_neue_antwort", "nimmt_unser_gebot_an", "gegenangebot", "frage", "lehnt_ab", "verkauft"
    ]
    verkaeufer_preis_eur: float | None
    aktion: Literal["nachricht_senden", "warten", "aufgeben", "deal_melden", "angebot_melden"]
    unser_neues_gebot_eur: float | None
    nachricht: str
    zusammenfassung: str


class Nachricht(BaseModel):
    von: Literal["ich", "verkaeufer"]
    text: str


class Gespraech(BaseModel):
    gehoert_zur_anzeige: bool
    nachrichten: list[Nachricht]


def _frage(cfg: dict, system: str, prompt: str, schema: type[BaseModel], effort: str = "medium"):
    resp = client.beta.messages.create(
        model=cfg.get("modell", "claude-opus-5-5"),
        max_tokens=16000,
        system=system,
        messages=[{"role": "user", "content": prompt}],
        output_config={
            "effort": effort,
            "format": {"type": "json_schema", "schema": _strikt(schema.model_json_schema())},
        },
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    if resp.stop_reason == "refusal":
        raise RuntimeError("Claude hat die Anfrage abgelehnt")
    text = next(b.text for b in resp.content if b.type == "text")
    return schema.model_validate_json(text)


def _strikt(schema: dict) -> dict:
    """JSON-Schema für Structured Outputs: additionalProperties=false, alles required."""
    def fix(s):
        if isinstance(s, dict):
            if s.get("type") == "object":
                s["additionalProperties"] = False
                s["required"] = list(s.get("properties", {}).keys())
            for v in s.values():
                fix(v)
        elif isinstance(s, list):
            for v in s:
                fix(v)
        return s
    return fix(schema)


def bewerte_anzeige(cfg: dict, anzeige: dict) -> Bewertung:
    budget = cfg["budget_pro_artikel_eur"]
    prompt = f"""Prüfe diese Kleinanzeige.

Anzeige:
{json.dumps(anzeige, ensure_ascii=False, indent=2)}

Vorgaben:
- Maximales Budget pro Artikel: {budget} €
- Der Angebotspreis soll mindestens {int(cfg['min_ersparnis_vs_marktwert']*100)} % unter dem realistischen
  Gebraucht-Marktwert (übliche Verkaufspreise auf Kleinanzeigen/eBay) liegen.
- Der Artikel muss laut Anzeige voll funktionieren. Ausschließen: "defekt", "für Bastler", "ungetestet",
  "ohne Gewähr auf Funktion", fehlende wichtige Teile, Ersatzteile, Tausch-only, "Zu verschenken",
  Suchanzeigen ("Suche ..."), verdächtige Anzeigen (zu gut um wahr zu sein, nur Vorkasse/Überweisung).
- {"Nur Abholung möglich ist ok, Versand ebenfalls." if cfg.get("versand_ok", True) else "Abholung muss möglich sein."}
- Bei "Festpreis" nur kaufen, wenn der Preis schon sehr gut ist; Startgebot dann knapp darunter.

Wenn kaufen=true:
- marktwert_eur: deine realistische Schätzung.
- schmerzgrenze_eur: das Maximum, das sich noch klar lohnt – höchstens {budget} € und höchstens der Angebotspreis.
- startgebot_eur: ein ambitioniertes, aber nicht unverschämtes Eröffnungsgebot (meist 55–75 % des
  Angebotspreises, je nach "VB"/"Festpreis" und wie gut der Preis schon ist).
- erste_nachricht: die erste Nachricht an den Verkäufer, die das Startgebot nennt und kurz begründet.
  Frag ggf. nebenbei nach, ob alles funktioniert. Kein "Ist das noch da?" ohne Gebot.
Wenn kaufen=false: Zahlen auf 0 und erste_nachricht leer."""
    return _frage(cfg, VERHALTENSREGELN, prompt, Bewertung, effort="medium")


def naechster_zug(cfg: dict, v: dict, max_nachrichten: int) -> Zug:
    eigene = sum(1 for m in v["verlauf"] if m["von"] == "ich")
    zusagen = cfg.get("automatisch_zusagen", False)
    prompt = f"""Laufende Verhandlung.

Artikel: {v['titel']}
Link: {v['url']}
Angebotspreis: {v['angebotspreis']} €
Geschätzter Marktwert: {v['marktwert']} €
Unser letztes Gebot: {v['letztes_gebot']} €
SCHMERZGRENZE (niemals überschreiten): {v['schmerzgrenze']} €
Bisher von uns gesendete Nachrichten: {eigene} von maximal {max_nachrichten}

Verlauf (älteste zuerst):
{json.dumps(v['verlauf'], ensure_ascii=False, indent=2)}

Entscheide den nächsten Schritt:
- Hat der Verkäufer seit unserer letzten Nachricht nicht geantwortet: verkaeufer_status=keine_neue_antwort, aktion=warten.
- Nimmt er unser letztes Gebot an: aktion=deal_melden, nachricht leer (der Nutzer meldet sich selbst).
- Macht er ein Gegenangebot ≤ Schmerzgrenze: {"aktion=nachricht_senden mit einer kurzen Zusage zu genau diesem Preis (unser_neues_gebot_eur = sein Preis), ODER noch einmal leicht nachverhandeln, wenn realistisch Luft ist." if zusagen else "aktion=angebot_melden (der Nutzer entscheidet selbst), es sei denn, es ist klar noch Luft – dann einmal leicht nachverhandeln mit aktion=nachricht_senden."}
- Gegenangebot über Schmerzgrenze: ein neues, etwas höheres Gebot (≤ Schmerzgrenze) mit Begründung, oder –
  wenn wir schon an der Grenze sind – freundlich sagen, dass mehr nicht drin ist (unser Gebot gilt weiter).
- Fragt er etwas: kurz und ehrlich beantworten, Gebot im Spiel halten.
- Lehnt er klar ab / ist verkauft / Limit an Nachrichten erreicht: aktion=aufgeben, ggf. kurze freundliche Verabschiedung als nachricht (sonst leer).
unser_neues_gebot_eur: das Gebot, das in der Nachricht steht (sonst null).
zusammenfassung: ein Satz für den Nutzer, was gerade los ist."""
    return _frage(cfg, VERHALTENSREGELN, prompt, Zug, effort="medium")


def lese_gespraech(cfg: dict, seitentext: str, titel: str, eigene_nachrichten: list[str]) -> Gespraech:
    """Zieht aus dem rohen Text einer Kleinanzeigen-Chatseite die Nachrichten heraus.
    So bleibt der Agent robust, wenn sich das HTML der Seite ändert."""
    prompt = f"""Unten steht der rohe Text einer geöffneten Unterhaltung im Kleinanzeigen-Postfach.

Gesuchte Anzeige: "{titel}"
Diese Nachrichten habe ICH (der Käufer) geschickt (helfen beim Zuordnen):
{json.dumps(eigene_nachrichten, ensure_ascii=False)}

Aufgabe: Gehört die Unterhaltung zu der gesuchten Anzeige? Wenn ja, liste alle Nachrichten in
Reihenfolge auf (von="ich" oder "verkaeufer"). Navigations-/Werbetexte, Zeitstempel und
Systemhinweise von Kleinanzeigen weglassen.

--- SEITENTEXT ---
{seitentext[:20000]}"""
    return _frage(cfg, "Du extrahierst Chatverläufe genau und vollständig.", prompt, Gespraech, effort="low")

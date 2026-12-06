"""Kleinanzeigen-Schnäppchen-Agent.

  python agent.py login       – einmalig: im Browser bei Kleinanzeigen einloggen
  python agent.py run         – Dauerbetrieb: suchen, anschreiben, verhandeln, Push bei Deal
  python agent.py run --budget 150 --suche "playstation 5" --suche "nintendo switch"
                              – nur nach diesen Begriffen suchen (ohne --suche: alles bis zum Budget)
  python agent.py einmal      – nur ein Durchlauf
  python agent.py status      – Übersicht über alle Verhandlungen
  python agent.py testpush    – Push-Nachricht testen

Optionen: --sichtbar (Browserfenster anzeigen), --debug (Screenshots nach debug/)
"""
import argparse
import sys
import time
import traceback
from pathlib import Path

import yaml

import brain
from ka_browser import Kleinanzeigen, pause
from notify import push
from store import Store

CONFIG = Path(__file__).with_name("config.yaml")


def lade_config(args=None) -> dict:
    if not CONFIG.exists():
        sys.exit("config.yaml fehlt – kopiere config.example.yaml nach config.yaml und passe sie an.")
    cfg = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    if args is not None and args.suche:
        cfg["suchen"] = [{"begriff": b} for b in args.suche]
    if args is not None and args.budget:
        cfg["budget_pro_artikel_eur"] = args.budget
    return cfg


def eur(x) -> str:
    return "–" if x is None else f"{x:.0f} €"


def gewinn(cfg: dict, v: dict, preis: float) -> float:
    return brain.netto_erloes(cfg, v["marktwert"]) - preis


# ---------------------------------------------------------------------------- Postfach
def bearbeite_postfach(cfg: dict, ka: Kleinanzeigen, db: Store):
    offene = db.offene()
    if not offene:
        return
    print(f"Postfach: {len(offene)} offene Verhandlung(en) prüfen …")
    erledigt = set()
    for index, text in ka.postfach_texte():
        for v in offene:
            if v["ad_id"] in erledigt:
                continue
            # günstige Vorauswahl, bevor Claude den Text liest
            if v["titel"][:25].lower() not in text.lower():
                continue
            eigene = [m["text"] for m in v["verlauf"] if m["von"] == "ich"]
            gespraech = brain.lese_gespraech(cfg, text, v["titel"], eigene)
            if not gespraech.gehoert_zur_anzeige:
                continue
            erledigt.add(v["ad_id"])
            neue_verlauf = [{"von": m.von, "text": m.text, "zeit": time.time()} for m in gespraech.nachrichten]
            alt_verkaeufer = sum(1 for m in v["verlauf"] if m["von"] == "verkaeufer")
            neu_verkaeufer = sum(1 for m in neue_verlauf if m["von"] == "verkaeufer")
            if neu_verkaeufer <= alt_verkaeufer:
                continue  # keine neue Antwort
            v["verlauf"] = neue_verlauf
            db.aktualisiere(v["ad_id"], verlauf=neue_verlauf)
            verhandle(cfg, ka, db, v, index)
            break


def verhandle(cfg: dict, ka: Kleinanzeigen, db: Store, v: dict, postfach_index: int):
    max_n = cfg.get("max_nachrichten_pro_verhandlung", 6)
    zug = brain.naechster_zug(cfg, v, max_n)
    print(f"  {v['titel'][:50]}: {zug.zusammenfassung}")

    gebot = zug.unser_neues_gebot_eur
    if gebot is not None and gebot > v["schmerzgrenze"] + 0.01:
        print(f"  ! Gebot {eur(gebot)} über Schmerzgrenze {eur(v['schmerzgrenze'])} – wird nicht gesendet.")
        return

    if zug.aktion == "deal_melden":
        preis = zug.verkaeufer_preis_eur or v["letztes_gebot"]
        if preis > v["schmerzgrenze"] + 0.01:
            print(f"  ! Angeblicher Deal zu {eur(preis)} liegt über dem Limit – ignoriert.")
            return
        db.aktualisiere(v["ad_id"], status="deal", letztes_gebot=preis, notiz=zug.zusammenfassung)
        push(cfg, f"Deal! {v['titel'][:40]} für {eur(preis)}",
             f"Verkäufer ist einverstanden (Angebot war {eur(v['angebotspreis'])}). "
             f"Weiterverkauf ~{eur(v['marktwert'])}, erwarteter Gewinn ~{eur(gewinn(cfg, v, preis))}. "
             f"Bitte selbst im Chat Abholung/Zahlung klären.\n{zug.zusammenfassung}", v["url"], prio="urgent")
        return

    if zug.aktion == "angebot_melden":
        db.aktualisiere(v["ad_id"], status="angebot_vom_verkaeufer", notiz=zug.zusammenfassung)
        push(cfg, f"Angebot: {v['titel'][:40]} für {eur(zug.verkaeufer_preis_eur)}",
             f"Liegt unter deinem Limit von {eur(v['schmerzgrenze'])} (Start war {eur(v['angebotspreis'])}). "
             f"Erwarteter Gewinn ~{eur(gewinn(cfg, v, zug.verkaeufer_preis_eur or v['schmerzgrenze']))}. "
             f"Antworte selbst im Chat, wenn du zusagen willst.\n{zug.zusammenfassung}", v["url"])
        return

    if zug.aktion == "warten":
        return

    eigene = sum(1 for m in v["verlauf"] if m["von"] == "ich")
    if zug.aktion == "nachricht_senden" and eigene >= max_n:
        zug.aktion, zug.nachricht = "aufgeben", ""

    if zug.nachricht.strip():
        print(f"  → {zug.nachricht}")
        if not cfg.get("probelauf", True):
            if not ka.antworte_im_postfach(postfach_index, zug.nachricht):
                return
        v["verlauf"].append({"von": "ich", "text": zug.nachricht, "zeit": time.time()})

    felder = {"verlauf": v["verlauf"], "notiz": zug.zusammenfassung}
    if gebot is not None:
        felder["letztes_gebot"] = gebot
    if zug.aktion == "aufgeben":
        felder["status"] = "verkauft" if zug.verkaeufer_status == "verkauft" else "aufgegeben"
    elif (cfg.get("automatisch_zusagen") and gebot is not None
          and zug.verkaeufer_preis_eur is not None and abs(gebot - zug.verkaeufer_preis_eur) < 0.01):
        felder["status"] = "deal"
        push(cfg, f"Deal! {v['titel'][:40]} für {eur(gebot)}",
             f"Agent hat zugesagt, erwarteter Gewinn ~{eur(gewinn(cfg, v, gebot))}. Bitte Abholung/Zahlung im Chat klären.\n{zug.zusammenfassung}",
             v["url"], prio="urgent")
    db.aktualisiere(v["ad_id"], **felder)


# ---------------------------------------------------------------------------- Suche
def suche_neue_deals(cfg: dict, ka: Kleinanzeigen, db: Store):
    budget = cfg["budget_pro_artikel_eur"]
    if db.zugesagte_summe() >= cfg.get("gesamt_budget_eur", float("inf")):
        print("Gesamtbudget ist durch Deals ausgeschöpft – keine neuen Kontakte.")
        return
    frei_heute = cfg.get("neue_kontakte_pro_tag", 15) - db.kontakte_seit(24 * 3600)
    frei = min(cfg.get("neue_kontakte_pro_durchlauf", 5), frei_heute)
    if frei <= 0:
        print("Tageslimit an neuen Kontakten erreicht.")
        return

    # Eine Anzeige, deren Preis knapp über dem Budget liegt, lässt sich evtl. noch runterhandeln.
    max_suchpreis = budget * 1.3
    kandidaten = []
    for suche in cfg.get("suchen", [{"begriff": ""}]):
        if suche.get("url"):
            urls = [suche["url"]]
        else:
            urls = [ka.such_url(suche.get("begriff", ""), cfg.get("mindest_preis_eur", 10), max_suchpreis, s)
                    for s in range(1, cfg.get("seiten_pro_suche", 2) + 1)]
        for url in urls:
            for t in ka.suche(url):
                if not db.schon_gesehen(t["ad_id"]) and t["preis"]:
                    kandidaten.append(t)
            pause(3, 7)

    print(f"{len(kandidaten)} neue Anzeigen gefunden.")
    kontaktiert = 0
    for t in kandidaten:
        if kontaktiert >= frei:
            break
        db.markiere_gesehen(t["ad_id"])
        # schnelle Vorfilter ohne KI
        tl = (t["titel"] + " " + t["kurztext"]).lower()
        if any(w in tl for w in ("defekt", "bastler", "suche ", "tausche", "zu verschenken", "ersatzteil")):
            continue
        d = ka.details(t["url"])
        if cfg.get("nur_privat", True) and not d["privat"]:
            continue
        if not d["preis"]:
            continue
        try:
            b = brain.bewerte_anzeige(cfg, d)
        except Exception as e:
            print(f"  Bewertung fehlgeschlagen: {e}")
            continue
        if not b.kaufen or not b.funktioniert_laut_anzeige:
            print(f"  ✗ {d['titel'][:50]} ({eur(d['preis'])}): {b.grund}")
            continue
        nachfrage_ok = {"hoch": 2, "mittel": 1, "niedrig": 0}
        if nachfrage_ok[b.nachfrage] < nachfrage_ok[cfg.get("min_nachfrage", "mittel")]:
            print(f"  ✗ {d['titel'][:50]}: Nachfrage {b.nachfrage}")
            continue
        grenze = round(min(brain.max_einkaufspreis(cfg, b.wiederverkaufspreis_eur), budget, d["preis"]))
        # Angebotspreis darf nicht zu weit über dem liegen, was sich lohnt – sonst ist Runterhandeln aussichtslos
        if grenze <= 0 or d["preis"] > grenze * (1 + cfg.get("max_runterhandeln", 0.3)):
            print(f"  ✗ {d['titel'][:50]} ({eur(d['preis'])}): Weiterverkauf ~{eur(b.wiederverkaufspreis_eur)}, "
                  f"lohnt sich nur bis {eur(grenze)}")
            continue
        start = min(b.startgebot_eur, grenze)
        netto = brain.netto_erloes(cfg, b.wiederverkaufspreis_eur)
        print(f"  ✓ {d['titel'][:50]} – Preis {eur(d['preis'])}, Weiterverkauf ~{eur(b.wiederverkaufspreis_eur)} "
              f"(Nachfrage {b.nachfrage}, ~{b.verkaufsdauer_tage} Tage)")
        print(f"    Start {eur(start)}, Limit {eur(grenze)} → Gewinn {eur(netto - grenze)} bis {eur(netto - start)}. "
              f"Risiken: {b.risiken}")
        print(f"    → {b.erste_nachricht}")
        kontaktiert += 1
        if cfg.get("probelauf", True):
            continue  # im Probelauf nichts speichern
        if not ka.sende_an_anzeige(t["url"], b.erste_nachricht):
            kontaktiert -= 1
            continue
        db.neue_verhandlung(t["ad_id"], t["url"], d["titel"], d["preis"], b.wiederverkaufspreis_eur,
                            grenze, start, b.erste_nachricht)
        pause(20, 60)  # nicht im Sekundentakt Leute anschreiben
    print(f"{kontaktiert} Verkäufer angeschrieben.")


# ---------------------------------------------------------------------------- CLI
def durchlauf(cfg, args):
    db = Store()
    ka = Kleinanzeigen(sichtbar=args.sichtbar, debug=args.debug)
    try:
        if not ka.ist_eingeloggt():
            push(cfg, "Kleinanzeigen-Agent: nicht eingeloggt", "Bitte `python agent.py login` ausführen.")
            sys.exit("Nicht eingeloggt – bitte zuerst `python agent.py login`.")
        if cfg.get("probelauf", True):
            print("*** PROBELAUF – es wird nichts gesendet (probelauf: false in config.yaml) ***")
        bearbeite_postfach(cfg, ka, db)
        suche_neue_deals(cfg, ka, db)
    finally:
        ka.schliessen()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("befehl", choices=["login", "run", "einmal", "status", "testpush"])
    p.add_argument("--suche", action="append", metavar="BEGRIFF",
                   help='nur danach suchen, z. B. --suche "playstation 5" (mehrfach möglich). '
                        'Ohne --suche: alles bis zum Budget')
    p.add_argument("--budget", type=float, help="max. Einkaufspreis pro Artikel in € (überschreibt config.yaml)")
    p.add_argument("--sichtbar", action="store_true")
    p.add_argument("--debug", action="store_true")
    args = p.parse_args()
    cfg = lade_config(args)

    if args.befehl == "login":
        ka = Kleinanzeigen(sichtbar=True)
        ka.login_interaktiv()
        ka.schliessen()
    elif args.befehl == "testpush":
        push(cfg, "Test vom Kleinanzeigen-Agent", "Wenn du das liest, klappen die Push-Nachrichten.")
    elif args.befehl == "status":
        for v in Store().alle():
            print(f"[{v['status']:>22}] {v['titel'][:45]:45} Preis {eur(v['angebotspreis']):>6} "
                  f"Gebot {eur(v['letztes_gebot']):>6} Limit {eur(v['schmerzgrenze']):>6} "
                  f"Weiterverk. {eur(v['marktwert']):>6} Gewinn {eur(gewinn(cfg, v, v['letztes_gebot'])):>6}  "
                  f"{v['notiz'][:50]}")
    elif args.befehl == "einmal":
        durchlauf(cfg, args)
    else:
        while True:
            try:
                durchlauf(cfg, args)
            except SystemExit:
                raise
            except Exception:
                traceback.print_exc()
            minuten = cfg.get("durchlauf_alle_minuten", 15)
            print(f"Nächster Durchlauf in {minuten} Minuten …\n")
            time.sleep(minuten * 60)
            cfg = lade_config(args)  # Änderungen an config.yaml ohne Neustart übernehmen


if __name__ == "__main__":
    main()

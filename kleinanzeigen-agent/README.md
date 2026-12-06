# Kleinanzeigen-Schnäppchen-Agent

Sucht auf Kleinanzeigen nach funktionierenden, **gefragten** Artikeln, die sich mit Gewinn
weiterverkaufen lassen, schreibt die Verkäufer freundlich an und handelt sie runter. Sagt ein Verkäufer zu, bekommst du
eine **Push-Nachricht aufs Handy**.

## So funktioniert's
1. **Suchen:** entweder nur nach dem, was du angibst (`--suche "playstation 5"`), oder alles bis zu
   deinem Budget (`--budget 150`).
2. **Bewerten (Claude):** realistischen Wiederverkaufspreis und Nachfrage schätzen (wie schnell
   verkauft sich das wieder?), Defektes/Bastlerware/Fakes/No-Name-Ware aussortieren. Daraus rechnet
   der Code dein **Limit**: der höchste Einkaufspreis, bei dem nach Gebühren und Nebenkosten noch
   dein Mindestgewinn (Standard 25 €) und deine Mindestmarge (Standard 30 %) übrig bleiben –
   und nie mehr als dein Budget.
3. **Anschreiben:** erstes Gebot (meist 55–75 % vom Preis) mit ehrlicher Begründung
   (Barzahlung, schnelle Abholung …).
4. **Verhandeln:** alle 15 Min. Postfach prüfen, auf Antworten reagieren, Gebote in kleiner
   werdenden Schritten erhöhen – **nie über deine Schmerzgrenze/dein Budget** (wird im Code erzwungen,
   nicht nur im Prompt).
5. **Push:**
   - „Deal!“ – Verkäufer nimmt dein Gebot an.
   - „Angebot“ – Verkäufer bietet einen Preis unter deinem Limit an; du entscheidest
     (oder `automatisch_zusagen: true`).

Den Kauf selbst (Treffpunkt, Bezahlung) machst du immer selbst – der Agent gibt nie Zahlungs-
oder Adressdaten raus und erfindet keine Geschichten.

## Einrichtung (auf deinem eigenen Rechner)
```bash
cd kleinanzeigen-agent
python3 -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium
cp config.example.yaml config.yaml                     # dann Budget usw. eintragen
```

**Claude-Zugang:** `ant auth login` (Browser-Anmeldung mit Claude-Console-Konto) – oder einen
API-Key setzen: `export ANTHROPIC_API_KEY=...` (Key unter console.anthropic.com).

**Push aufs Handy:** App **ntfy** installieren (iOS/Android, kostenlos), dort ein Thema mit langem,
zufälligem Namen abonnieren und denselben Namen in `config.yaml` bei `ntfy_thema` eintragen.
Test: `python agent.py testpush`

**Kleinanzeigen-Login (einmalig):**
```bash
python agent.py login      # Browserfenster öffnet sich, normal einloggen, dann Enter
```

## Benutzen
```bash
python agent.py einmal --sichtbar   # erster Test: Probelauf, du siehst was passiert
python agent.py run --budget 150                     # alles bis 150 €, was sich lohnt
python agent.py run --budget 300 --suche "iphone 13" --suche "airpods pro"   # nur danach
python agent.py status              # Übersicht aller Verhandlungen
```
Standardmäßig ist `probelauf: true` – dann wird **nichts verschickt**, du siehst nur, welche
Anzeigen er nehmen würde und was er schreiben würde. Wenn dir das gefällt: `probelauf: false`.

## Wichtig zu wissen
- **Nicht live getestet:** Kleinanzeigen hat keine offizielle Schnittstelle, der Agent bedient den
  Browser. Die Seitenstruktur (Selektoren in `ka_browser.py` → `SELEKTOREN`) habe ich nach bestem
  Wissen gesetzt, konnte sie aber nicht gegen die echte Seite testen. Wenn etwas hakt:
  `--sichtbar --debug` laufen lassen, Screenshots/HTML landen in `debug/` – damit lässt sich der
  passende Selektor schnell anpassen. Die Chatverläufe liest Claude aus dem Seitentext, das ist
  bewusst robust gegen Layoutänderungen.
- **Konto-Risiko:** Automatisiertes Anschreiben verstößt gegen die Nutzungsbedingungen von
  Kleinanzeigen; bei zu vielen Nachrichten kann dein Konto gesperrt werden. Deshalb Limits
  (`neue_kontakte_pro_tag`, Pausen zwischen Nachrichten). Lieber niedrig lassen.
- **Kosten:** Jede Bewertung/Antwort ist ein Claude-Aufruf (Claude Opus 5.5). Bei 15 Kontakten am
  Tag grob einige Cent bis wenige Euro pro Tag – im Blick behalten in der Console.
- **Gewerblich?** Wer regelmäßig mit Gewinn weiterverkauft, gilt schnell als gewerblicher Händler
  (Gewerbeanmeldung, Steuer, Gewährleistung). Ab 30 Verkäufen oder 2.000 € im Jahr meldet
  Kleinanzeigen deine Verkäufe außerdem ans Finanzamt.
- **Sicherheit:** Nie Vorkasse an Unbekannte. Bei Deals am besten Abholung mit Barzahlung oder
  „Sicher bezahlen“ von Kleinanzeigen.

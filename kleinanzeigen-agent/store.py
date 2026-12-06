"""SQLite-Speicher für gesehene Anzeigen und laufende Verhandlungen."""
import json
import sqlite3
import time
from pathlib import Path

DB_PFAD = Path(__file__).with_name("agent.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS gesehen (
    ad_id TEXT PRIMARY KEY,
    zeit REAL
);
CREATE TABLE IF NOT EXISTS verhandlung (
    ad_id TEXT PRIMARY KEY,
    url TEXT,
    titel TEXT,
    angebotspreis REAL,
    marktwert REAL,
    schmerzgrenze REAL,
    letztes_gebot REAL,
    status TEXT,          -- offen | deal | angebot_vom_verkaeufer | aufgegeben | verkauft
    verlauf TEXT,         -- JSON-Liste [{von, text, zeit}]
    notiz TEXT,
    erstellt REAL,
    aktualisiert REAL
);
"""


class Store:
    def __init__(self, pfad: Path = DB_PFAD):
        self.db = sqlite3.connect(pfad)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    # --- gesehene Anzeigen ---
    def schon_gesehen(self, ad_id: str) -> bool:
        return self.db.execute("SELECT 1 FROM gesehen WHERE ad_id=?", (ad_id,)).fetchone() is not None

    def markiere_gesehen(self, ad_id: str):
        self.db.execute("INSERT OR IGNORE INTO gesehen VALUES (?, ?)", (ad_id, time.time()))
        self.db.commit()

    # --- Verhandlungen ---
    def neue_verhandlung(self, ad_id, url, titel, preis, marktwert, grenze, gebot, nachricht):
        jetzt = time.time()
        verlauf = [{"von": "ich", "text": nachricht, "zeit": jetzt}]
        self.db.execute(
            "INSERT OR REPLACE INTO verhandlung VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (ad_id, url, titel, preis, marktwert, grenze, gebot, "offen",
             json.dumps(verlauf, ensure_ascii=False), "", jetzt, jetzt),
        )
        self.db.commit()

    def hole(self, ad_id: str):
        r = self.db.execute("SELECT * FROM verhandlung WHERE ad_id=?", (ad_id,)).fetchone()
        return self._dict(r) if r else None

    def offene(self):
        rows = self.db.execute("SELECT * FROM verhandlung WHERE status='offen'").fetchall()
        return [self._dict(r) for r in rows]

    def alle(self):
        rows = self.db.execute("SELECT * FROM verhandlung ORDER BY aktualisiert DESC").fetchall()
        return [self._dict(r) for r in rows]

    def aktualisiere(self, ad_id: str, **felder):
        if "verlauf" in felder:
            felder["verlauf"] = json.dumps(felder["verlauf"], ensure_ascii=False)
        felder["aktualisiert"] = time.time()
        spalten = ", ".join(f"{k}=?" for k in felder)
        self.db.execute(f"UPDATE verhandlung SET {spalten} WHERE ad_id=?", (*felder.values(), ad_id))
        self.db.commit()

    def kontakte_seit(self, sekunden: float) -> int:
        grenze = time.time() - sekunden
        return self.db.execute("SELECT COUNT(*) FROM verhandlung WHERE erstellt>?", (grenze,)).fetchone()[0]

    def zugesagte_summe(self) -> float:
        r = self.db.execute(
            "SELECT COALESCE(SUM(letztes_gebot),0) FROM verhandlung WHERE status='deal'"
        ).fetchone()
        return float(r[0])

    @staticmethod
    def _dict(r):
        d = dict(r)
        d["verlauf"] = json.loads(d["verlauf"] or "[]")
        return d

"""Push-Nachrichten über ntfy (https://ntfy.sh) – App für iOS/Android."""
import urllib.request


def _ascii(t: str) -> str:
    # HTTP-Header vertragen keine Umlaute zuverlässig
    for a, b in {"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss", "€": "EUR"}.items():
        t = t.replace(a, b)
    return t.encode("ascii", "replace").decode()


def push(cfg: dict, titel: str, text: str, link: str | None = None, prio: str = "high"):
    thema = cfg.get("ntfy_thema", "")
    if not thema or "BITTE-AENDERN" in thema:
        print(f"[PUSH – ntfy nicht eingerichtet] {titel}: {text}")
        return
    url = cfg.get("ntfy_server", "https://ntfy.sh").rstrip("/") + "/" + thema
    headers = {
        "Title": _ascii(titel),
        "Priority": prio,
        "Tags": "moneybag",
    }
    if link:
        headers["Click"] = link
    req = urllib.request.Request(url, data=text.encode("utf-8"), headers=headers, method="POST")
    try:
        urllib.request.urlopen(req, timeout=15).read()
    except Exception as e:  # Push darf den Agenten nie stoppen
        print(f"[PUSH fehlgeschlagen] {e} – {titel}: {text}")

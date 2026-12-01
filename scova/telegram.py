"""Avvisi su Telegram tramite un bot (gratis)."""
import json
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.telegram.org/bot{token}/{metodo}"


def _chiama(token, metodo, **params):
    url = API.format(token=token, metodo=metodo)
    dati = urllib.parse.urlencode(params).encode()
    try:
        with urllib.request.urlopen(url, data=dati, timeout=30) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return {"ok": False, "error_code": e.code, "description": e.read().decode("utf-8", "ignore")[:200]}
    except urllib.error.URLError as e:
        return {"ok": False, "description": str(e.reason)}


def trova_chat(token):
    """Trova la chat di chi ha scritto /start al bot (l'ultimo messaggio ricevuto)."""
    r = _chiama(token, "getUpdates", limit=50)
    chat = None
    for u in r.get("result") or []:
        m = u.get("message") or u.get("my_chat_member") or {}
        if (m.get("chat") or {}).get("id"):
            chat = m["chat"]["id"]
    return chat


def invia(token, chat_id, testo):
    """Invia un messaggio (HTML). Spezza i messaggi troppo lunghi."""
    pezzi, attuale = [], ""
    for riga in testo.split("\n"):
        if len(attuale) + len(riga) + 1 > 3800:
            pezzi.append(attuale)
            attuale = ""
        attuale += riga + "\n"
    if attuale.strip():
        pezzi.append(attuale)
    ok = True
    for p in pezzi:
        r = _chiama(token, "sendMessage", chat_id=chat_id, text=p, parse_mode="HTML",
                    disable_web_page_preview="true")
        ok = ok and r.get("ok", False)
    return ok

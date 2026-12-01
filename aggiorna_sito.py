#!/usr/bin/env python3
"""Usato da GitHub ogni 30 minuti: aggiorna le quote e pubblica i file del sito in docs/.
Se c'è il segreto SITE_PASSWORD, tutti i dati pubblicati sono cifrati con quella password."""
import json
import os
import sys

QUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, QUI)

from scova import aggiorna, demo  # noqa: E402

FILE_STATO = {  # file di stato: scaricati dal sito all'inizio, ripubblicati alla fine
    "stato.json": aggiorna.FILE_STATO,
    "sisal.json": aggiorna.FILE_SISAL,
    "bet365.json": aggiorna.FILE_BET365,
}


def _leggi(p):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _scrivi(p, obj):
    with open(p, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))


def main():
    with open(os.path.join(QUI, "config.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    for env, chiave in (("ODDSPAPI_KEY", "api_key"), ("APIFY_TOKEN", "apify_token"),
                        ("TELEGRAM_TOKEN", "telegram_token"), ("TELEGRAM_CHAT_ID", "telegram_chat")):
        if os.environ.get(env, "").strip():
            cfg[chiave] = os.environ[env].strip()
    # segreti salvati nel progetto, cifrati con la chiave OddsPapi (i segreti di GitHub hanno la precedenza)
    p_segreti = os.path.join(QUI, "segreti.cifrati.json")
    if os.path.exists(p_segreti) and os.environ.get("ODDSPAPI_KEY", "").strip():
        from scova import cifra as _c
        try:
            seg = _c.decifra(_leggi(p_segreti), "segreti|" + os.environ["ODDSPAPI_KEY"].strip())
            cfg.setdefault("telegram_token", seg.get("telegram_token", ""))
            if not cfg.get("telegram_chat"):
                cfg["telegram_chat"] = seg.get("telegram_chat", "")
            if not os.environ.get("SITE_PASSWORD", "").strip() and seg.get("site_password"):
                os.environ["SITE_PASSWORD"] = seg["site_password"]
        except ValueError:
            print("segreti.cifrati.json: impossibile decifrarlo (chiave OddsPapi cambiata?)")
    password = os.environ.get("SITE_PASSWORD", "").strip()          # protegge cio' che si vede sul sito
    chiave_stato = ("stato|" + os.environ.get("ODDSPAPI_KEY", "").strip()) if password else ""
    # i file interni (storico, avvisi, cache) usano una chiave fissa: cambiare la password non li azzera
    if password:
        from scova import cifra

    # 1) i file di stato scaricati dal sito possono essere cifrati: li decifro
    for nome, percorso in FILE_STATO.items():
        obj = _leggi(percorso)
        if obj is None:
            continue
        if isinstance(obj, dict) and obj.get("cifrato") == 1:
            try:
                _scrivi(percorso, cifra.decifra(obj, chiave_stato) if password else {})
            except (ValueError, NameError):
                print(f"{nome}: impossibile decifrarlo, riparto da zero per questo file.")
                os.remove(percorso)

    # 2) aggiornamento
    if aggiorna.chiave_valida(cfg):
        risultato = aggiorna.esegui(cfg)
    else:
        print("Nessuna chiave ODDSPAPI_KEY: genero dati di prova.")
        risultato = demo.genera(cfg)

    # 3) pubblicazione (cifrata se c'è la password)
    docs = os.path.join(QUI, "docs")
    os.makedirs(docs, exist_ok=True)
    da_pubblicare = {"dati.json": aggiorna.FILE_ULTIMO, **FILE_STATO}
    for nome, percorso in da_pubblicare.items():
        obj = _leggi(percorso)
        if obj is None:
            continue
        chiave = password if nome == "dati.json" else chiave_stato
        _scrivi(os.path.join(docs, nome), cifra.cifra(obj, chiave) if password else obj)
    print("Sito aggiornato:", risultato["aggiornato"], "(cifrato)" if password else "(non cifrato)")


if __name__ == "__main__":
    main()

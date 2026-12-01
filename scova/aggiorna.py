"""Un ciclo completo: scarica partite e quote, analizza, salva dati/ultimo.json."""
import datetime as dt
import json
import os
import time

from . import analisi
from .oddspapi import OddsPapi, ErroreAPI, trova_tornei
from . import apify_bet365

CARTELLA_DATI = os.path.join(os.path.dirname(os.path.dirname(__file__)), "dati")
FILE_ULTIMO = os.path.join(CARTELLA_DATI, "ultimo.json")
FILE_CATALOGO = os.path.join(CARTELLA_DATI, "catalogo_mercati.json")
FILE_SCONOSCIUTI = os.path.join(CARTELLA_DATI, "mercati_non_riconosciuti.txt")


def chiave_valida(cfg):
    k = (cfg.get("api_key") or "").strip()
    return bool(k) and not k.startswith("INCOLLA")


def _salva(percorso, dati):
    os.makedirs(CARTELLA_DATI, exist_ok=True)
    tmp = percorso + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dati, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, percorso)


def leggi_ultimo():
    try:
        with open(FILE_ULTIMO, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def catalogo_mercati(api, log):
    """Catalogo dei mercati, tenuto in cache per 30 giorni (cambia raramente)."""
    if os.path.exists(FILE_CATALOGO) and time.time() - os.path.getmtime(FILE_CATALOGO) < 30 * 86400:
        with open(FILE_CATALOGO, encoding="utf-8") as f:
            return json.load(f)
    log("Scarico il catalogo dei mercati...")
    catalogo = {}
    for m in api.mercati():
        esiti = {}
        for o in m.get("outcomes") or []:
            esiti[str(o.get("outcomeId"))] = o.get("outcomeName")
        catalogo[str(m.get("marketId"))] = {
            "nome": m.get("marketName") or "",
            "handicap": m.get("handicap"),
            "tipo": m.get("marketType"),
            "periodo": m.get("period"),
            "giocatore": bool(m.get("playerProp")),
            "esiti": esiti,
        }
    _salva(FILE_CATALOGO, catalogo)
    return catalogo


FILE_SQUADRE = os.path.join(CARTELLA_DATI, "squadre.json")
FILE_BET365 = os.path.join(CARTELLA_DATI, "bet365.json")


def _leggi_json(percorso, default):
    try:
        with open(percorso, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def nomi_squadre(api, ids_servono, log):
    """Nomi delle squadre (id -> nome). Riscaricati solo se ne manca qualcuno, max 1 volta al giorno."""
    squadre = _leggi_json(FILE_SQUADRE, {})
    oggi = dt.date.today().isoformat()
    mancano = [i for i in ids_servono if i is not None and str(i) not in squadre]
    if not squadre or (mancano and squadre.get("_aggiornato") != oggi):
        log(f"Scarico i nomi delle squadre ({len(mancano)} mancanti)...")
        tutte = api.get("participants", sportId=10) or {}
        if isinstance(tutte, dict) and tutte:
            squadre = {str(k): v for k, v in tutte.items()}
            squadre["_aggiornato"] = oggi
            _salva(FILE_SQUADRE, squadre)
    return squadre


def esegui(cfg, log=print):
    inizio = time.time()
    api = OddsPapi(cfg["api_key"], cfg.get("pausa_tra_richieste_secondi", 1.0), log)
    precedente = leggi_ultimo()
    errori = []

    mese = dt.date.today().strftime("%Y-%m")
    usate = (precedente or {}).get("richieste_mese", 0) if (precedente or {}).get("mese") == mese else 0
    limite = int(cfg.get("limite_richieste_mese", 240))

    def budget_ok(servono=1):
        return usate + api.richieste + servono <= limite

    rif_book = cfg.get("riferimento", "sisal.it")
    comps = [c for c in cfg["competizioni"] if c.get("attiva", True) and c.get("id")]
    per_id = {int(c["id"]): c for c in comps}

    ora_utc = dt.datetime.now(dt.timezone.utc)
    adesso = ora_utc.strftime("%Y-%m-%dT%H:%M:%S")
    entro_lista = (ora_utc + dt.timedelta(hours=cfg.get("finestra_ore", 72))).strftime("%Y-%m-%dT%H:%M:%S")

    # ---- Sisal: 1 richiesta per le prime 5 competizioni (limite OddsPapi) ----
    catalogo = catalogo_mercati(api, log) if budget_ok(2) else (_leggi_json(FILE_CATALOGO, {}))
    con_bet365 = [i for i, c in per_id.items() if c.get("apify") and c.get("apify") != "cerca"]
    senza = [i for i in per_id if i not in con_bet365]
    ordine = con_bet365 + senza
    principali, extra = ordine[:5], ordine[5:]
    # riserva: richieste che servono alle competizioni principali per il resto del mese
    giorni_rimasti = (dt.date(ora_utc.year + (ora_utc.month == 12), ora_utc.month % 12 + 1, 1) - ora_utc.date()).days
    riserva = giorni_rimasti * int(cfg.get("giri_al_giorno", 6)) + 5
    elenco = []

    def scarica(ids_tornei, chi):
        try:
            r = api.get("odds-by-tournaments", bookmaker=rif_book,
                        tournamentIds=",".join(str(i) for i in ids_tornei)) or []
            return r.get("data", []) if isinstance(r, dict) else r
        except ErroreAPI as e:
            errori.append(f"Sisal ({chi}): {e}")
            return []

    if budget_ok():
        elenco += scarica(principali, "competizioni principali")
    else:
        errori.insert(0, f"Limite di {limite} richieste OddsPapi del mese raggiunto: "
                         "le quote Sisal ripartono il mese prossimo.")
    # competizioni extra (es. Coppa Italia): calendario ogni 3 giorni, quote solo se c'è una partita vicina
    cal_extra = (precedente or {}).get("calendario_extra") or {}
    for tid in extra:
        info = cal_extra.get(str(tid)) or {}
        try:
            eta_giorni = (ora_utc.date() - dt.date.fromisoformat(info.get("aggiornato", "1970-01-01"))).days
        except ValueError:
            eta_giorni = 999
        if eta_giorni >= 3 and limite - usate - api.richieste > riserva:
            oggi_d = dt.date.today()
            try:
                fx = api.partite(tid, oggi_d.isoformat(), (oggi_d + dt.timedelta(days=10)).isoformat())
                info = {"aggiornato": oggi_d.isoformat(), "inizi": sorted(str(f.get("startTime", "")) for f in fx)}
                cal_extra[str(tid)] = info
            except ErroreAPI as e:
                errori.append(f"{per_id[tid]['nome']}: {e}")
        vicina = any(adesso < t <= entro_lista for t in info.get("inizi", []))
        if vicina:
            if limite - usate - api.richieste > riserva:
                elenco += scarica([tid], per_id[tid]["nome"])
            else:
                errori.append(f"{per_id[tid]['nome']}: saltata per non superare il limite gratuito di OddsPapi.")
    future = [f for f in elenco if adesso < str(f.get("startTime", "")) <= entro_lista]
    ids = {f.get("participant1Id") for f in future} | {f.get("participant2Id") for f in future}
    squadre = nomi_squadre(api, ids, log) if future and budget_ok() else _leggi_json(FILE_SQUADRE, {})

    partite, righe, sconosciuti = {}, [], set()
    for f in future:
        fid = str(f["fixtureId"])
        comp = per_id.get(int(f.get("tournamentId", 0)), {})
        partite[fid] = {
            "id": fid,
            "nome": f"{squadre.get(str(f.get('participant1Id')), '?')} - {squadre.get(str(f.get('participant2Id')), '?')}",
            "competizione": comp.get("nome", ""),
            "inizio": f.get("startTime", ""),
            "apify": comp.get("apify"),
        }
        righe.extend(analisi.estrai_righe(partite[fid], f, catalogo, sconosciuti))
    log(f"Sisal: {len(partite)} partite nelle prossime {cfg.get('finestra_ore', 72)} ore")

    # ---- bet365 tramite Apify (1 volta entro 24 ore, 2a vicino al via se il credito lo permette) ----
    cache365 = _leggi_json(FILE_BET365, {})          # fixture -> {"quando": iso, "righe": [...]}
    cache365 = {k: v for k, v in cache365.items() if k in partite}
    token_apify = (cfg.get("apify_token") or "").strip()
    prec_ap = (precedente or {}).get("apify") or {}
    spesa = prec_ap.get("spesa_usd", 0.0) if prec_ap.get("mese") == mese else 0.0
    limite_ap = float(cfg.get("limite_spesa_apify_usd", 4.5))
    cal365 = prec_ap.get("calendari") or {}
    giorno = ora_utc.day
    giorni_mese = 31 if ora_utc.month in (1, 3, 5, 7, 8, 10, 12) else 30 if ora_utc.month != 2 else 28
    scaricate = 0
    if token_apify:
        prima_ore = cfg.get("bet365_prima_lettura_ore", 24)
        seconda_ore = cfg.get("bet365_seconda_lettura_ore", 3)
        for fid, p in sorted(partite.items(), key=lambda x: x[1]["inizio"]):
            slug = p.get("apify")
            if not slug:
                continue
            ore_al_via = (dt.datetime.fromisoformat(p["inizio"].replace("Z", "+00:00")) - ora_utc).total_seconds() / 3600
            gia = cache365.get(fid)
            if ore_al_via > prima_ore:
                continue
            if gia:
                eta = (ora_utc - dt.datetime.fromisoformat(gia["quando"].replace("Z", "+00:00"))).total_seconds() / 3600
                ritmo_ok = spesa < limite_ap * giorno / giorni_mese * 0.9
                if not (ore_al_via <= seconda_ore and eta > 4 and ritmo_ok):
                    continue
            try:
                if slug == "cerca":
                    if spesa + apify_bet365.COSTO_ELENCO + apify_bet365.COSTO_PARTITA > limite_ap:
                        break
                    trovate = apify_bet365.cerca(token_apify, p)
                    spesa += apify_bet365.COSTO_ELENCO
                    m = apify_bet365.abbina(trovate, p)
                    if m is None:
                        log(f"  bet365: non trovata {p['nome']}")
                        continue
                    partite365 = None
                else:
                    cal = cal365.get(slug) or {}
                    partite365 = cal.get("partite") or []
                    m = apify_bet365.abbina(partite365, p)
                if m is None:
                    if spesa + apify_bet365.COSTO_ELENCO > limite_ap:
                        break
                    if cal.get("aggiornato", "")[:13] == ora_utc.strftime("%Y-%m-%dT%H"):
                        continue  # già riscaricato in questo giro
                    partite365 = apify_bet365.elenco_partite(token_apify, slug)
                    spesa += apify_bet365.COSTO_ELENCO
                    cal365[slug] = {"aggiornato": ora_utc.strftime("%Y-%m-%dT%H:%M:%SZ"), "partite": partite365}
                    m = apify_bet365.abbina(partite365, p)
                    if m is None:
                        continue
                if spesa + apify_bet365.COSTO_PARTITA > limite_ap:
                    errori.insert(0, f"Credito Apify del mese quasi finito (${spesa:.2f} su ${limite_ap:.2f}): "
                                     "bet365 riparte il mese prossimo.")
                    break
                nuove = apify_bet365.righe_partita(token_apify, m["match_id"], fid)
                spesa += apify_bet365.COSTO_PARTITA
                scaricate += 1
                cache365[fid] = {"quando": ora_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                 "righe": [[r["giocatore_raw"], r["mercato"], r["linea"], r["quota"]] for r in nuove]}
            except apify_bet365.ErroreApify as e:
                errori.append(f"bet365: {e}")
                break
        log(f"bet365 (Apify): {scaricate} partite scaricate ora, {len(cache365)} in memoria, spesa del mese ${spesa:.2f}")
    for fid, c in cache365.items():
        for g, mercato, linea, quota in c["righe"]:
            righe.append({"fixture": fid, "giocatore_raw": g, "mercato": mercato, "linea": linea,
                          "lato": "over", "book": "bet365.it", "quota": quota, "link": None,
                          "aggiornata": c["quando"], "inattiva": False})
    _salva(FILE_BET365, cache365)
    apify_stato = {"mese": mese, "spesa_usd": round(spesa, 3), "limite_usd": limite_ap,
                   "calendari": cal365, "attivo": bool(token_apify)}

    if sconosciuti:
        with open(FILE_SCONOSCIUTI, "w", encoding="utf-8") as fh:
            fh.write("\n".join(sorted(sconosciuti)))

    opp, arb = analisi.analizza(righe, partite, cfg, precedente)
    rif = [r for r in getattr(analisi.analizza, "riferimento", []) if r["lato"] == "over"]
    b365_quando = {fid: c["quando"] for fid, c in cache365.items()}
    for r in rif:
        r["bet365_letto"] = b365_quando.get(r["id"].split("|")[0])
    copertura = {}
    for r in righe:
        c = copertura.setdefault(r["book"], {m: 0 for m in analisi.NOMI_MERCATO})
        c[r["mercato"]] += 1

    risultato = {
        "demo": False,
        "aggiornato": dt.datetime.now().isoformat(timespec="seconds"),
        "aggiornato_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "prossimo_tra_minuti": cfg.get("intervallo_minuti", 180),
        "durata_secondi": round(time.time() - inizio, 1),
        "richieste_api": api.richieste,
        "mese": mese,
        "richieste_mese": usate + api.richieste,
        "limite_richieste_mese": limite,
        "partite_analizzate": len(partite),
        "partite_con_bet365": len(cache365),
        "competizioni": [c["nome"] for c in comps],
        "partite": sorted(partite.values(), key=lambda p: p["inizio"]),
        "quote_lette": len(righe),
        "copertura_bookmaker": copertura,
        "apify": apify_stato,
        "calendario_extra": cal_extra,
        "riferimento": rif,
        "opportunita": [],
        "arbitraggi": [],
        "errori": errori[:20],
    }
    _salva(FILE_ULTIMO, risultato)
    log(f"Fatto: {len(partite)} partite, {len(righe)} quote, {len(rif)} confronti con Sisal, "
        f"{api.richieste} richieste OddsPapi (mese: {usate + api.richieste}/{limite}).")
    return risultato

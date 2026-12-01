"""Un ciclo completo: scarica partite e quote, analizza, salva dati/ultimo.json."""
import datetime as dt
import json
import os
import time

from . import analisi
from .oddspapi import OddsPapi, ErroreAPI, trova_tornei
from . import apify_bet365, telegram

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
FILE_SISAL = os.path.join(CARTELLA_DATI, "sisal.json")
FILE_STATO = os.path.join(CARTELLA_DATI, "stato.json")
SITO = "https://frafazi08-arch.github.io/ScopaQuote/"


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



def _iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def _da_iso(x):
    try:
        return dt.datetime.fromisoformat(str(x).replace("Z", "+00:00"))
    except ValueError:
        return None


def _ore(a, b):
    return (a - b).total_seconds() / 3600


def esegui(cfg, log=print):
    inizio = time.time()
    ora = dt.datetime.now(dt.timezone.utc)
    ora_it = ora + dt.timedelta(hours=1)
    stato = _leggi_json(FILE_STATO, {})
    errori = []

    # =================== SISAL (OddsPapi) ===================
    api = OddsPapi(cfg["api_key"], cfg.get("pausa_tra_richieste_secondi", 1.0), log)
    mese = ora.strftime("%Y-%m")
    ss = stato.get("sisal") or {}
    usate = ss.get("richieste_mese", 0) if ss.get("mese") == mese else 0
    limite = int(cfg.get("limite_richieste_mese", 240))
    giorni_mese = (dt.date(ora.year + (ora.month == 12), ora.month % 12 + 1, 1) - dt.date(ora.year, ora.month, 1)).days
    frazione = (ora.day - 1 + ora.hour / 24) / giorni_mese
    consentite = limite * frazione + 4          # ritmo uniforme sul mese, con un piccolo anticipo
    cache_sisal = _leggi_json(FILE_SISAL, {})
    ultima = _da_iso(cache_sisal.get("quando", "")) if cache_sisal else None
    eta_sisal = _ore(ora, ultima) if ultima else 999
    notte = 1 <= ora_it.hour < 7
    leggi_sisal = (not cache_sisal.get("righe") and usate < limite) or (
        not notte and eta_sisal >= cfg.get("sisal_min_ore", 1.0) and usate + 1 <= consentite)

    rif_book = cfg.get("riferimento", "sisal.it")
    comps = [c for c in cfg["competizioni"] if c.get("attiva", True) and c.get("id")]
    per_id = {int(c["id"]): c for c in comps}
    entro = _iso(ora + dt.timedelta(hours=cfg.get("finestra_ore", 72)))
    adesso = _iso(ora)

    if leggi_sisal:
        catalogo = catalogo_mercati(api, log)
        normali = [i for i, c in per_id.items() if c.get("apify") and c.get("apify") != "cerca"]
        extra = [i for i in per_id if i not in normali]
        principali, extra = (normali + extra)[:5], (normali + extra)[5:]

        def scarica(ids_tornei, chi):
            try:
                r = api.get("odds-by-tournaments", bookmaker=rif_book,
                            tournamentIds=",".join(str(i) for i in ids_tornei)) or []
                return r.get("data", []) if isinstance(r, dict) else r
            except ErroreAPI as e:
                errori.append(f"Sisal ({chi}): {e}")
                return []

        elenco = scarica(principali, "competizioni principali")
        cal_extra = stato.get("cal_extra") or {}
        for tid in extra:
            info = cal_extra.get(str(tid)) or {}
            vecchio = (ora.date() - (dt.date.fromisoformat(info["giorno"]) if info.get("giorno") else dt.date(1970, 1, 1))).days >= 3
            if vecchio:
                try:
                    fx = api.partite(tid, ora.date().isoformat(), (ora.date() + dt.timedelta(days=10)).isoformat())
                    info = {"giorno": ora.date().isoformat(), "inizi": sorted(str(f.get("startTime", "")) for f in fx)}
                    cal_extra[str(tid)] = info
                except ErroreAPI as e:
                    errori.append(f"{per_id[tid]['nome']}: {e}")
            if any(adesso < t <= entro for t in info.get("inizi", [])):
                elenco += scarica([tid], per_id[tid]["nome"])
        stato["cal_extra"] = cal_extra

        future = [f for f in elenco if adesso < str(f.get("startTime", "")) <= entro]
        ids = {f.get("participant1Id") for f in future} | {f.get("participant2Id") for f in future}
        squadre = nomi_squadre(api, ids, log) if future else _leggi_json(FILE_SQUADRE, {})
        partite_s, righe_s, sconosciuti = {}, [], set()
        for f in future:
            fid = str(f["fixtureId"])
            comp = per_id.get(int(f.get("tournamentId", 0)), {})
            partite_s[fid] = {
                "id": fid,
                "nome": f"{squadre.get(str(f.get('participant1Id')), '?')} - {squadre.get(str(f.get('participant2Id')), '?')}",
                "competizione": comp.get("nome", ""), "inizio": f.get("startTime", ""), "apify": comp.get("apify")}
            for r in analisi.estrai_righe(partite_s[fid], f, catalogo, sconosciuti):
                righe_s.append([fid, r["giocatore_raw"], r["mercato"], r["linea"], r["lato"], r["quota"]])
        if sconosciuti:
            with open(FILE_SCONOSCIUTI, "w", encoding="utf-8") as fh:
                fh.write("\n".join(sorted(sconosciuti)))
        if elenco or not cache_sisal:
            cache_sisal = {"quando": _iso(ora), "partite": partite_s, "righe": righe_s}
            _salva(FILE_SISAL, cache_sisal)
        usate += api.richieste
        log(f"Sisal letto: {len(partite_s)} partite, {len(righe_s)} quote ({api.richieste} richieste, mese {usate}/{limite})")
    else:
        log(f"Sisal: uso le quote di {eta_sisal:.1f} ore fa (mese {usate}/{limite}, consentite ora {consentite:.0f})")
    stato["sisal"] = {"mese": mese, "richieste_mese": usate, "quando": cache_sisal.get("quando")}

    partite = {k: v for k, v in (cache_sisal.get("partite") or {}).items() if v["inizio"] > adesso}
    righe = [{"fixture": fid, "giocatore_raw": g, "mercato": m, "linea": l, "lato": lt, "book": rif_book,
              "quota": q, "link": None, "aggiornata": cache_sisal.get("quando"), "inattiva": False}
             for fid, g, m, l, lt, q in (cache_sisal.get("righe") or []) if fid in partite]
    con_sisal = {r["fixture"] for r in righe}

    # =================== bet365 (Apify) ===================
    cache365 = {k: v for k, v in _leggi_json(FILE_BET365, {}).items() if k in partite}
    token_apify = (cfg.get("apify_token") or "").strip()
    sa = stato.get("apify") or {}
    calendari = sa.get("calendari") or {}
    interessanti = set(stato.get("partite_interessanti") or [])
    lette_ora = set()
    spesa_run = 0.0
    if token_apify:
        uso = apify_bet365.uso_credito(token_apify)
        credito = float(cfg.get("credito_apify_usd", 5.0))
        riserva = float(cfg.get("riserva_apify_usd", 0.4))
        if uso:
            usato, c0, c1 = uso
            # Apify aggiorna il conteggio con qualche minuto di ritardo: uso anche quanto ho speso io
            if sa.get("fine_ciclo") == c1:
                usato = max(usato, float(sa.get("usato_usd") or 0))
            t0, t1 = _da_iso(c0), _da_iso(c1)
            fr = max(0.0, min(1.0, _ore(ora, t0) / max(1, _ore(t1, t0)))) if t0 and t1 else frazione
            budget = min((credito - riserva) * fr + 0.6, credito - riserva) - usato
        else:
            usato, budget = None, 0.0
            errori.append("bet365: impossibile leggere il credito Apify")
        # coda delle letture, in ordine di priorità
        coda = []
        for fid, p in partite.items():
            if not p.get("apify") or fid not in con_sisal:
                continue
            al_via = _ore(_da_iso(p["inizio"]), ora)
            letta = _da_iso(cache365[fid]["quando"]) if fid in cache365 else None
            if letta is None:
                coda.append((0, al_via, fid))                        # mai letta: subito
                continue
            eta = _ore(ora, letta)
            if fid in interessanti:
                intervallo = 1.5 if al_via <= 24 else 3.0            # cerco le correzioni
            else:
                intervallo = 3.0 if al_via <= 6 else 8.0
            if eta >= intervallo:
                coda.append((1 if fid in interessanti else 2, -eta, fid))
        coda.sort()
        for _, _, fid in coda:
            p = partite[fid]
            costo = apify_bet365.COSTO_PARTITA + (apify_bet365.COSTO_ELENCO if p["apify"] == "cerca" else 0)
            if spesa_run + costo > budget:
                break
            try:
                if p["apify"] == "cerca":
                    trovate = apify_bet365.cerca(token_apify, p)
                    spesa_run += apify_bet365.COSTO_ELENCO
                    m = apify_bet365.abbina(trovate, p)
                else:
                    cal = calendari.get(p["apify"]) or {}
                    m = apify_bet365.abbina(cal.get("partite") or [], p)
                    agg = _da_iso(cal.get("aggiornato", "")) if cal else None
                    if m is None and (agg is None or _ore(ora, agg) >= 6) and spesa_run + costo + apify_bet365.COSTO_ELENCO <= budget:
                        lista = apify_bet365.elenco_partite(token_apify, p["apify"])
                        spesa_run += apify_bet365.COSTO_ELENCO
                        calendari[p["apify"]] = {"aggiornato": _iso(ora), "partite": lista}
                        m = apify_bet365.abbina(lista, p)
                if m is None:
                    continue
                nuove = apify_bet365.righe_partita(token_apify, m["match_id"], fid)
                spesa_run += apify_bet365.COSTO_PARTITA
                cache365[fid] = {"quando": _iso(ora),
                                 "righe": [[r["giocatore_raw"], r["mercato"], r["linea"], r["quota"]] for r in nuove]}
                lette_ora.add(fid)
            except apify_bet365.ErroreApify as e:
                errori.append(f"bet365: {e}")
                break
        stato["apify"] = {"calendari": calendari, "usato_usd": round((usato or 0) + spesa_run, 3),
                          "credito_usd": credito, "fine_ciclo": uso[2] if uso else None}
        log(f"bet365: lette {len(lette_ora)} partite ora (coda {len(coda)}), "
            f"credito usato ${(usato or 0) + spesa_run:.2f} su ${credito:.2f}")
    _salva(FILE_BET365, cache365)
    for fid, c in cache365.items():
        for g, mercato, linea, quota in c["righe"]:
            righe.append({"fixture": fid, "giocatore_raw": g, "mercato": mercato, "linea": linea,
                          "lato": "over", "book": "bet365.it", "quota": quota, "link": None,
                          "aggiornata": c["quando"], "inattiva": False})

    # =================== confronto, storico, avvisi ===================
    analisi.analizza(righe, partite, cfg)
    rif = [r for r in getattr(analisi.analizza, "riferimento", []) if r["lato"] == "over"]
    storico = {k: v for k, v in (stato.get("storico") or {}).items() if k.split("|")[0] in partite}
    rapporto_min = float(cfg.get("avviso_rapporto_min", 2.0))
    sisal_max = float(cfg.get("avviso_sisal_max", 8.0))
    nuove, correzioni = [], []
    interessanti = set()
    for r in rif:
        q = next((q for b, q in r["altri"] if b == "bet365.it"), None)
        fid = r["id"].split("|")[0]
        if q is None:
            continue
        r["bet365_letto"] = cache365.get(fid, {}).get("quando")
        st = storico.get(r["id"])
        if st is None:
            st = storico[r["id"]] = {"q0": q, "t0": _iso(ora), "q": q}
        elif fid in lette_ora:
            st["q"] = q
        rapporto = q / r["quota_rif"]
        r["bet365"] = q
        r["b365_prima"], r["b365_vista"] = st["q0"], st["t0"]
        r["b365_notifica"] = st.get("n")
        if rapporto >= rapporto_min and r["quota_rif"] <= sisal_max:
            interessanti.add(fid)
        if rapporto >= rapporto_min and r["quota_rif"] <= sisal_max and "n" not in st:
            st["n"], st["nt"], st["c"] = q, _iso(ora), 0
            nuove.append(r)
        elif "n" in st and fid in lette_ora:
            livello = 2 if q <= max(r["quota_rif"] * 1.15, st["n"] * 0.5) else 1 if q <= st["n"] * 0.7 else 0
            if livello > st.get("c", 0):
                st["c"] = livello
                correzioni.append((r, st["n"], livello))
    stato["storico"] = storico
    stato["partite_interessanti"] = sorted(interessanti)

    # =================== Telegram ===================
    tg_token = (cfg.get("telegram_token") or "").strip()
    tg_chat = (cfg.get("telegram_chat") or stato.get("telegram_chat") or "")
    if tg_token and not tg_chat:
        tg_chat = telegram.trova_chat(tg_token) or ""
        if tg_chat:
            stato["telegram_chat"] = tg_chat
        else:
            errori.append("Telegram: scrivi /start al tuo bot per ricevere gli avvisi.")
    if tg_token and tg_chat:
        def riga_partita(p):
            t = _da_iso(p["inizio"]) + dt.timedelta(hours=1)
            return f"<b>{p['nome']}</b> · {p['competizione']} · {t.strftime('%d/%m %H:%M')}"
        if not stato.get("telegram_attivo"):
            telegram.invia(tg_token, tg_chat,
                           f"✅ <b>ScopaQuote collegato!</b>\nTi avviso quando bet365 paga almeno {rapporto_min:g} volte Sisal "
                           f"(con Sisal fino a {sisal_max:g}) e quando bet365 corregge.\n"
                           f"Ora ci sono già {len(nuove)} occasioni sul sito: {SITO}")
            stato["telegram_attivo"] = True
        else:
            per_p = {}
            for r in nuove:
                per_p.setdefault(r["id"].split("|")[0], []).append(r)
            for fid, lista in per_p.items():
                lista.sort(key=lambda r: -r["bet365"] / r["quota_rif"])
                righe_m = [f"🔥 <b>Nuove occasioni</b>\n{riga_partita(partite[fid])}"]
                for r in lista[:12]:
                    righe_m.append(f"• {r['giocatore']} – {r['descrizione']}: bet365 <b>{r['bet365']:.2f}</b> · Sisal {r['quota_rif']:.2f} "
                                   f"(x{r['bet365'] / r['quota_rif']:.1f})")
                if len(lista) > 12:
                    righe_m.append(f"…e altre {len(lista) - 12} sul sito")
                righe_m.append(SITO)
                telegram.invia(tg_token, tg_chat, "\n".join(righe_m))
            per_p = {}
            for r, n, liv in correzioni:
                per_p.setdefault(r["id"].split("|")[0], []).append((r, n, liv))
            for fid, lista in per_p.items():
                righe_m = [f"📉 <b>bet365 ha corretto</b>\n{riga_partita(partite[fid])}"]
                for r, n, liv in lista[:12]:
                    righe_m.append(f"• {r['giocatore']} – {r['descrizione']}: {n:.2f} → <b>{r['bet365']:.2f}</b> "
                                   f"({(r['bet365'] / n - 1) * 100:.0f}%) · Sisal {r['quota_rif']:.2f}"
                                   + (" ✅ allineata a Sisal" if liv == 2 else ""))
                righe_m.append("Se l'hai giocata, guarda il cash out sull'app.")
                telegram.invia(tg_token, tg_chat, "\n".join(righe_m))
    log(f"Avvisi: {len(nuove)} nuove occasioni, {len(correzioni)} correzioni")
    _salva(FILE_STATO, stato)

    risultato = {
        "demo": False,
        "aggiornato": dt.datetime.now().isoformat(timespec="seconds"),
        "aggiornato_utc": _iso(ora),
        "sisal_letto": cache_sisal.get("quando"),
        "richieste_mese": usate, "limite_richieste_mese": limite, "mese": mese,
        "apify": {k: v for k, v in (stato.get("apify") or {}).items() if k != "calendari"},
        "partite_analizzate": len(partite),
        "partite_con_bet365": len(cache365),
        "competizioni": [c["nome"] for c in comps],
        "partite": sorted(({**p, "bet365_letto": cache365.get(fid, {}).get("quando"), "sisal": fid in con_sisal}
                           for fid, p in partite.items()), key=lambda p: p["inizio"]),
        "avviso": {"rapporto_min": rapporto_min, "sisal_max": sisal_max, "telegram": bool(tg_token and tg_chat)},
        "riferimento": rif,
        "opportunita": [], "arbitraggi": [],
        "errori": errori[:20],
        "durata_secondi": round(time.time() - inizio, 1),
    }
    _salva(FILE_ULTIMO, risultato)
    log(f"Fatto: {len(partite)} partite, {len(cache365)} con bet365, {len(rif)} confronti.")
    return risultato

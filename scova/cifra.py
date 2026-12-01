"""Cifratura dei dati pubblicati sul sito (AES-GCM, chiave dalla password con PBKDF2).
La pagina li decifra nel browser con la stessa password (WebCrypto)."""
import base64
import gzip
import json
import os

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

ITERAZIONI = 150_000


def _chiave(password, sale):
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=sale, iterations=ITERAZIONI)
    return kdf.derive(password.encode("utf-8"))


def cifra(dati, password):
    """dati (oggetto JSON) -> busta cifrata (dict). Comprime prima di cifrare."""
    grezzi = gzip.compress(json.dumps(dati, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 6)
    sale, iv = os.urandom(16), os.urandom(12)
    ct = AESGCM(_chiave(password, sale)).encrypt(iv, grezzi, None)
    b = lambda x: base64.b64encode(x).decode()
    return {"cifrato": 1, "iter": ITERAZIONI, "sale": b(sale), "iv": b(iv), "dati": b(ct)}


def decifra(busta, password):
    """Busta cifrata -> oggetto JSON. Solleva ValueError se la password è sbagliata."""
    d = lambda x: base64.b64decode(x)
    try:
        chiaro = AESGCM(_chiave(password, d(busta["sale"]))).decrypt(d(busta["iv"]), d(busta["dati"]), None)
    except Exception as e:  # password sbagliata o dati rovinati
        raise ValueError("password errata") from e
    return json.loads(gzip.decompress(chiaro).decode("utf-8"))


def e_cifrato(obj):
    return isinstance(obj, dict) and obj.get("cifrato") == 1

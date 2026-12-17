#!/usr/bin/env python3
"""Respaldo de ESPN para TipsterAnalyze (≥ 1.9.75).

Copia los scoreboards que pide la app (29 ligas, de ayer a +3 días en
hora de CDMX) a <salida>/v1/{sport}/{liga}/{YYYYMMDD}.json.gz. El gzip
lleva en su cabecera (MTIME) la hora de la descarga: la app la usa para
decir qué tan viejo es el dato. Si ESPN falla para una liga/día, se
CONSERVA el archivo anterior (nunca se borra un dato bueno por un
fallo). Archivos de fechas fuera de la ventana se borran.

Uso: python3 tools/espejo_espn.py <carpeta_salida>
Solo biblioteca estándar.
"""
import gzip, os, sys, time, urllib.request, concurrent.futures
from datetime import datetime, timedelta, timezone

LEAGUES = [
    ("soccer", c) for c in [
        "eng.1", "esp.1", "ita.1", "ger.1", "fra.1", "por.1", "ned.1", "usa.1",
        "den.1", "sco.1", "gre.1", "sui.1", "tur.1", "ksa.1", "bel.1", "bra.1",
        "eng.2", "mex.1", "mex.2", "mex.w.1", "uefa.champions", "uefa.europa",
        "uefa.nations", "caf.nations", "esp.copa_del_rey", "ger.dfb_pokal",
        "ita.coppa_italia"]
] + [("basketball", "nba"), ("football", "nfl")]

HOSTS = ["site.api.espn.com", "site.web.api.espn.com"]
UA = ("Mozilla/5.0 (Linux; Android 14; Mobile) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36")
CDMX = timezone(timedelta(hours=-6))


def fetch(sport, code, day):
    last = None
    for host in HOSTS:
        url = f"https://{host}/apis/site/v2/sports/{sport}/{code}/scoreboard?dates={day}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=20) as r:
                body = r.read()
            if body[:1] in (b"{", b"["):
                return body
            last = "respuesta no JSON"
        except Exception as e:  # noqa: BLE001
            last = str(e)
    raise RuntimeError(last)


def main():
    out = sys.argv[1]
    today = datetime.now(CDMX).date()
    days = [(today + timedelta(days=d)).strftime("%Y%m%d") for d in range(-1, 4)]
    jobs = [(s, c, d) for (s, c) in LEAGUES for d in days]
    now = int(time.time())
    ok = fail = 0

    def run(job):
        s, c, d = job
        return job, fetch(s, c, d)

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        futs = [ex.submit(run, j) for j in jobs]
        for f in concurrent.futures.as_completed(futs):
            try:
                (s, c, d), body = f.result()
            except Exception as e:  # noqa: BLE001
                fail += 1
                print("FALLO", e)
                continue
            path = os.path.join(out, "v1", s, c, f"{d}.json.gz")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(gzip.compress(body, compresslevel=9, mtime=now))
            ok += 1

    # Limpieza: fechas fuera de la ventana.
    keep = set(days)
    for root, _, files in os.walk(os.path.join(out, "v1")):
        for name in files:
            if name.endswith(".json.gz") and name[:8] not in keep:
                os.remove(os.path.join(root, name))
    print(f"Espejo: {ok} copiados, {fail} fallidos ({len(jobs)} en total)")
    # Falla el job solo si ESPN no respondió NADA (los datos previos se conservan).
    sys.exit(0 if ok > 0 else 1)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Respaldo de ESPN para TipsterAnalyze (≥ 1.9.75).

Copia los scoreboards que pide la app (35 ligas desde la 1.9.86, de ayer a +3 días en
hora de CDMX) a <salida>/v1/{sport}/{liga}/{YYYYMMDD}.json.gz. El gzip
lleva en su cabecera (MTIME) la hora de la descarga: la app la usa para
decir qué tan viejo es el dato. Si ESPN falla para una liga/día, se
CONSERVA el archivo anterior (nunca se borra un dato bueno por un
fallo). Archivos de fechas fuera de la ventana se borran.

Uso: python3 tools/espejo_espn.py <carpeta_salida>
Solo biblioteca estándar.
"""
import gzip, json, os, sys, time, urllib.request, concurrent.futures
from datetime import datetime, timedelta, timezone

LEAGUES = [
    ("soccer", c) for c in [
        "eng.1", "esp.1", "ita.1", "ger.1", "fra.1", "por.1", "ned.1", "usa.1",
        "den.1", "sco.1", "gre.1", "sui.1", "tur.1", "ksa.1", "bel.1", "bra.1",
        "eng.2", "mex.1", "mex.2", "mex.w.1", "uefa.champions", "uefa.europa",
        "uefa.nations", "caf.nations", "esp.copa_del_rey", "ger.dfb_pokal",
        "ita.coppa_italia",
        "esp.2", "ita.2", "ger.2", "fra.2", "arg.1", "aus.1"]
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


def amer(v):
    """"+135" / "-320" / "EVEN" / 135 → int americano, o None."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        v = int(v)
        return v if abs(v) >= 100 else None
    t = str(v).strip().upper()
    if t in ("EVEN", "EV", "PK"):
        return 100
    try:
        n = int(float(t.replace("+", "")))
    except ValueError:
        return None
    return n if abs(n) >= 100 else None


def side(o, mkt, s):
    x = ((o.get(mkt) or {}).get(s) or {})
    return amer((x.get("close") or {}).get("odds")) or amer((x.get("open") or {}).get("odds"))


def odds_of(ev):
    """Momios (DraftKings vía ESPN) del evento: ML local/empate/visita y total."""
    comp = (ev.get("competitions") or [{}])[0]
    arr = comp.get("odds") or []
    if not arr:
        return None
    o = arr[0] or {}
    h = side(o, "moneyline", "home") or amer((o.get("homeTeamOdds") or {}).get("moneyLine"))
    a = side(o, "moneyline", "away") or amer((o.get("awayTeamOdds") or {}).get("moneyLine"))
    d = side(o, "moneyline", "draw") or amer((o.get("drawOdds") or {}).get("moneyLine"))
    ov = side(o, "total", "over")
    un = side(o, "total", "under")
    line = o.get("overUnder")
    try:
        line = float(line) if line is not None else None
    except (TypeError, ValueError):
        line = None
    if h is None and a is None and ov is None:
        return None
    return {"h": h, "d": d, "a": a, "l": line, "o": ov, "u": un}


def update_closings(out, bodies, now):
    """Momio de CIERRE: el último visto ANTES del inicio (estado pre).
    Se actualiza en cada corrida mientras el partido no empieza; al
    empezar, ESPN deja de mandar momios y el último guardado queda como
    cierre. Se guardan 45 días (Centro de Rendimiento, CLV)."""
    path = os.path.join(out, "v1", "cierres.json.gz")
    try:
        closes = json.loads(gzip.decompress(open(path, "rb").read()))
    except Exception:  # noqa: BLE001
        closes = {}
    n = 0
    for body in bodies:
        try:
            j = json.loads(body)
        except Exception:  # noqa: BLE001
            continue
        for ev in j.get("events") or []:
            st = (((ev.get("status") or {}).get("type") or {}).get("state"))
            if st != "pre":
                continue
            od = odds_of(ev)
            if not od:
                continue
            od["t"] = ev.get("date", "")
            od["at"] = now
            closes[str(ev.get("id"))] = od
            n += 1
    limit = datetime.now(timezone.utc) - timedelta(days=45)
    def keep(v):
        try:
            return datetime.fromisoformat(v.get("t", "").replace("Z", "+00:00")) >= limit
        except Exception:  # noqa: BLE001
            return True
    closes = {k: v for k, v in closes.items() if keep(v)}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(gzip.compress(json.dumps(closes, separators=(",", ":")).encode(), compresslevel=9, mtime=now))
    print(f"Cierres: {n} momios previos al inicio actualizados, {len(closes)} guardados")


def main():
    out = sys.argv[1]
    today = datetime.now(CDMX).date()
    days = [(today + timedelta(days=d)).strftime("%Y%m%d") for d in range(-1, 4)]
    jobs = [(s, c, d) for (s, c) in LEAGUES for d in days]
    now = int(time.time())
    ok = fail = 0
    bodies = []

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
            bodies.append(body)
            ok += 1

    update_closings(out, bodies, now)

    # Limpieza: fechas fuera de la ventana.
    keep = set(days)
    for root, _, files in os.walk(os.path.join(out, "v1")):
        for name in files:
            if name.endswith(".json.gz") and name[:8].isdigit() and name[:8] not in keep:
                os.remove(os.path.join(root, name))
    print(f"Espejo: {ok} copiados, {fail} fallidos ({len(jobs)} en total)")
    # Falla el job solo si ESPN no respondió NADA (los datos previos se conservan).
    sys.exit(0 if ok > 0 else 1)


if __name__ == "__main__":
    main()

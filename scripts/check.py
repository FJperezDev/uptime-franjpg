#!/usr/bin/env python3
"""Monitor externo de disponibilidad de los servicios públicos de fjperez.dev.

Solo biblioteca estándar de Python: sin dependencias que instalar. Se ejecuta
desde un runner de GitHub Actions (fuera de la red de casa) cada 10 minutos.
Hace un GET HTTPS a cada objetivo público, agrega el resultado a
``data/uptime.json`` y poda el histórico a los últimos 90 días naturales UTC.

El dominio franjpg.com queda reservado a servicios privados por LAN/VPN y no
se monitoriza: de cara pública su zona lleva tiempo devolviendo 530 y está en
proceso de deprecación. La lista debe coincidir EXACTAMENTE con la de
``worker/main.js``.

Una caída es un dato, no un fallo del job: el script sale con código 0 aunque
haya targets caídos. Solo devuelve código != 0 si no puede escribir el JSON.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
DATA_FILE = DATA_DIR / "uptime.json"

RETENTION_DAYS = 90
# Un chequeo cada 10 min => 144/día. Tope duro de muestras retenidas.
MAX_SAMPLES = RETENTION_DAYS * 24 * 6  # 12960
TIMEOUT_SECONDS = 15
USER_AGENT = (
    "uptime-franjpg/1.0 (+https://github.com/FJperezDev/uptime-franjpg)"
)

# id == hostname (con path cuando aplica). Solo fjperez.dev, el dominio
# público; los vhosts privados de franjpg.com (Vaultwarden, Penpot, HedgeDoc,
# monitor, Planka...) NO se publican ni se chequean desde Internet.
TARGETS: tuple[str, ...] = (
    "fjperez.dev",
    "www.fjperez.dev",
    "www.fjperez.dev/blog",
    "www.fjperez.dev/mates",
    "www.fjperez.dev/finanzas",
    "www.fjperez.dev/fjcount",
    "www.fjperez.dev/fjinvest",
    "www.fjperez.dev/fjcore/api/docs",
    "www.fjperez.dev/FJrecipes",
    "www.fjperez.dev/calendar",
    # El propio monitor: endpoint público del que depende la Landing.
    "status.fjperez.dev/data.json",
)

Check = dict[str, Any]


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def to_iso_z(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


def parse_check_time(value: Any) -> datetime | None:
    """Convierte el campo ``t`` de una muestra a datetime UTC, o None."""
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def probe(target: str) -> dict[str, Any]:
    """Sonda un target vía GET HTTPS. Nunca lanza: devuelve ok/code/ms."""
    url = f"https://{target}"
    request = urllib.request.Request(
        url,
        method="GET",
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
        },
    )

    started = time.monotonic()
    code: int | None = None
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            status = response.getcode()
            code = status if isinstance(status, int) else None
    except urllib.error.HTTPError as exc:
        # 4xx/5xx: hay respuesta HTTP, pero no es un éxito.
        code = exc.code if isinstance(exc.code, int) else None
    except Exception:
        # DNS, TLS, timeout, conexión rechazada, etc. -> code=None.
        code = None
    finally:
        elapsed_ms = int(round((time.monotonic() - started) * 1000))

    ok = code is not None and 200 <= code < 400
    return {"ok": ok, "code": code, "ms": elapsed_ms}


def load_history() -> list[Check]:
    """Lee las muestras existentes; si el archivo falta o está roto, empieza vacío."""
    if not DATA_FILE.exists():
        return []
    try:
        with DATA_FILE.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except (OSError, ValueError) as exc:
        print(
            f"aviso: no se pudo leer {DATA_FILE} ({exc}); se empieza de cero",
            file=sys.stderr,
        )
        return []

    if not isinstance(payload, dict):
        return []
    checks = payload.get("checks")
    if not isinstance(checks, list):
        return []

    valid: list[Check] = []
    for check in checks:
        if (
            isinstance(check, dict)
            and isinstance(check.get("t"), str)
            and isinstance(check.get("r"), dict)
        ):
            valid.append(check)
    return valid


def prune(checks: list[Check], now: datetime) -> list[Check]:
    """Conserva solo muestras de los últimos 90 días naturales UTC, con tope."""
    cutoff = (now - timedelta(days=RETENTION_DAYS - 1)).date()
    kept: list[tuple[datetime, Check]] = []

    for check in checks:
        moment = parse_check_time(check.get("t"))
        if moment is None:
            continue
        if moment.date() >= cutoff:
            kept.append((moment, check))

    kept.sort(key=lambda item: item[0])
    kept = kept[-MAX_SAMPLES:]
    return [check for _, check in kept]


def dedupe_checks(checks: list[Check]) -> list[Check]:
    """Elimina muestras con el mismo instante exacto ``t`` conservando la primera.

    Poda extra para el caso de que dos corridas coincidan en el mismo minuto
    (reintentos, cron solapado o ejecución manual): evita muestras duplicadas
    sin alterar el orden del histórico.
    """
    seen: set[str] = set()
    unique: list[Check] = []
    for check in checks:
        stamp = check.get("t")
        if isinstance(stamp, str):
            if stamp in seen:
                continue
            seen.add(stamp)
        unique.append(check)
    return unique


def build_daily(checks: list[Check]) -> list[dict[str, Any]]:
    """Agrega por día UTC: sondas OK vs sondas totales."""
    days: dict[str, dict[str, Any]] = {}

    for check in checks:
        moment = parse_check_time(check.get("t"))
        if moment is None:
            continue
        key = moment.strftime("%Y-%m-%d")
        bucket = days.setdefault(key, {"d": key, "up": 0, "total": 0})

        results = check.get("r")
        if not isinstance(results, dict):
            continue
        for result in results.values():
            if not isinstance(result, dict):
                continue
            bucket["total"] += 1
            if result.get("ok") is True:
                bucket["up"] += 1

    return [days[key] for key in sorted(days)]


def save_payload(payload: dict[str, Any]) -> None:
    """Escritura atómica: tmp en el mismo directorio + os.replace."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=".uptime-", suffix=".json", dir=str(DATA_DIR)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(
                payload,
                handle,
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=False,
            )
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, DATA_FILE)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def main() -> int:
    now = utc_now()
    stamp = to_iso_z(now)

    print(f"uptime-franjpg · {stamp} · {len(TARGETS)} targets")

    results: dict[str, dict[str, Any]] = {}
    ok_count = 0
    for target in TARGETS:
        result = probe(target)
        results[target] = result
        if result["ok"]:
            ok_count += 1
            label = "OK  "
        else:
            label = "DOWN"
        code = result["code"] if result["code"] is not None else "ERR"
        print(
            f"  {label}  {target:<28} {str(code):>4}  {result['ms']:>6} ms"
        )

    history = prune(load_history(), now)
    history = dedupe_checks(history)
    history.append({"t": stamp, "r": results})
    history = prune(history, now)
    daily = build_daily(history)

    payload = {"updated": stamp, "checks": history, "daily": daily}

    try:
        save_payload(payload)
    except Exception as exc:  # noqa: BLE001 - queremos reportar cualquier fallo de E/S
        print(
            f"ERROR: no se pudo escribir {DATA_FILE}: {exc}",
            file=sys.stderr,
        )
        return 1

    print(
        f"resumen: {ok_count}/{len(TARGETS)} OK · "
        f"{len(history)} muestras · {len(daily)} días · guardado {DATA_FILE}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

# uptime-franjpg

Monitor **externo** de disponibilidad de los servicios públicos de
`fjperez.dev`. Un Cloudflare Worker con Cron Trigger hace `GET HTTPS` a cada
objetivo cada 10 minutos y publica el histórico en un JSON propio servido
desde KV.

El dominio `franjpg.com` queda reservado a servicios privados por LAN/VPN y no
se monitoriza: de cara pública su zona devuelve 530 y está en proceso de
deprecación (el nombre del repo es histórico).

- **Dato:** <https://status.fjperez.dev/data.json>
- **Código del monitor:** [`worker/main.js`](worker/main.js)
- **Guía de despliegue:** [`DEPLOY-WORKER.md`](DEPLOY-WORKER.md)

> **Historia:** este repo alojó además un muestreo de respaldo por GitHub
> Actions (`scripts/check.py` → commits a `data/uptime.json` cada ~10 min).
> Se retiró en 2026-12: fallaba de forma intermitente (cron best-effort, y
> cada fallo era un email) y ensuciaba el historial del repo con miles de
> commits de datos. El Worker de Cloudflare, con cron fiable, queda como
> única fuente. El histórico de muestras del repo se conserva en git.

## Por qué se mide desde fuera

El objetivo no es saber si un contenedor está vivo en casa, sino si **Internet
lo ve vivo**. El Worker corre en el edge de Cloudflare, fuera del ISP de casa,
así que este monitor detecta cosas que desde la LAN son invisibles:

- **Microcaídas por cambios de IP del ISP:** una renovación de IP o un corte
  breve de la conexión de casa rompe la ruta pública aunque todo siga
  funcionando dentro.
- **Fallos de DNS:** una zona mal publicada o un resolver caído afecta a la
  resolución pública y no al acceso local.
- **Bloqueos o caídas de Cloudflare:** el túnel/proxy puede devolver 5xx, 10xx
  o dejar de enrutar sin que el origen local se entere.
- **Contenedores caídos vistos desde Internet:** el servicio responde en la LAN
  pero no a través del proxy público.

No mide métricas internas (CPU, memoria, disco, logs). Para eso están las
herramientas de observabilidad del propio homelab.

El cron de Cloudflare es fiable (Cron Triggers por minuto), pero el widget de
la landing tolera igualmente los huecos: si el último chequeo tiene más de
**30 minutos**, muestra el estado **"sin datos"** en lugar de inventar una
caída. Un hueco de muestreo no equivale a una caída del servicio.

## Cómo añadir targets

Edita el array `TARGETS` en [`worker/main.js`](worker/main.js). El `id`
publicado es ese mismo string.

```js
const TARGETS = [
  "fjperez.dev",
  "www.fjperez.dev",
  "www.fjperez.dev/blog",   // hostname + path
  // ...
];
```

Requisitos: el servicio debe ser accesible por **HTTPS público** y devolver
un código `2xx`/`3xx` cuando está sano. No pongas URLs privadas ni nada que
requiera autenticación: el JSON es público y el Worker no tiene
credenciales. Los vhosts privados de `franjpg.com` (Vaultwarden, Penpot,
HedgeDoc, monitor, Planka...) no cumplen ese requisito y por eso no son
targets. Tras editar, redeploya el Worker (ver
[`DEPLOY-WORKER.md`](DEPLOY-WORKER.md)).

## Estructura del JSON

Archivo compacto, sin secretos:

```json
{
  "updated": "2026-12-07T00:00:00Z",
  "checks": [
    {
      "t": "2026-12-07T00:00:00Z",
      "r": {
        "fjperez.dev": { "ok": true, "code": 200, "ms": 142 },
        "www.fjperez.dev/blog": { "ok": false, "code": null, "ms": 15000 }
      }
    }
  ],
  "daily": [
    { "d": "2026-12-07", "up": 27, "total": 28 }
  ]
}
```

- `updated`: instante ISO 8601 UTC del último chequeo (`Z`).
- `checks`: muestras en orden cronológico ascendente. `t` es el instante y `r`
  mapea **id de target** → `{ ok, code, ms }`.
  - `ok = 2xx/3xx`; errores de red, DNS o TLS quedan como
    `{ "ok": false, "code": null, "ms": <ms> }`.
- `daily`: agregado por **día natural UTC**: `up` = sondas correctas, `total` =
  sondas realizadas. Sirve para pintar el histórico de 90 días.

## Retención

Se conservan los últimos **90 días naturales UTC** de muestras (tope de 12960
registros, 144 al día). En cada ronda se poda el histórico y se recalculan los
agregados `daily`; no se guardan datos más antiguos. El histórico vive íntegro
en KV (una única escritura por ronda) y se sirve tal cual desde `/data.json`.

## Licencia

MIT. Repositorio público con el código del monitor, sin secretos ni datos
personales.

```text
MIT License

Copyright (c) 2026 FJperezDev

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

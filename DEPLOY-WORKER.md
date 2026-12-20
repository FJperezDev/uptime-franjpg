# Desplegar el monitor en Cloudflare Workers

Guía para desplegar el monitor en la **cuenta de fjperez.dev**
(Fjperez.dev@gmail.com). El Worker publica el mismo JSON histórico de
`scripts/check.py` en <https://status.fjperez.dev/data.json>.

**Estado actual (2026-12-20):** desplegado y verificado — worker
`uptime-fjperez`, KV `uptime-fjperez`, binding `UPTIME`, cron `*/10 * * * *`
(UTC) y dominio custom `status.fjperez.dev`.

> **Aviso importante:** el dominio custom debe apuntar al worker
> **`uptime-fjperez`** y a ningún otro. Si lo adjuntas a un worker distinto
> (p. ej. uno creado a mano con la plantilla «Hello World»), la landing
> recibirá basura aunque el worker bueno esté perfectamente desplegado. El
> script de la opción A detecta ese caso y lo corrige automáticamente.

## Opción A — Script idempotente por API (recomendada)

Todo el despliegue está versionado en el repo `infra`:
`cloudflare/deploy-uptime-worker.sh`. Crea o converge **todo** el stack y
falla rápido si algo no cuadra.

1. El token `TOKEN_FJPEREZ_WORKERS` debe estar en
   `/home/franc/infra/cloudflare/.env` (permisos: Workers Scripts Write,
   Workers KV Storage Write y, para el attach del dominio,
   Zone → DNS Edit + Zone → Workers Routes Edit sobre `fjperez.dev`).
2. Ejecuta:

   ```sh
   bash /home/franc/infra/cloudflare/deploy-uptime-worker.sh
   ```

3. El script, en orden: verifica el token, encuentra o crea el namespace KV
   `uptime-fjperez`, sube `worker/main.js` como módulo con el binding
   `UPTIME`, programa el cron `*/10 * * * *`, **comprueba que el dominio
   `status.fjperez.dev` apunta a `uptime-fjperez`** (si apunta a otro
   servicio, lo desadjunta y lo reasigna), y verifica DNS + endpoint.

Es seguro re-ejecutarlo: es idempotente y converge al estado deseado.

## Opción B — Dashboard a mano

Si prefieres el dashboard, usa **exactamente estos nombres**:

1. **KV**: Storage & Databases → KV → Create namespace → `uptime-fjperez`.
2. **Worker**: Workers & Pages → Create → Worker → `uptime-fjperez` →
   Deploy → Edit code → pega todo [`worker/main.js`](worker/main.js) →
   Save and deploy.
3. **Binding**: Settings → Bindings → Add → KV namespace → variable
   `UPTIME` → namespace `uptime-fjperez`.
4. **Cron**: Settings → Triggers → Add Cron Trigger → `*/10 * * * *`.
5. **Dominio**: Settings → Domains & Routes → Add → Custom Domain →
   `status.fjperez.dev` (crea el registro DNS solo; no toques el nginx del
   homelab: este hostname apunta al Worker, no al origen local).

No hay secretos ni variables de entorno: el código solo usa el binding
`UPTIME`.

## Verificar

1. Abre <https://status.fjperez.dev/data.json>. Recién desplegado devuelve
   la semilla vacía: `{"updated":null,"checks":[],"daily":[]}`.
2. Espera la primera ronda del cron (≤ ~10 minutos; la primera puede
   saltarse por el lag de activación — la siguiente ya escribe).
3. Recarga y comprueba que `updated` no es `null` y que `checks` trae una
   muestra con los **11 targets**: los 10 servicios públicos de
   fjperez.dev más el propio endpoint `status.fjperez.dev/data.json`
   (auto-vigilancia del dato que consume la landing).
4. Si algo falla: **Workers & Pages → uptime-fjperez → Logs** muestra los
   errores de KV o de red.

## GitHub Actions como respaldo

El workflow de GitHub Actions sigue guardando `data/uptime.json` en el repo
como **muestreo de respaldo**; el Worker usa su propio KV y no compite con
él. La landing intenta primero el Worker y, si falla o aún está vacío, cae
al raw de GitHub.

## Notas

- `worker/wrangler.toml` es solo para quien prefiera Wrangler. Al crear el
  namespace, sustituye `RELLENAR_AL_CREAR_EL_NAMESPACE` por su `id`.
- El Worker sondea en paralelo con timeout de 15 s por target y poda el
  histórico a 90 días / 12 960 muestras en cada ronda.
- `/data.json` responde con `Cache-Control: no-store` y
  `Access-Control-Allow-Origin: *`; cualquier otra ruta devuelve 404.

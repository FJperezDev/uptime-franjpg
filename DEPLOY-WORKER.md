# Desplegar el monitor en Cloudflare Workers

Guía para desplegar el monitor con el **dashboard de Cloudflare**, sin Wrangler
ni tokens. El Worker publica el histórico en
<https://status.fjperez.dev/data.json> y es la **única** fuente del widget de
disponibilidad de la landing.

> **Migración desde status.franjpg.com:** si ya tienes el Worker desplegado,
> no hace falta crear nada: abre **Workers & Pages → uptime-franjpg → Edit
> code**, pega el contenido actualizado de [`worker/main.js`](worker/main.js)
> y pulsa **Save and deploy**. Después añade el dominio personalizado
> `status.fjperez.dev` (paso 4) y, si quieres, retira el antiguo
> `status.franjpg.com`. El histórico de KV se conserva: los objetivos antiguos
> de franjpg simplemente dejan de sondearse y el widget de la landing los
> filtra por host canónico.

## 1. Crear el namespace de KV

1. En el dashboard de Cloudflare entra en **Storage & Databases → KV**.
2. Pulsa **Create a namespace** (o **Create namespace**).
3. Ponle el nombre `uptime-franjpg` y confirma.

## 2. Crear el Worker

1. Ve a **Workers & Pages → Create**.
2. Elige **Worker** y ponle el nombre `uptime-franjpg`.
3. Pulsa **Deploy** para crear el Worker con el código de ejemplo.
4. Pulsa **Edit code**.
5. Borra el contenido del editor y pega **todo** el contenido de
   [`worker/main.js`](worker/main.js).
6. Pulsa **Save and deploy**.

## 3. Enlazar el KV como binding

1. Dentro del Worker ve a **Settings → Bindings**.
2. Pulsa **Add → KV namespace**.
3. En **Variable name** escribe exactamente `UPTIME`.
4. En **KV namespace** selecciona `uptime-franjpg`.
5. Guarda el binding.

> El código solo usa el binding `UPTIME`; no hay secretos ni variables de
> entorno adicionales.

## 4. Añadir el dominio personalizado

1. Dentro del Worker ve a **Settings → Domains & Routes**.
2. Pulsa **Add → Custom Domain**.
3. Escribe `status.fjperez.dev` y confirma.
4. Cloudflare crea el registro DNS automáticamente.

No hay que tocar el gateway ni el nginx del homelab: `status.fjperez.dev`
apunta directamente al Worker, no al origen local.

## 5. Activar el cron trigger

1. Dentro del Worker ve a **Settings → Triggers** (o **Settings → Trigger
   Events**).
2. En **Cron Triggers** pulsa **Add Cron Trigger**.
3. Introduce la expresión `*/10 * * * *` (cada 10 minutos, UTC).
4. Guarda el trigger.

## 6. Verificar

1. Abre <https://status.fjperez.dev/data.json>. Al principio debe devolver la
   semilla vacía:
   `{"updated":null,"checks":[],"daily":[]}`.
2. Espera a que se ejecute la primera ronda del cron (como máximo ~10 minutos).
3. Recarga `/data.json` y comprueba que `updated` ya no es `null` y que
   `checks` contiene una muestra nueva con los 10 targets de fjperez.dev.
4. En **Workers & Pages → uptime-franjpg → Logs** puedes ver los errores de KV
   o de red si algo no funciona.

## 7. GitHub Actions (retirado)

El muestreo de respaldo por GitHub Actions (`scripts/check.py` →
`data/uptime.json`) se retiró en 2026-12: cron best-effort con fallos
intermitentes y miles de commits de datos ensuciando el historial del repo.
El Worker de Cloudflare queda como única fuente; la landing lee directamente
de <https://status.fjperez.dev/data.json>. El histórico de muestras del repo
se conserva en el historial de git.

## Notas

- `worker/wrangler.toml` es solo para quien prefiera desplegar con Wrangler. Al
  crear el namespace, sustituye `RELLENAR_AL_CREAR_EL_NAMESPACE` por su `id`.
- El Worker hace 10 peticiones HTTPS en paralelo con timeout de 15 s y poda el
  histórico a 90 días / 12 960 muestras en cada ronda.
- El endpoint `/data.json` responde con `Cache-Control: no-store` y
  `Access-Control-Allow-Origin: *`; cualquier otra ruta devuelve 404.

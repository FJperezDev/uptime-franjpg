/**
 * Monitor de disponibilidad de los servicios públicos de fjperez.dev en
 * Cloudflare Workers.
 *
 * Sustituye el cron best-effort de GitHub Actions por un Cron Trigger de
 * Cloudflare (cada 10 minutos) y guarda el histórico completo en KV. El JSON
 * publicado mantiene EXACTAMENTE el mismo formato que scripts/check.py:
 *
 *   { "updated": "...Z", "checks": [{ "t": "...Z", "r": { id: { ok, code, ms } } }],
 *     "daily": [{ "d": "YYYY-MM-DD", "up": n, "total": n }] }
 *
 * El dominio franjpg.com queda reservado a servicios privados por LAN/VPN y no
 * se monitoriza. Sin dependencias externas. Pensado para desplegarse también
 * pegando este archivo directamente en el editor del dashboard de Cloudflare.
 */

// id == hostname (con path cuando aplica). Solo fjperez.dev, el dominio
// público. Debe coincidir EXACTAMENTE con scripts/check.py.
const TARGETS = [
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
  // El propio monitor: endpoint público del que depende la Landing.
  "status.fjperez.dev/data.json",
];

const RETENTION_DAYS = 90;
// Un chequeo cada 10 min => 144/día. Tope duro de muestras retenidas.
const MAX_SAMPLES = RETENTION_DAYS * 24 * 6; // 12960
const TIMEOUT_MS = 15_000;
const USER_AGENT =
  "uptime-franjpg/1.0 (+https://github.com/FJperezDev/uptime-franjpg)";
const KV_KEY = "uptime";
const EMPTY_PAYLOAD = '{"updated":null,"checks":[],"daily":[]}';

function isRecord(value) {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** Instante ISO 8601 UTC con segundos y sufijo Z, sin milisegundos. */
function toIsoZ(moment) {
  return moment.toISOString().replace(/\.\d{3}Z$/, "Z");
}

/** Convierte el campo t de una muestra a Date UTC, o null si no es válido. */
function parseCheckTime(value) {
  if (typeof value !== "string" || value === "") return null;
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? new Date(parsed) : null;
}

function utcDayKey(moment) {
  return moment.toISOString().slice(0, 10);
}

/**
 * Sonda un target vía GET HTTPS con redirect follow. Nunca lanza: cualquier
 * error de red, DNS, TLS o timeout queda como { ok: false, code: null, ms }.
 */
async function probe(target) {
  const url = `https://${target}`;
  const started = Date.now();
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);

  let code = null;
  let response = null;

  try {
    response = await fetch(url, {
      method: "GET",
      redirect: "follow",
      signal: controller.signal,
      headers: {
        "User-Agent": USER_AGENT,
        Accept:
          "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
      },
    });
    code = typeof response.status === "number" ? response.status : null;
  } catch {
    // DNS, TLS, timeout, conexión rechazada, etc. -> code = null.
    code = null;
  } finally {
    clearTimeout(timer);
  }

  // Medimos igual que check.py: al recibir la respuesta (cabeceras), antes de
  // consumir el cuerpo. Después liberamos el cuerpo para no dejar la conexión
  // abierta. Un fallo al cancelar no altera el resultado de la sonda.
  const elapsedMs = Math.round(Date.now() - started);
  if (response && response.body) {
    try {
      await response.body.cancel();
    } catch {
      // Ignorado a propósito.
    }
  }

  const ok = code !== null && code >= 200 && code < 400;
  return { ok, code, ms: elapsedMs };
}

/** Lee las muestras de KV; si falta, está roto o no tiene forma válida, []. */
async function loadHistory(env) {
  let raw;
  try {
    raw = await env.UPTIME.get(KV_KEY, "text");
  } catch (error) {
    console.warn("uptime: no se pudo leer el histórico de KV", error);
    return [];
  }

  if (!raw) return [];

  let payload;
  try {
    payload = JSON.parse(raw);
  } catch (error) {
    console.warn("uptime: histórico corrupto en KV; se empieza de cero", error);
    return [];
  }

  if (!isRecord(payload)) return [];
  const checks = payload.checks;
  if (!Array.isArray(checks)) return [];

  return checks.filter(
    (check) =>
      isRecord(check) &&
      typeof check.t === "string" &&
      isRecord(check.r)
  );
}

/**
 * Conserva solo muestras de los últimos 90 días naturales UTC, con tope duro.
 * Equivale a prune() de scripts/check.py.
 */
function prune(checks, now) {
  const cutoff = new Date(
    Date.UTC(
      now.getUTCFullYear(),
      now.getUTCMonth(),
      now.getUTCDate() - (RETENTION_DAYS - 1)
    )
  );
  const cutoffKey = utcDayKey(cutoff);

  const kept = [];
  for (const check of checks) {
    const moment = parseCheckTime(check.t);
    if (moment === null) continue;
    if (utcDayKey(moment) >= cutoffKey) {
      kept.push({ moment, check });
    }
  }

  kept.sort((a, b) => a.moment.getTime() - b.moment.getTime());
  return kept.slice(-MAX_SAMPLES).map((item) => item.check);
}

/** Elimina muestras con el mismo instante exacto t conservando la primera. */
function dedupeChecks(checks) {
  const seen = new Set();
  const unique = [];
  for (const check of checks) {
    const stamp = check.t;
    if (typeof stamp === "string") {
      if (seen.has(stamp)) continue;
      seen.add(stamp);
    }
    unique.push(check);
  }
  return unique;
}

/** Agrega por día UTC: sondas OK vs sondas totales. */
function buildDaily(checks) {
  const days = new Map();

  for (const check of checks) {
    const moment = parseCheckTime(check.t);
    if (moment === null) continue;

    const key = utcDayKey(moment);
    let bucket = days.get(key);
    if (!bucket) {
      bucket = { d: key, up: 0, total: 0 };
      days.set(key, bucket);
    }

    const results = check.r;
    if (!isRecord(results)) continue;
    for (const result of Object.values(results)) {
      if (!isRecord(result)) continue;
      bucket.total += 1;
      if (result.ok === true) bucket.up += 1;
    }
  }

  return Array.from(days.keys())
    .sort()
    .map((key) => days.get(key));
}

async function runRound(env) {
  const now = new Date();
  const stamp = toIsoZ(now);

  let history = await loadHistory(env);
  history = prune(history, now);
  history = dedupeChecks(history);

  // Paralelizamos las sondas para no consumir el tiempo del cron. probe()
  // no lanza, pero allSettled aísla cualquier fallo imprevisto de un target.
  const outcomes = await Promise.allSettled(TARGETS.map((target) => probe(target)));

  const results = {};
  for (let index = 0; index < TARGETS.length; index += 1) {
    const target = TARGETS[index];
    const outcome = outcomes[index];
    results[target] =
      outcome.status === "fulfilled"
        ? outcome.value
        : { ok: false, code: null, ms: 0 };
  }

  history.push({ t: stamp, r: results });
  history = prune(history, now);

  const daily = buildDaily(history);
  const payload = { updated: stamp, checks: history, daily };

  await env.UPTIME.put(KV_KEY, JSON.stringify(payload));
}

export default {
  async scheduled(controller, env, ctx) {
    // waitUntil mantiene viva la ejecución hasta terminar la ronda; además la
    // esperamos para que los errores de KV se registren como fallo del cron.
    const task = runRound(env);
    ctx.waitUntil(task);
    await task;
  },

  async fetch(request, env, ctx) {
    const url = new URL(request.url);

    if (request.method !== "GET" || url.pathname !== "/data.json") {
      return new Response("Not Found", { status: 404 });
    }

    let body = null;
    try {
      body = await env.UPTIME.get(KV_KEY, "text");
    } catch (error) {
      console.warn("uptime: no se pudo leer KV en /data.json", error);
    }

    return new Response(body || EMPTY_PAYLOAD, {
      status: 200,
      headers: {
        "Content-Type": "application/json",
        "Cache-Control": "no-store",
        "Access-Control-Allow-Origin": "*",
      },
    });
  },
};

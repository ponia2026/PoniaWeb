// L3 ingest Worker: receives run reports, de-duplicates, enforces quota, serves raw rows
// to the aggregator. Contract: PoniaIdent schema/l3-report-v1.json and docs/18, docs/19.
// Aggregation never happens here.

const SCHEMA = "poniaident.l3/1";
const EXPORT_MARK = "poniaident.l3-export/1";
const SUPPORTED = new Set([SCHEMA]);

const MAX_WIRE_BYTES = 256 * 1024;
const MAX_RAW_BYTES = 2 * 1024 * 1024;
const MAX_REPORTS = 500;
const QUOTA_USER_DAY = 5000;
const QUOTA_INSTALL_DAY = 3000;
const QUOTA_INSTALL_10MIN = 1000;
const QUARANTINE_MIN_BATCH = 200;
const RAW_KEEP_DAYS = 90;
const REVOKED_LIST_DAYS = 400;
const OBSERVED_MAX_AGE_DAYS = 400;
const OBSERVED_MAX_AHEAD_DAYS = 1;
const MAX_REJECTED_LISTED = 20;
const D1_IN_CHUNK = 90;

const RE_UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const RE_USER = /^u_[0-9A-HJKMNP-TV-Z]{26}$/;
const RE_APP = /^[A-Za-z][A-Za-z0-9_.-]{0,31}\/[0-9A-Za-z.+_-]{1,32}$/;
const RE_LOCALE = /^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$/;
const RE_OBSERVED = /^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(Z|[+-][0-9]{2}:[0-9]{2})$/;
const RE_ROMSET = /^[a-z0-9_]{1,64}$/;
const RE_CORE = /^[a-z0-9_]{1,40}$/;
const RE_HEX16 = /^[0-9a-f]{16}$/;
const RE_CORE_HASH = /^([0-9a-f]{16})?$/;
const RE_SHA256 = /^[0-9a-f]{64}$/;
const RE_DAY = /^[0-9]{4}-[0-9]{2}-[0-9]{2}$/;

const ENVELOPE_KEYS = new Set(["schema", "batch_id", "user_id", "install_id", "client", "consent", "reports"]);
const CLIENT_KEYS = new Set(["app", "platform", "locale"]);
const CONSENT_KEYS = new Set(["upload", "device", "commercial"]);
const DEVICE_KEYS = new Set(["cpu", "gpu", "os", "ram_gb"]);
const REPORT_REQUIRED = ["report_id", "observed_at", "romset", "crc_set_hash", "hash_algo", "core", "core_hash", "result", "app"];
const REPORT_KEYS = new Set([...REPORT_REQUIRED, "core_build", "fail_stage", "first_frame_ms", "frames",
  "archive_kind", "romset_bytes", "bios_state", "device"]);

const PLATFORMS = new Set(["windows", "linux", "macos", "android"]);
const HASH_ALGOS = new Set(["crc32-sorted-sha256-16@1", "crc32-archive-sorted-sha256-16@1"]);
const RESULTS = new Set(["ok", "partial", "fail"]);
const FAIL_STAGES = new Set(["load", "core_init", "driver", "video", "timeout"]);
const ARCHIVE_KINDS = new Set(["zip", "7z", "chd", "folder"]);
const BIOS_STATES = new Set(["ok", "missing", "partial"]);

const EXPORT_COLUMNS = ["report_id", "batch_id", "user_id", "install_id", "schema", "received_at", "observed_at",
  "romset", "crc_set_hash", "hash_algo", "core", "core_hash", "core_build", "result", "fail_stage",
  "first_frame_ms", "frames", "archive_kind", "romset_bytes", "bios_state", "device_json", "app",
  "client_platform", "consent_commercial", "state"];

class HttpError extends Error {
  constructor(status, code, extra) {
    super(code);
    this.status = status;
    this.code = code;
    this.extra = extra || {};
  }
}

function json(status, body, headers) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store", ...(headers || {}) },
  });
}

function isPlainObject(v) {
  return v !== null && typeof v === "object" && !Array.isArray(v);
}

function isInt(v, min, max) {
  return Number.isInteger(v) && v >= min && v <= max;
}

function isStr(v, max) {
  return typeof v === "string" && v.length <= max;
}

async function sha256Hex(text) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

function canonical(value) {
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  if (isPlainObject(value)) {
    return "{" + Object.keys(value).sort().map((k) => JSON.stringify(k) + ":" + canonical(value[k])).join(",") + "}";
  }
  return JSON.stringify(value);
}

function utcDay(date) {
  return date.toISOString().slice(0, 10);
}

function tenMinuteBucket(date) {
  const iso = date.toISOString();
  return iso.slice(0, 15) + "0";
}

async function readSetting(db, key, fallback) {
  const row = await db.prepare("SELECT value FROM settings WHERE key = ?").bind(key).first();
  return row ? row.value : fallback;
}

async function readLimited(stream, limit) {
  const reader = stream.getReader();
  const chunks = [];
  let total = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    total += value.byteLength;
    if (total > limit) {
      await reader.cancel();
      throw new HttpError(413, "body_too_large");
    }
    chunks.push(value);
  }
  const out = new Uint8Array(total);
  let offset = 0;
  for (const c of chunks) {
    out.set(c, offset);
    offset += c.byteLength;
  }
  return out;
}

async function readBody(request) {
  if (!request.body) throw new HttpError(400, "bad_value", { field: "body" });
  const wire = await readLimited(request.body, MAX_RAW_BYTES);
  const gzipped = wire.length >= 2 && wire[0] === 0x1f && wire[1] === 0x8b;
  if (!gzipped) return wire;
  if (wire.length > MAX_WIRE_BYTES) throw new HttpError(413, "body_too_large");
  const inflated = new Blob([wire]).stream().pipeThrough(new DecompressionStream("gzip"));
  try {
    return await readLimited(inflated, MAX_RAW_BYTES);
  } catch (e) {
    if (e instanceof HttpError) throw e;
    throw new HttpError(400, "bad_value", { field: "body" });
  }
}

function findUnknownField(batch) {
  for (const k of Object.keys(batch)) if (!ENVELOPE_KEYS.has(k)) return k;
  if (isPlainObject(batch.client)) for (const k of Object.keys(batch.client)) if (!CLIENT_KEYS.has(k)) return "client." + k;
  if (isPlainObject(batch.consent)) for (const k of Object.keys(batch.consent)) if (!CONSENT_KEYS.has(k)) return "consent." + k;
  if (Array.isArray(batch.reports)) {
    for (let i = 0; i < batch.reports.length; i++) {
      const r = batch.reports[i];
      if (!isPlainObject(r)) continue;
      for (const k of Object.keys(r)) if (!REPORT_KEYS.has(k)) return "reports[" + i + "]." + k;
      if (isPlainObject(r.device)) for (const k of Object.keys(r.device)) if (!DEVICE_KEYS.has(k)) return "reports[" + i + "].device." + k;
    }
  }
  return null;
}

function checkEnvelope(batch) {
  const bad = (field) => new HttpError(400, "bad_value", { field });
  if (!RE_UUID.test(batch.batch_id ?? "")) throw bad("batch_id");
  if (!RE_USER.test(batch.user_id ?? "")) throw bad("user_id");
  if (!RE_UUID.test(batch.install_id ?? "")) throw bad("install_id");
  const c = batch.client;
  if (!isPlainObject(c)) throw bad("client");
  if (!RE_APP.test(c.app ?? "")) throw bad("client.app");
  if (!PLATFORMS.has(c.platform)) throw bad("client.platform");
  if (c.locale !== undefined && !(typeof c.locale === "string" && RE_LOCALE.test(c.locale))) throw bad("client.locale");
  const s = batch.consent;
  if (!isPlainObject(s)) throw bad("consent");
  if (s.upload !== true) throw bad("consent.upload");
  if (typeof s.device !== "boolean") throw bad("consent.device");
  if (typeof s.commercial !== "boolean") throw bad("consent.commercial");
  if (!Array.isArray(batch.reports) || batch.reports.length < 1) throw bad("reports");
  if (batch.reports.length > MAX_REPORTS) throw new HttpError(413, "body_too_large");
}

// Returns null when the report is valid, otherwise the name of the first offending field.
function checkReport(r, consentDevice, now) {
  if (!isPlainObject(r)) return "report";
  for (const k of REPORT_REQUIRED) if (r[k] === undefined) return k;
  if (!RE_UUID.test(r.report_id)) return "report_id";
  if (typeof r.observed_at !== "string" || !RE_OBSERVED.test(r.observed_at)) return "observed_at";
  const observed = Date.parse(r.observed_at);
  if (Number.isNaN(observed)) return "observed_at";
  if (observed < now - OBSERVED_MAX_AGE_DAYS * 86400000 || observed > now + OBSERVED_MAX_AHEAD_DAYS * 86400000) return "observed_at";
  if (typeof r.romset !== "string" || !RE_ROMSET.test(r.romset)) return "romset";
  if (typeof r.crc_set_hash !== "string" || !RE_HEX16.test(r.crc_set_hash)) return "crc_set_hash";
  if (!HASH_ALGOS.has(r.hash_algo)) return "hash_algo";
  if (typeof r.core !== "string" || !RE_CORE.test(r.core)) return "core";
  if (typeof r.core_hash !== "string" || !RE_CORE_HASH.test(r.core_hash)) return "core_hash";
  if (r.core_build !== undefined && !isStr(r.core_build, 64)) return "core_build";
  if (!RESULTS.has(r.result)) return "result";
  if (r.fail_stage !== undefined && !FAIL_STAGES.has(r.fail_stage)) return "fail_stage";
  if (r.first_frame_ms !== undefined && !isInt(r.first_frame_ms, 0, 600000)) return "first_frame_ms";
  if (r.frames !== undefined && !isInt(r.frames, 0, 1000000)) return "frames";
  if (r.archive_kind !== undefined && !ARCHIVE_KINDS.has(r.archive_kind)) return "archive_kind";
  if (r.romset_bytes !== undefined && !isInt(r.romset_bytes, 0, 9007199254740992)) return "romset_bytes";
  if (r.bios_state !== undefined && !BIOS_STATES.has(r.bios_state)) return "bios_state";
  if (r.device !== undefined) {
    if (!consentDevice) return "device";
    const d = r.device;
    if (!isPlainObject(d)) return "device";
    for (const k of ["cpu", "gpu", "os"]) if (d[k] !== undefined && !isStr(d[k], 64)) return "device." + k;
    if (d.ram_gb !== undefined && !isInt(d.ram_gb, 0, 4096)) return "device.ram_gb";
  }
  if (typeof r.app !== "string" || !RE_APP.test(r.app)) return "app";
  return null;
}

async function existingHashes(db, ids) {
  const found = new Map();
  for (let i = 0; i < ids.length; i += D1_IN_CHUNK) {
    const part = ids.slice(i, i + D1_IN_CHUNK);
    const sql = "SELECT report_id, payload_hash FROM reports WHERE report_id IN (" + part.map(() => "?").join(",") + ")";
    const rows = await db.prepare(sql).bind(...part).all();
    for (const row of rows.results) found.set(row.report_id, row.payload_hash);
  }
  return found;
}

async function quotaUsed(db, scope, scopeId, bucket) {
  const row = await db.prepare("SELECT reports FROM quota WHERE scope = ? AND scope_id = ? AND bucket = ?")
    .bind(scope, scopeId, bucket).first();
  return row ? row.reports : 0;
}

function quotaAdd(db, scope, scopeId, bucket, n) {
  return db.prepare("INSERT INTO quota (scope, scope_id, bucket, reports) VALUES (?, ?, ?, ?) " +
    "ON CONFLICT(scope, scope_id, bucket) DO UPDATE SET reports = reports + excluded.reports")
    .bind(scope, scopeId, bucket, n);
}

async function handleReports(request, env) {
  const db = env.DB;
  if ((await readSetting(db, "ingest_paused", "0")) === "1") throw new HttpError(503, "ingest_paused");
  if (env.L3_INVITE_CODE && request.headers.get("x-invite") !== env.L3_INVITE_CODE) {
    throw new HttpError(403, "invite_required");
  }

  const raw = await readBody(request);
  let batch;
  try {
    batch = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(raw));
  } catch {
    throw new HttpError(400, "bad_value", { field: "body" });
  }
  if (!isPlainObject(batch)) throw new HttpError(400, "bad_value", { field: "body" });
  if (typeof batch.schema !== "string" || !SUPPORTED.has(batch.schema)) throw new HttpError(400, "schema_unsupported");
  const unknown = findUnknownField(batch);
  if (unknown) throw new HttpError(400, "unknown_field", { field: unknown });
  checkEnvelope(batch);

  const tokenHash = (request.headers.get("x-ponia-token-hash") || "").toLowerCase();
  if (!RE_SHA256.test(tokenHash)) throw new HttpError(400, "bad_value", { field: "X-Ponia-Token-Hash" });

  const user = await db.prepare("SELECT revoked_at FROM users WHERE user_id = ?").bind(batch.user_id).first();
  if (user && user.revoked_at) throw new HttpError(403, "user_revoked");
  const install = await db.prepare("SELECT revoked_at FROM installs WHERE install_id = ?").bind(batch.install_id).first();
  if (install && install.revoked_at) throw new HttpError(403, "install_revoked");

  const exempt = !!(await db.prepare("SELECT 1 AS x FROM exempt WHERE user_id = ?").bind(batch.user_id).first());

  if (!exempt && env.IP_LIMIT) {
    const ip = request.headers.get("cf-connecting-ip") || "local";
    const { success } = await env.IP_LIMIT.limit({ key: ip });
    if (!success) throw new HttpError(429, "quota_exceeded", { scope: "ip" });
  }

  const now = new Date();
  const nowMs = now.getTime();
  const receivedAt = now.toISOString();
  const rejected = [];
  const valid = [];
  const seenInBatch = new Map();
  let duplicates = 0;

  for (const r of batch.reports) {
    const field = checkReport(r, batch.consent.device, nowMs);
    if (field) {
      rejected.push({ report_id: isPlainObject(r) && typeof r.report_id === "string" ? r.report_id : null, code: "bad_value", field });
      continue;
    }
    const hash = await sha256Hex(canonical(r));
    const prior = seenInBatch.get(r.report_id);
    if (prior !== undefined) {
      if (prior === hash) duplicates++;
      else rejected.push({ report_id: r.report_id, code: "id_conflict" });
      continue;
    }
    seenInBatch.set(r.report_id, hash);
    valid.push({ r, hash });
  }

  const stored = await existingHashes(db, valid.map((v) => v.r.report_id));
  const fresh = [];
  for (const v of valid) {
    const old = stored.get(v.r.report_id);
    if (old === undefined) fresh.push(v);
    else if (old === v.hash) duplicates++;
    else rejected.push({ report_id: v.r.report_id, code: "id_conflict" });
  }

  const dayBucket = "day:" + utcDay(now);
  const burstBucket = "10min:" + tenMinuteBucket(now);
  if (!exempt && fresh.length > 0) {
    const n = fresh.length;
    if ((await quotaUsed(db, "user", batch.user_id, dayBucket)) + n > QUOTA_USER_DAY) {
      throw new HttpError(429, "quota_exceeded", { scope: "user" });
    }
    if ((await quotaUsed(db, "install", batch.install_id, dayBucket)) + n > QUOTA_INSTALL_DAY) {
      throw new HttpError(429, "quota_exceeded", { scope: "install" });
    }
    if ((await quotaUsed(db, "install", batch.install_id, burstBucket)) + n > QUOTA_INSTALL_10MIN) {
      throw new HttpError(429, "quota_exceeded", { scope: "install_burst" });
    }
  }

  const quarantine = !exempt && batch.reports.length > QUARANTINE_MIN_BATCH && valid.length > 0 &&
    valid.every((v) => v.r.result === valid[0].r.result);
  const state = quarantine ? "quarantine" : "accepted";

  const statements = [
    db.prepare("INSERT OR IGNORE INTO users (user_id, token_hash, created_at) VALUES (?, ?, ?)")
      .bind(batch.user_id, tokenHash, receivedAt),
    db.prepare("INSERT INTO installs (install_id, user_id, created_at, platform) VALUES (?, ?, ?, ?) " +
      "ON CONFLICT(install_id) DO UPDATE SET user_id = excluded.user_id, platform = excluded.platform")
      .bind(batch.install_id, batch.user_id, receivedAt, batch.client.platform),
  ];
  const insertSql = "INSERT OR IGNORE INTO reports (report_id, batch_id, user_id, install_id, schema, received_at, " +
    "observed_at, romset, crc_set_hash, hash_algo, core, core_hash, core_build, result, fail_stage, first_frame_ms, " +
    "frames, archive_kind, romset_bytes, bios_state, device_json, app, client_platform, consent_commercial, state, " +
    "payload_hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)";
  const firstReport = statements.length;
  for (const { r, hash } of fresh) {
    statements.push(db.prepare(insertSql).bind(
      r.report_id, batch.batch_id, batch.user_id, batch.install_id, batch.schema, receivedAt,
      r.observed_at, r.romset, r.crc_set_hash, r.hash_algo, r.core, r.core_hash, r.core_build ?? null,
      r.result, r.fail_stage ?? null, r.first_frame_ms ?? null, r.frames ?? null, r.archive_kind ?? null,
      r.romset_bytes ?? null, r.bios_state ?? null,
      batch.consent.device && r.device ? JSON.stringify(r.device) : null,
      r.app, batch.client.platform, batch.consent.commercial ? 1 : 0, state, hash));
  }
  if (fresh.length > 0) {
    statements.push(quotaAdd(db, "user", batch.user_id, dayBucket, fresh.length));
    statements.push(quotaAdd(db, "install", batch.install_id, dayBucket, fresh.length));
    statements.push(quotaAdd(db, "install", batch.install_id, burstBucket, fresh.length));
  }
  const results = await db.batch(statements);

  let inserted = 0;
  for (let i = firstReport; i < firstReport + fresh.length; i++) inserted += results[i].meta.changes;
  duplicates += fresh.length - inserted;

  const body = {
    batch_id: batch.batch_id,
    accepted: quarantine ? 0 : inserted,
    duplicates,
    quarantined: quarantine ? inserted : 0,
    schema_max: await readSetting(db, "schema_max", SCHEMA),
    min_supported: await readSetting(db, "schema_min", SCHEMA),
  };
  if (rejected.length > 0) {
    body.rejected_total = rejected.length;
    body.rejected = rejected.slice(0, MAX_REJECTED_LISTED);
  }
  return json(202, body);
}

async function handleHealth(env) {
  const db = env.DB;
  const dayStart = utcDay(new Date()) + "T00:00:00.000Z";
  const today = await db.prepare("SELECT COUNT(*) AS reports, COUNT(DISTINCT user_id) AS users, " +
    "COUNT(DISTINCT install_id) AS installs FROM reports WHERE received_at >= ?").bind(dayStart).first();
  const total = await db.prepare("SELECT COUNT(*) AS n FROM reports").first();
  return json(200, {
    status: "ok",
    ingest: (await readSetting(db, "ingest_paused", "0")) === "1" ? "off" : "on",
    schema_min: await readSetting(db, "schema_min", SCHEMA),
    schema_max: await readSetting(db, "schema_max", SCHEMA),
    today: { reports: today.reports, users: today.users, installs: today.installs },
    total_reports: total.n,
  });
}

async function tokenHashFrom(request) {
  const auth = request.headers.get("authorization") || "";
  const m = /^Bearer\s+(\S+)$/i.exec(auth);
  if (!m) throw new HttpError(403, "bad_token");
  return sha256Hex(m[1]);
}

async function handleDeleteUser(request, env, userId) {
  const db = env.DB;
  if (!RE_USER.test(userId)) throw new HttpError(404, "user_not_found");
  const user = await db.prepare("SELECT token_hash FROM users WHERE user_id = ?").bind(userId).first();
  if (!user) throw new HttpError(404, "user_not_found");
  if ((await tokenHashFrom(request)) !== user.token_hash) throw new HttpError(403, "bad_token");
  const now = new Date().toISOString();
  const [del, inst] = await db.batch([
    db.prepare("DELETE FROM reports WHERE user_id = ?").bind(userId),
    db.prepare("UPDATE installs SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL").bind(now, userId),
    db.prepare("UPDATE users SET revoked_at = COALESCE(revoked_at, ?) WHERE user_id = ?").bind(now, userId),
  ]);
  return json(200, { deleted: del.meta.changes, revoked_installs: inst.meta.changes, kept_aggregate: true });
}

async function handleDeleteInstall(request, env, installId) {
  const db = env.DB;
  if (!RE_UUID.test(installId)) throw new HttpError(404, "install_not_found");
  const row = await db.prepare("SELECT u.token_hash AS token_hash FROM installs i JOIN users u ON u.user_id = i.user_id " +
    "WHERE i.install_id = ?").bind(installId).first();
  if (!row) throw new HttpError(404, "install_not_found");
  if ((await tokenHashFrom(request)) !== row.token_hash) throw new HttpError(403, "bad_token");
  const now = new Date().toISOString();
  const [del, inst] = await db.batch([
    db.prepare("DELETE FROM reports WHERE install_id = ?").bind(installId),
    db.prepare("UPDATE installs SET revoked_at = ? WHERE install_id = ? AND revoked_at IS NULL").bind(now, installId),
  ]);
  return json(200, { deleted: del.meta.changes, revoked_installs: inst.meta.changes, kept_aggregate: true });
}

function requireExportToken(request, env) {
  if (!env.L3_EXPORT_TOKEN) throw new HttpError(404, "not_found");
  const auth = request.headers.get("authorization") || "";
  if (auth !== "Bearer " + env.L3_EXPORT_TOKEN) throw new HttpError(403, "bad_token");
}

async function handleExportIndex(request, env) {
  requireExportToken(request, env);
  const rows = await env.DB.prepare("SELECT substr(received_at, 1, 10) AS day, COUNT(*) AS reports, " +
    "COUNT(DISTINCT user_id) AS users, COUNT(DISTINCT install_id) AS installs FROM reports " +
    "GROUP BY day ORDER BY day").all();
  return json(200, {
    keep_days: RAW_KEEP_DAYS,
    last_export_day: await readSetting(env.DB, "last_export_day", null),
    days: rows.results,
  });
}

// A stored row in the shape of PoniaIdent schema/l3-export-v1.json: no nulls, device as an object,
// received_at to the second, consent_commercial as a boolean, the export marker first.
function exportLine(row) {
  const line = { export: EXPORT_MARK };
  for (const [k, v] of Object.entries(row)) {
    if (v === null || k === "device_json") continue;
    if (k === "received_at") line[k] = v.slice(0, 19) + "Z";
    else if (k === "consent_commercial") line[k] = v === 1;
    else line[k] = v;
  }
  if (row.device_json) line.device = JSON.parse(row.device_json);
  return line;
}

async function handleExportDay(request, env, day) {
  requireExportToken(request, env);
  if (!RE_DAY.test(day || "") || Number.isNaN(Date.parse(day + "T00:00:00Z"))) throw new HttpError(400, "bad_value", { field: "day" });
  const start = day + "T00:00:00.000Z";
  const end = new Date(Date.parse(start) + 86400000).toISOString();
  const db = env.DB;
  const lines = [];
  const page = 1000;
  for (let offset = 0; ; offset += page) {
    const rows = await db.prepare("SELECT " + EXPORT_COLUMNS.join(", ") + " FROM reports " +
      "WHERE received_at >= ? AND received_at < ? ORDER BY received_at, report_id LIMIT ? OFFSET ?")
      .bind(start, end, page, offset).all();
    for (const row of rows.results) lines.push(JSON.stringify(exportLine(row)));
    if (rows.results.length < page) break;
  }
  const text = lines.length ? lines.join("\n") + "\n" : "";
  const gz = new Blob([text]).stream().pipeThrough(new CompressionStream("gzip"));
  const previous = await readSetting(db, "last_export_day", "");
  if (day > previous) {
    await db.prepare("INSERT INTO settings (key, value) VALUES ('last_export_day', ?) " +
      "ON CONFLICT(key) DO UPDATE SET value = excluded.value").bind(day).run();
  }
  return new Response(gz, {
    status: 200,
    encodeBody: "manual",
    headers: {
      "content-type": "application/x-ndjson",
      "content-encoding": "gzip",
      "content-disposition": "attachment; filename=\"" + day + ".jsonl.gz\"",
      "cache-control": "no-store",
      "x-l3-rows": String(lines.length),
    },
  });
}

// Everyone withdrawn in the last REVOKED_LIST_DAYS, so the aggregator can drop them from its
// private archive as well (rows older than the D1 window exist only there).
async function handleRevoked(request, env) {
  requireExportToken(request, env);
  const since = new Date(Date.now() - REVOKED_LIST_DAYS * 86400000).toISOString();
  const db = env.DB;
  const [users, installs] = await db.batch([
    db.prepare("SELECT user_id FROM users WHERE revoked_at IS NOT NULL AND revoked_at >= ? ORDER BY user_id").bind(since),
    db.prepare("SELECT install_id FROM installs WHERE revoked_at IS NOT NULL AND revoked_at >= ? ORDER BY install_id").bind(since),
  ]);
  return json(200, {
    since,
    users: users.results.map((r) => r.user_id),
    installs: installs.results.map((r) => r.install_id),
  });
}

// Daily cleanup. Raw rows older than RAW_KEEP_DAYS are dropped, but never a day the aggregator
// has not pulled yet: an unpulled day is kept until it is exported.
async function runCron(env) {
  const db = env.DB;
  const now = new Date();
  let cutoffDay = utcDay(new Date(now.getTime() - RAW_KEEP_DAYS * 86400000));
  const lastExport = await readSetting(db, "last_export_day", "");
  let note = "";
  if (!lastExport) {
    note = "no export yet, nothing purged";
    cutoffDay = "";
  } else if (lastExport < cutoffDay) {
    note = "purge held at last_export_day " + lastExport;
    cutoffDay = lastExport;
  }
  const statements = [];
  if (cutoffDay) {
    statements.push(db.prepare("DELETE FROM reports WHERE received_at < ?").bind(cutoffDay + "T00:00:00.000Z"));
  }
  const yesterday = utcDay(new Date(now.getTime() - 86400000));
  statements.push(db.prepare("DELETE FROM quota WHERE (bucket LIKE 'day:%' AND substr(bucket, 5) < ?) " +
    "OR (bucket LIKE '10min:%' AND substr(bucket, 7, 10) < ?)").bind(yesterday, yesterday));
  statements.push(db.prepare("INSERT INTO settings (key, value) VALUES ('last_cleanup', ?) " +
    "ON CONFLICT(key) DO UPDATE SET value = excluded.value").bind(now.toISOString() + (note ? " (" + note + ")" : "")));
  await db.batch(statements);
}

async function route(request, env) {
  const url = new URL(request.url);
  const path = url.pathname.replace(/\/+$/, "") || "/";
  const method = request.method;
  if (path === "/v1/health" && method === "GET") return handleHealth(env);
  if (path === "/v1/reports") {
    if (method !== "POST") throw new HttpError(405, "method_not_allowed");
    return handleReports(request, env);
  }
  let m = /^\/v1\/users\/([^/]+)$/.exec(path);
  if (m && method === "DELETE") return handleDeleteUser(request, env, decodeURIComponent(m[1]));
  m = /^\/v1\/installs\/([^/]+)$/.exec(path);
  if (m && method === "DELETE") return handleDeleteInstall(request, env, decodeURIComponent(m[1]));
  if (path === "/v1/export/index" && method === "GET") return handleExportIndex(request, env);
  if (path === "/v1/export" && method === "GET") return handleExportDay(request, env, url.searchParams.get("day"));
  if (path === "/v1/revoked" && method === "GET") return handleRevoked(request, env);
  throw new HttpError(404, "not_found");
}

export default {
  async fetch(request, env) {
    try {
      return await route(request, env);
    } catch (e) {
      if (e instanceof HttpError) return json(e.status, { code: e.code, ...e.extra });
      console.warn("l3 internal_error");
      return json(500, { code: "internal_error" });
    }
  },
  async scheduled(event, env, ctx) {
    ctx.waitUntil(runCron(env));
  },
};

-- L3 ingest store. Column set follows PoniaIdent docs/18 section 4, plus:
--   reports.consent_commercial  box 2 of the batch (1 = aggregated results may be used commercially)
--   reports.payload_hash  canonical hash of the report body, tells a resend from an id conflict
--   exempt                people whose uploads skip quota, rate limit and quarantine

CREATE TABLE users (
  user_id      TEXT PRIMARY KEY,
  token_hash   TEXT NOT NULL,
  created_at   TEXT NOT NULL,
  revoked_at   TEXT,
  note         TEXT
);

CREATE TABLE installs (
  install_id   TEXT PRIMARY KEY,
  user_id      TEXT NOT NULL,
  created_at   TEXT NOT NULL,
  revoked_at   TEXT,
  platform     TEXT,
  note         TEXT
);

CREATE TABLE reports (
  report_id    TEXT PRIMARY KEY,
  batch_id     TEXT NOT NULL,
  user_id      TEXT NOT NULL,
  install_id   TEXT NOT NULL,
  schema       TEXT NOT NULL,
  received_at  TEXT NOT NULL,
  observed_at  TEXT,
  romset       TEXT NOT NULL,
  crc_set_hash TEXT NOT NULL,
  hash_algo    TEXT NOT NULL,
  core         TEXT NOT NULL,
  core_hash    TEXT,
  core_build   TEXT,
  result       TEXT NOT NULL,
  fail_stage   TEXT,
  first_frame_ms INTEGER,
  frames       INTEGER,
  archive_kind TEXT,
  romset_bytes INTEGER,
  bios_state   TEXT,
  device_json  TEXT,
  app          TEXT NOT NULL,
  client_platform TEXT,
  consent_commercial INTEGER NOT NULL DEFAULT 0,
  state        TEXT NOT NULL DEFAULT 'accepted',
  payload_hash TEXT NOT NULL
);

CREATE INDEX reports_key     ON reports(romset, crc_set_hash, core, core_hash);
CREATE INDEX reports_user    ON reports(user_id, received_at);
CREATE INDEX reports_install ON reports(install_id, received_at);
CREATE INDEX reports_recv    ON reports(received_at);

CREATE TABLE quota (
  scope      TEXT NOT NULL,
  scope_id   TEXT NOT NULL,
  bucket     TEXT NOT NULL,
  reports    INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (scope, scope_id, bucket)
);

CREATE TABLE settings (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE exempt (
  user_id    TEXT PRIMARY KEY,
  note       TEXT,
  created_at TEXT NOT NULL
);

INSERT INTO settings (key, value) VALUES
  ('ingest_paused', '0'),
  ('schema_min', 'poniaident.l3/1'),
  ('schema_max', 'poniaident.l3/1');

// Contract check: the Worker's hand-written validation must agree with PoniaIdent's JSON Schema.
// Each case is validated by ajv against the schema file and posted to the Worker; a batch is
// "valid" for the Worker when it answers 202 with nothing rejected.
// Usage: node test/contract.mjs --schema PATH [--base URL]

import { readFileSync } from "node:fs";
import { createHash, randomBytes, randomUUID } from "node:crypto";
import zlib from "node:zlib";
import Ajv2020 from "ajv/dist/2020.js";

const argv = process.argv.slice(2);
const opt = (name, fallback) => {
  const i = argv.indexOf("--" + name);
  return i >= 0 ? argv[i + 1] : fallback;
};
const schemaPath = opt("schema");
const base = opt("base", "http://127.0.0.1:8787");
if (!schemaPath) {
  console.error("--schema PATH is required (PoniaIdent schema/l3-report-v1.json)");
  process.exit(2);
}

const ajv = new Ajv2020({ allErrors: false, strict: false });
const validate = ajv.compile(JSON.parse(readFileSync(schemaPath, "utf8")));
const fixture = JSON.parse(readFileSync(new URL("./fixture.json", import.meta.url), "utf8"));

const CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ";
const newUser = () => "u_" + [...randomBytes(26)].map((b) => CROCKFORD[b % 32]).join("");

// Fresh ids per case so no case is answered as a duplicate of another.
function fresh(mutate) {
  const b = structuredClone(fixture);
  b.batch_id = randomUUID();
  b.user_id = newUser();
  b.install_id = randomUUID();
  for (const r of b.reports) r.report_id = randomUUID();
  mutate(b);
  return b;
}

const cases = [
  ["fixture", () => {}],
  ["no user_id", (b) => delete b.user_id],
  ["path in report", (b) => (b.reports[0].path = "C:/roms/sf2ce.zip")],
  ["upload false", (b) => (b.consent.upload = false)],
  ["device without consent", (b) => (b.consent.device = false)],
  ["device without consent, no device", (b) => { b.consent.device = false; for (const r of b.reports) delete r.device; }],
  ["unknown hash_algo", (b) => (b.reports[0].hash_algo = "md5@1")],
  ["archive hash_algo", (b) => (b.reports[0].hash_algo = "crc32-archive-sorted-sha256-16@1")],
  ["uppercase core_hash", (b) => (b.reports[0].core_hash = "B71E0C44A9D2F358")],
  ["observed_at without offset", (b) => (b.reports[0].observed_at = "2026-12-25T21:04:11")],
  ["ram_gb as string", (b) => (b.reports[0].device.ram_gb = "32")],
  ["romset with dot", (b) => (b.reports[0].romset = "sf2ce.zip")],
  ["extra client field", (b) => (b.client.hostname = "pc")],
  ["bad platform", (b) => (b.client.platform = "ios")],
  ["no reports", (b) => (b.reports = [])],
  ["core_build too long", (b) => (b.reports[0].core_build = "x".repeat(65))],
];

let failed = 0;
for (const [name, mutate] of cases) {
  const b = fresh(mutate);
  const schemaOk = validate(b);
  const res = await fetch(base + "/v1/reports", {
    method: "POST",
    headers: {
      "content-type": "application/json; charset=utf-8",
      "content-encoding": "gzip",
      "x-ponia-token-hash": createHash("sha256").update(randomBytes(32)).digest("hex"),
    },
    body: zlib.gzipSync(JSON.stringify(b)),
  });
  const body = await res.json();
  const workerOk = res.status === 202 && !body.rejected;
  const same = schemaOk === workerOk;
  if (!same) failed++;
  console.log((same ? "PASS " : "FAIL ") + "contract: " + name + "  schema=" + schemaOk + " worker=" + workerOk +
    (same ? "" : "  " + res.status + " " + JSON.stringify(body)));
}
// Every exported line must validate against schema/l3-export-v1.json (next to the report schema).
const exportToken = process.env.L3_EXPORT_TOKEN;
const exportSchemaPath = schemaPath.replace(/l3-report-v1\.json$/, "l3-export-v1.json");
let exportChecked = false;
try {
  const exportSchema = JSON.parse(readFileSync(exportSchemaPath, "utf8"));
  if (exportToken) {
    const ajvExport = new Ajv2020({ strict: false });
    ajvExport.addSchema(JSON.parse(readFileSync(schemaPath, "utf8")), "l3-report-v1.json");
    const validateLine = ajvExport.compile(exportSchema);
    const day = new Date().toISOString().slice(0, 10);
    const res = await fetch(base + "/v1/export?day=" + day, { headers: { authorization: "Bearer " + exportToken } });
    const raw = Buffer.from(await res.arrayBuffer());
    const text = raw[0] === 0x1f && raw[1] === 0x8b ? zlib.gunzipSync(raw).toString("utf8") : raw.toString("utf8");
    const lines = text.split("\n").filter((l) => l.trim());
    const invalid = lines.filter((l) => !validateLine(JSON.parse(l)));
    exportChecked = true;
    if (res.status !== 200 || lines.length === 0 || invalid.length) {
      failed++;
      console.log("FAIL contract: export lines vs l3-export-v1.json  status=" + res.status + " lines=" + lines.length +
        " invalid=" + invalid.length + (invalid.length ? "  " + JSON.stringify(validateLine.errors) : ""));
    } else {
      console.log("PASS contract: " + lines.length + " export lines vs l3-export-v1.json");
    }
  }
} catch (e) {
  if (e.code !== "ENOENT") throw e;
}
if (!exportChecked) console.log("SKIP contract: export check (no L3_EXPORT_TOKEN or no l3-export-v1.json)");

console.log(failed ? "\n" + failed + " contract case(s) disagree" : "\ncontract: schema and worker agree");
process.exit(failed ? 1 : 0);

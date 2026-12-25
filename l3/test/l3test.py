#!/usr/bin/env python3
"""Acceptance cases for the L3 ingest Worker (PoniaIdent docs/18 section 11, plus extras).

Usage: l3test.py --base URL --d1 local|remote [--export-token TOKEN]
Cases that read or change D1 directly go through `npx wrangler d1 execute`.
Only the Python standard library is used.
"""

import argparse
import gzip
import hashlib
import json
import os
import secrets
import subprocess
import sys
import urllib.error
import urllib.request
import uuid
from datetime import datetime

CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
HERE = os.path.dirname(os.path.abspath(__file__))
L3_DIR = os.path.dirname(HERE)

args = None
failures = []


def new_user():
    return "u_" + "".join(secrets.choice(CROCKFORD) for _ in range(26))


def new_token():
    token = secrets.token_urlsafe(32)
    return token, hashlib.sha256(token.encode()).hexdigest()


def now_local():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def report(**over):
    r = {
        "report_id": str(uuid.uuid4()),
        "observed_at": now_local(),
        "romset": "sf2ce",
        "crc_set_hash": secrets.token_hex(8),
        "hash_algo": "crc32-sorted-sha256-16@1",
        "core": "fbneo",
        "core_hash": secrets.token_hex(8),
        "result": "ok",
        "app": "PoniaMDM/0.9.1",
    }
    r.update(over)
    return r


def batch(user_id, reports, install_id=None, device=True, **over):
    b = {
        "schema": "poniaident.l3/1",
        "batch_id": str(uuid.uuid4()),
        "user_id": user_id,
        "install_id": install_id or str(uuid.uuid4()),
        "client": {"app": "PoniaMDM/0.9.1", "platform": "windows", "locale": "zh-TW"},
        "consent": {"upload": True, "device": device, "commercial": True},
        "reports": reports,
    }
    b.update(over)
    return b


def request(method, path, body=None, headers=None):
    data = None
    h = dict(headers or {})
    if body is not None:
        data = gzip.compress(json.dumps(body).encode()) if not isinstance(body, bytes) else body
        h.setdefault("Content-Type", "application/json; charset=utf-8")
        h.setdefault("Content-Encoding", "gzip")
        h.setdefault("X-Ponia-Client", "PoniaMDM/0.9.1")
    req = urllib.request.Request(args.base + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
            status = r.status
            ctype = r.headers.get("content-type", "")
    except urllib.error.HTTPError as e:
        raw = e.read()
        status = e.code
        ctype = e.headers.get("content-type", "")
    if ctype.startswith("application/json"):
        return status, json.loads(raw)
    return status, raw


def post(b, token_hash, extra=None):
    h = {"X-Ponia-Token-Hash": token_hash} if token_hash else {}
    h.update(extra or {})
    return request("POST", "/v1/reports", b, h)


def d1(sql):
    out = subprocess.run(
        ["npx", "wrangler", "d1", "execute", "ponia_l3", "--" + args.d1, "--json", "--command", sql],
        cwd=L3_DIR, capture_output=True, text=True, check=True)
    return json.loads(out.stdout)[0]["results"]


def total_reports():
    return request("GET", "/v1/health")[1]["total_reports"]


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  " + str(detail)))
    if not cond:
        failures.append(name)


def main():
    global args
    p = argparse.ArgumentParser()
    p.add_argument("--base", default="http://127.0.0.1:8787")
    p.add_argument("--d1", choices=["local", "remote"], default="local")
    p.add_argument("--export-token", default=os.environ.get("L3_EXPORT_TOKEN", ""))
    args = p.parse_args()

    # 1 three normal reports
    u1, (t1, h1) = new_user(), new_token()
    before = total_reports()
    b1 = batch(u1, [report(), report(result="fail", fail_stage="load"), report(result="partial")])
    s, r = post(b1, h1)
    check("01 three reports accepted", s == 202 and r["accepted"] == 3, (s, r))
    check("01 health total +3", total_reports() == before + 3)

    # 2 identical resend
    s, r = post(b1, h1)
    check("02 resend is duplicate", s == 202 and r["accepted"] == 0 and r["duplicates"] == 3, (s, r))
    check("02 row count unchanged", total_reports() == before + 3)

    # 3 missing schema
    b = batch(u1, [report()])
    del b["schema"]
    s, r = post(b, h1)
    check("03 missing schema", s == 400 and r.get("code") == "schema_unsupported", (s, r))

    # 4 unknown report field
    s, r = post(batch(u1, [report(foo=1)]), h1)
    check("04 unknown field named", s == 400 and r.get("code") == "unknown_field" and r.get("field", "").endswith("foo"), (s, r))

    # 5 daily user quota across installs (each install stays under its own limits)
    u5, (t5, h5) = new_user(), new_token()
    ok = True
    for i in range(5):
        inst = str(uuid.uuid4())
        for _ in range(2):
            reps = [report(result=("ok" if k % 2 else "fail")) for k in range(500)]
            s, r = post(batch(u5, reps, install_id=inst), h5)
            ok = ok and s == 202 and r["accepted"] == 500
    check("05 first 5000 accepted", ok)
    s, r = post(batch(u5, [report()]), h5)
    check("05 report 5001 refused", s == 429 and r.get("code") == "quota_exceeded", (s, r))
    n = d1("SELECT COUNT(*) AS n FROM reports WHERE user_id = '%s'" % u5)[0]["n"]
    check("05 earlier reports kept", n == 5000, n)

    # 6 one person, two installs
    u6, (t6, h6) = new_user(), new_token()
    ia, ib = str(uuid.uuid4()), str(uuid.uuid4())
    s1, r1 = post(batch(u6, [report() for _ in range(3)], install_id=ia), h6)
    s2, r2 = post(batch(u6, [report() for _ in range(3)], install_id=ib), h6)
    rows = d1("SELECT install_id, user_id FROM installs WHERE install_id IN ('%s','%s')" % (ia, ib))
    check("06 two installs, one person", s1 == 202 and s2 == 202 and len(rows) == 2 and all(x["user_id"] == u6 for x in rows), rows)

    # 7 malformed user_id
    s, r = post(batch("u_ABCDEFGHJK", [report()]), h1)
    check("07 short user_id", s == 400 and r.get("code") == "bad_value", (s, r))

    # 8 withdraw a person with the right token
    u8, (t8, h8) = new_user(), new_token()
    post(batch(u8, [report() for _ in range(2)]), h8)
    post(batch(u8, [report()]), h8)
    s, r = request("DELETE", "/v1/users/" + u8, headers={"Authorization": "Bearer " + t8})
    left = d1("SELECT COUNT(*) AS n FROM reports WHERE user_id = '%s'" % u8)[0]["n"]
    live = d1("SELECT COUNT(*) AS n FROM installs WHERE user_id = '%s' AND revoked_at IS NULL" % u8)[0]["n"]
    check("08 withdraw deletes everything", s == 200 and r["deleted"] == 3 and r["revoked_installs"] == 2 and left == 0 and live == 0, (s, r, left, live))
    s, r = post(batch(u8, [report()]), h8)
    check("08b withdrawn person cannot upload", s == 403 and r.get("code") == "user_revoked", (s, r))

    # 9 wrong token
    s, r = request("DELETE", "/v1/users/" + u1, headers={"Authorization": "Bearer wrong"})
    check("09 wrong token", s == 403 and r.get("code") == "bad_token", (s, r))

    # 10 ingest paused
    d1("UPDATE settings SET value = '1' WHERE key = 'ingest_paused'")
    s, r = post(batch(u1, [report()]), h1)
    d1("UPDATE settings SET value = '0' WHERE key = 'ingest_paused'")
    check("10 paused", s == 503 and r.get("code") == "ingest_paused", (s, r))

    # 11 same install, identity reset
    ua, (ta, ha) = new_user(), new_token()
    ub, (tb, hb) = new_user(), new_token()
    inst = str(uuid.uuid4())
    old = report()
    post(batch(ua, [old], install_id=inst), ha)
    s, r = post(batch(ub, [report()], install_id=inst), hb)
    owner = d1("SELECT user_id FROM installs WHERE install_id = '%s'" % inst)[0]["user_id"]
    kept = d1("SELECT user_id FROM reports WHERE report_id = '%s'" % old["report_id"])[0]["user_id"]
    check("11 install moves to the new person", s == 202 and owner == ub and kept == ua, (s, owner, kept))

    # 12 device sent without consent
    reps = [report(), report(device={"cpu": "x", "ram_gb": 8}), report()]
    s, r = post(batch(u1, reps, device=False), h1)
    check("12 only the device row refused", s == 202 and r["accepted"] == 2 and r.get("rejected", [{}])[0].get("code") == "bad_value", (s, r))

    # 13 archive hash algorithm
    s, r = post(batch(u1, [report(hash_algo="crc32-archive-sorted-sha256-16@1")]), h1)
    check("13 archive hash accepted", s == 202 and r["accepted"] == 1, (s, r))

    # 14 docs/19 fixture as is (a rerun on the same database reports duplicates)
    with open(os.path.join(HERE, "fixture.json"), encoding="utf-8") as f:
        fixture = json.load(f)
    s, r = post(fixture, new_token()[1])
    check("14 fixture", s == 202 and r["accepted"] + r["duplicates"] == 2 and "rejected" not in r, (s, r))

    # 15 token hash header is required
    s, r = post(batch(u1, [report()]), None)
    check("15 token hash required", s == 400 and r.get("field") == "X-Ponia-Token-Hash", (s, r))

    # 16 quarantine: big batch, every result identical
    uq, (tq, hq) = new_user(), new_token()
    s, r = post(batch(uq, [report() for _ in range(201)]), hq)
    check("16 uniform batch quarantined", s == 202 and r["quarantined"] == 201 and r["accepted"] == 0, (s, r))

    # 17 exempt person skips quarantine
    ue, (te, he) = new_user(), new_token()
    d1("INSERT INTO exempt (user_id, note, created_at) VALUES ('%s', 'test', '%s')" % (ue, now_local()))
    s, r = post(batch(ue, [report() for _ in range(201)]), he)
    check("17 exempt not quarantined", s == 202 and r["accepted"] == 201, (s, r))
    d1("DELETE FROM exempt WHERE user_id = '%s'" % ue)

    # 18 withdraw one install
    s, r = request("DELETE", "/v1/installs/" + ia, headers={"Authorization": "Bearer " + t6})
    check("18 withdraw one install", s == 200 and r["deleted"] == 3 and r["revoked_installs"] == 1, (s, r))

    # 21 box 2 is stored per report
    uc, (tc, hc) = new_user(), new_token()
    yes, no = report(), report()
    post(batch(uc, [yes]), hc)
    b_no = batch(uc, [no])
    b_no["consent"]["commercial"] = False
    post(b_no, hc)
    rows = {x["report_id"]: x["consent_commercial"] for x in d1(
        "SELECT report_id, consent_commercial FROM reports WHERE user_id = '%s'" % uc)}
    check("21 consent_commercial stored", rows.get(yes["report_id"]) == 1 and rows.get(no["report_id"]) == 0, rows)

    # 19 export for the aggregator
    if args.export_token:
        auth = {"Authorization": "Bearer " + args.export_token}
        s, idx = request("GET", "/v1/export/index", headers=auth)
        day = idx["days"][-1]["day"] if s == 200 and idx.get("days") else None
        s2, blob = request("GET", "/v1/export?day=%s" % day, headers=auth) if day else (0, b"")
        lines = gzip.decompress(blob).decode().splitlines() if s2 == 200 else []
        first = json.loads(lines[0]) if lines else {}
        check("19 export day", s2 == 200 and len(lines) == idx["days"][-1]["reports"] and "user_id" in first, (s, s2, len(lines)))
        exported = {json.loads(l)["report_id"]: json.loads(l).get("consent_commercial") for l in lines}
        check("21 consent_commercial exported", exported.get(yes["report_id"]) is True and exported.get(no["report_id"]) is False)
        bad = [l for l in map(json.loads, lines) if l.get("export") != "poniaident.l3-export/1" or None in l.values()
               or "device_json" in l or not l["received_at"].endswith("Z") or len(l["received_at"]) != 20]
        check("19 export lines follow l3-export-v1", not bad, bad[:1])
        s, r = request("GET", "/v1/export/index", headers={"Authorization": "Bearer wrong"})
        check("19 export needs its token", s == 403, (s, r))

        # 22 withdrawal list for the aggregator's private archive
        s, rv = request("GET", "/v1/revoked", headers=auth)
        ok = s == 200 and u8 in rv.get("users", []) and ia in rv.get("installs", []) and u1 not in rv.get("users", [])
        check("22 revoked lists withdrawn people and machines", ok, (s, rv))
        s, r = request("GET", "/v1/revoked", headers={"Authorization": "Bearer wrong"})
        check("22 revoked needs the export token", s == 403, (s, r))
    else:
        print("SKIP 19 export (no --export-token)")

    print("\n%d failed" % len(failures) if failures else "\nall passed")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()

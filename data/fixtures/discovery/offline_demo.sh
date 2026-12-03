#!/bin/sh
# What: the offline acceptance demo of job discovery, as calls to a running API.
# Why: shows the whole path with synthetic fixtures only: results labelled as fixture, alert
#      emails of all three portals imported once, a duplicate merged, a role saved, its
#      application link opened without the card becoming "Applied", then the confirmation.
# Run: start the API in offline mode on a throwaway data folder (docs/DISCOVERY.md), then
#        sh data/fixtures/discovery/offline_demo.sh
#      API=http://127.0.0.1:<port>/api/v1 chooses another address. Needs curl and python3.
# Used by: docs/DISCOVERY.md ("Offline acceptance demo").
set -eu
API=${API:-http://127.0.0.1:8765/api/v1}
JAR=$(mktemp)
trap 'rm -f "$JAR"' EXIT

call() {
    curl -sS -b "$JAR" -c "$JAR" -H 'X-Requested-With: jobcopilot' \
        -H 'Content-Type: application/json' "$@"
}
# pick '<python expression over d>': print one value of the JSON answer on stdin.
pick() {
    python3 -c 'import json, sys; d = json.load(sys.stdin); print(eval(sys.argv[1]))' "$1"
}

call -X POST "$API/auth/register" \
    -d '{"email":"demo@example.com","password":"correct horse battery"}' >/dev/null

echo "1. Source setup (access per provider, fixture or live):"
call "$API/discovery/sources" |
    pick '[(s["id"], s["access"], s["data_origin"]) for s in d["sources"]]'
call -X POST "$API/discovery/sources/greenhouse/boards" -d '{"board_token":"nordlicht"}' |
    pick '"   company board added: " + d["coverage"]'

echo "2. Example search (a background run, polled until it is finished):"
CRITERIA=$(call "$API/discovery/example-search" | pick 'json.dumps(d["criteria"])')
RUN=$(call -X POST "$API/discovery/searches" -d "{\"criteria\": $CRITERIA}" | pick 'd["id"]')
until call "$API/runs/$RUN" | pick 'd["status"]' | grep -qv -e queued -e running; do
    python3 -c 'import time; time.sleep(0.2)'
done
call "$API/runs/$RUN" | pick '(d["status"], d["result"]["query"],
    "data_origin=" + d["result"]["data_origin"], "total=%d" % d["result"]["total"],
    d["result"]["enabled_sources"])'
LISTING=$(call "$API/runs/$RUN" | pick 'd["result"]["results"][0]["listing"]["id"]')

echo "3. Alert emails of all three portals (each needs its own opt-in), imported twice:"
for portal in linkedin stepstone xing; do
    call -X PUT "$API/discovery/sources/$portal/alerts" -d '{"enabled":true}' >/dev/null
done
call -X POST "$API/discovery/alerts/import-fixtures" -d '{}' |
    pick '[(r["portal"], r["status"], r["created"], r["updated"]) for r in d["results"]]'
call -X POST "$API/discovery/alerts/import-fixtures" -d '{}' |
    pick '"   second import: " + str(sorted({r["status"] for r in d["results"]}))'

echo "4. The same role from five sources is one card:"
call "$API/discovery/listings/$LISTING" | pick '(d["title"], d["company"],
    "sources=%d" % d["group_size"], sorted(o["provider"] for o in d["other_sources"]))'

echo "5. Save it to the board:"
call -X POST "$API/discovery/listings/$LISTING/save" | pick '("job_id=%d" % d["job_id"],
    "board=" + d["board_status"], "posting text: %d characters" % d["posting_text_chars"])'

echo "6. Open the application link (the card must still be 'saved'):"
call -X POST "$API/discovery/listings/$LISTING/apply-link" |
    pick '(d["url"], "board=" + d["listing"]["actions"]["board_status"])'

echo "7. Confirm the application (only now the card moves):"
call -X POST "$API/discovery/listings/$LISTING/confirm-applied" |
    pick '(d["from_status"], "->", d["to_status"], d["reason"])'

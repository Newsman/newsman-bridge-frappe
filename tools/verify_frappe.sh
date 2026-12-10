#!/usr/bin/env bash
# Runs the tests of the Frappe app on a NEW ERPNext site with a company, in Docker.
#
#     tools/verify_frappe.sh
#
# Uses the images frappe/erpnext:v16, mariadb:12.3 and redis:alpine. The SDK is built from
# ../newsman-sdk-python (git clone https://github.com/Newsman/newsman-sdk-python beside this
# folder) and installed in the bench's Python with the app. Everything it starts
# (a network, three containers) is removed at the end. Set KEEP=1 to keep them for a look.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
sdk="$(cd "${root}/../newsman-sdk-python" && pwd)"
name="newsman-verify-frappe"
site="verify.local"
bench="/home/frappe/frappe-bench"
work="$(mktemp -d)"

remove_containers() {
    docker rm -f "${name}-bench" "${name}-db" "${name}-redis" >/dev/null 2>&1 || true
    docker network rm "${name}" >/dev/null 2>&1 || true
}
cleanup() {
    [ "${KEEP:-0}" = "1" ] || remove_containers
    rm -rf "${work}"
}
trap cleanup EXIT
remove_containers

(cd "${sdk}" && uv build --wheel --out-dir "${work}" >/dev/null 2>&1)
mkdir "${work}/newsman_connector"
cp -r "${root}/pyproject.toml" "${root}/README.md" "${root}/license.txt" "${root}/newsman_connector" \
    "${work}/newsman_connector/"
cp "${root}/tools/frappe_assets_manifest.py" "${work}/"
rm -rf "${work}/newsman_connector/.ruff_cache"

docker network create "${name}" >/dev/null
docker run -d --name "${name}-db" --network "${name}" -e MARIADB_ROOT_PASSWORD=root \
    mariadb:12.3 --character-set-server=utf8mb4 --collation-server=utf8mb4_unicode_ci \
    >/dev/null
docker run -d --name "${name}-redis" --network "${name}" redis:alpine >/dev/null
docker run -d --name "${name}-bench" --network "${name}" --entrypoint sleep \
    frappe/erpnext:v16 infinity >/dev/null
until docker exec "${name}-db" mariadb-admin ping -uroot -proot >/dev/null 2>&1; do sleep 1; done

docker cp "${work}/." "${name}-bench:/tmp/newsman/"
docker exec -u root "${name}-bench" chown -R "$(docker exec "${name}-bench" id -u):$(docker exec "${name}-bench" id -g)" /tmp/newsman

run() { docker exec -w "${bench}" "${name}-bench" bash -c "$1"; }

run "bench set-config -g db_host ${name}-db \
    && bench set-config -g redis_cache redis://${name}-redis:6379 \
    && bench set-config -g redis_queue redis://${name}-redis:6379 \
    && bench set-config -g redis_socketio redis://${name}-redis:6379"
run "mv /tmp/newsman/newsman_connector apps/ \
    && env/bin/pip install -q /tmp/newsman/*.whl \
    && env/bin/pip install -q -e apps/newsman_connector --no-deps \
    && sed -i -e '\$a\\' sites/apps.txt \
    && (grep -qx newsman_connector sites/apps.txt || echo newsman_connector >> sites/apps.txt)"
echo "== New site with ERPNext (a few minutes)"
run "bench new-site ${site} --db-root-password root --admin-password admin \
    --install-app erpnext >/dev/null 2>&1"
run "bench --site ${site} install-app newsman_connector"
echo "== ERPNext setup wizard, with a test company"
wizard='{"args": {"language": "English", "country": "Romania", "timezone": "Europe/Bucharest",
  "currency": "RON", "full_name": "Verify Admin", "email": "verify-admin@newsman.dev",
  "password": "verify-admin-1", "company_name": "Nzm Verify SRL", "company_abbr": "NV",
  "chart_of_accounts": "Standard", "fy_start_date": "2026-01-01", "fy_end_date": "2026-12-31"}}'
run "bench --site ${site} set-config allow_tests true \
    && bench --site ${site} execute frappe.desk.page.setup_wizard.setup_wizard.setup_complete \
    --kwargs '${wizard}' 2>&1 | tail -n 1"
echo "== Tests"
run "python3 /tmp/newsman/frappe_assets_manifest.py >/dev/null \
    && bench --site ${site} run-tests --app newsman_connector 2>&1 \
    | grep -E '^(ERROR|FAIL):|^Ran |^OK|^FAILED'"

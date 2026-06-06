#!/usr/bin/env bash
# Remote PG ops helper —— 在中控机起 TimescaleDB 容器并验证。
#
# 中控机 Docker 20.10 没有 compose 插件,所以这里走纯 `docker run`,
# compose.yml 仍保留在 deploy/postgres/ 作为参考/未来其它机器用。
#
# 用法:
#   scripts/remote_pg.sh push          # rsync deploy/postgres + pg_schema.sql + .env 到中控机
#   scripts/remote_pg.sh up            # docker run -d (健康等待)
#   scripts/remote_pg.sh down          # docker rm -f (保留数据卷目录)
#   scripts/remote_pg.sh status        # 容器 + 健康状态
#   scripts/remote_pg.sh logs          # docker logs -f
#   scripts/remote_pg.sh psql [SQL...] # 进 psql 或执行单条 SQL
#   scripts/remote_pg.sh apply-schema  # 把 pg_schema.sql 灌进 PG (幂等)
#   scripts/remote_pg.sh verify        # hypertable + 策略 + 写入回读
#   scripts/remote_pg.sh purge         # docker rm -f + rm -rf $PG_DATA_DIR (危险)
#
# 配置: .env.remote (SSH) + .env.remote.pg (PG 凭据,gitignore)
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/.." && pwd)

usage() { sed -n '2,/^set -/p' "$0" | sed 's/^# \{0,1\}//' | sed '$d'; exit "${1:-0}"; }
case "${1:-}" in -h|--help|help|"") usage 0;; esac

ENV_FILE="$REPO/.env.remote"
ENV_PG_FILE="$REPO/.env.remote.pg"
[[ -f "$ENV_FILE" ]]    || { echo "[FAIL] $ENV_FILE not found" >&2; exit 1; }
[[ -f "$ENV_PG_FILE" ]] || { echo "[FAIL] $ENV_PG_FILE not found (cp deploy/postgres/env.example $ENV_PG_FILE)" >&2; exit 1; }
# shellcheck disable=SC1090
source "$ENV_FILE"
# shellcheck disable=SC1090
source "$ENV_PG_FILE"

: "${REMOTE_HOST:?}"; : "${REMOTE_USER:?}"; : "${REMOTE_PATH:?}"
: "${PG_DB:?}"; : "${PG_USER:?}"; : "${PG_PASSWORD:?}"; : "${PG_DATA_DIR:?}"
PG_PORT="${PG_PORT:-5432}"
PG_IMAGE="timescale/timescaledb:latest-pg16"
PG_CONTAINER="dut-pulse-pg"
SSH_TARGET="$REMOTE_USER@$REMOTE_HOST"
REMOTE_PG_DIR="$REMOTE_PATH/deploy/postgres"

log()  { printf '[%s] %s\n' "$(date '+%H:%M:%S')" "$*"; }
fail() { printf '[FAIL] %s\n' "$*" >&2; exit 1; }

remote_run()     { ssh "$SSH_TARGET" "$*"; }
remote_run_tty() { ssh -t "$SSH_TARGET" "$*"; }

cmd_push() {
    log "rsync deploy/postgres + pg_schema.sql -> $SSH_TARGET:$REMOTE_PG_DIR/"
    local tmp; tmp=$(mktemp); trap "rm -f $tmp" EXIT
    cp "$ENV_PG_FILE" "$tmp"
    ssh "$SSH_TARGET" "mkdir -p $REMOTE_PG_DIR"
    rsync -avz "$REPO/deploy/postgres/docker-compose.yml" "$SSH_TARGET:$REMOTE_PG_DIR/"
    rsync -avz "$tmp" "$SSH_TARGET:$REMOTE_PG_DIR/.env"
    rsync -avz "$REPO/backend/repo/pg_schema.sql" "$SSH_TARGET:$REMOTE_PG_DIR/pg_schema.sql"
    log "push OK"
}

cmd_up() {
    cmd_push
    log "ensure data dir exists: $PG_DATA_DIR"
    remote_run "mkdir -p $PG_DATA_DIR"

    # 已存在则跳过创建 (幂等)。
    local cur
    cur=$(remote_run "docker ps -a --filter name=^${PG_CONTAINER}\$ --format '{{.Names}}|{{.Status}}' || true")
    if [[ -n "$cur" ]]; then
        log "container exists: $cur — start if stopped"
        remote_run "docker start $PG_CONTAINER >/dev/null"
    else
        # 镜像就绪检查: 本地有就跳过 pull (中控机 Docker Hub 可能不通)。
        local has_image
        has_image=$(remote_run "docker image inspect $PG_IMAGE >/dev/null 2>&1 && echo yes || echo no")
        if [[ "$has_image" == "no" ]]; then
            log "image $PG_IMAGE not present locally; attempting pull (may fail if registry unreachable)"
            remote_run "docker pull $PG_IMAGE" || fail "image not available; load it via 'docker load' from a local tarball first"
        else
            log "image $PG_IMAGE already present"
        fi
        log "docker run -d $PG_CONTAINER"
        # 单引号包裹,远端不展开;PG_PASSWORD 通过 -e 传入,记得在远端 sh -c 内安全引用。
        remote_run "docker run -d \
            --name $PG_CONTAINER \
            --restart unless-stopped \
            -p 127.0.0.1:${PG_PORT}:5432 \
            -e POSTGRES_DB='$PG_DB' \
            -e POSTGRES_USER='$PG_USER' \
            -e POSTGRES_PASSWORD='$PG_PASSWORD' \
            -e TS_TUNE_MEMORY='${TS_TUNE_MEMORY:-4GB}' \
            -e TS_TUNE_NUM_CPUS='${TS_TUNE_NUM_CPUS:-2}' \
            -v $PG_DATA_DIR:/var/lib/postgresql/data \
            --log-opt max-size=20m --log-opt max-file=5 \
            --health-cmd='pg_isready -U $PG_USER -d $PG_DB' \
            --health-interval=10s --health-timeout=5s --health-retries=6 \
            $PG_IMAGE >/dev/null"
    fi

    log "wait for healthy ..."
    for i in $(seq 1 30); do
        local s
        s=$(remote_run "docker inspect -f '{{.State.Health.Status}}' $PG_CONTAINER 2>/dev/null || echo none")
        case "$s" in
            healthy)        log "container healthy"; return 0;;
            starting|none|"") sleep 2;;
            unhealthy)      remote_run "docker logs --tail=80 $PG_CONTAINER" >&2; fail "container unhealthy";;
            *) sleep 2;;
        esac
    done
    remote_run "docker logs --tail=80 $PG_CONTAINER" >&2
    fail "container did not become healthy in 60s"
}

cmd_down() {
    remote_run "docker rm -f $PG_CONTAINER 2>/dev/null || true"
    log "container removed (data dir preserved at $PG_DATA_DIR)"
}

cmd_purge() {
    cmd_down
    log "PURGE data dir: $PG_DATA_DIR"
    remote_run "rm -rf $PG_DATA_DIR && mkdir -p $PG_DATA_DIR"
    log "purged"
}

cmd_status() {
    remote_run "docker ps -a --filter name=^${PG_CONTAINER}\$ --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'"
}

cmd_logs() { remote_run_tty "docker logs -f --tail=200 $PG_CONTAINER"; }

cmd_psql() {
    if [[ $# -eq 0 ]]; then
        remote_run_tty "docker exec -it -e PGPASSWORD='$PG_PASSWORD' $PG_CONTAINER psql -U $PG_USER -d $PG_DB"
    else
        local sql="$*"
        remote_run "docker exec -e PGPASSWORD='$PG_PASSWORD' $PG_CONTAINER psql -U $PG_USER -d $PG_DB -v ON_ERROR_STOP=1 -c \"$sql\""
    fi
}

cmd_apply_schema() {
    log "apply pg_schema.sql -> $PG_DB"
    remote_run "docker cp $REMOTE_PG_DIR/pg_schema.sql $PG_CONTAINER:/tmp/pg_schema.sql && \
                docker exec -e PGPASSWORD='$PG_PASSWORD' $PG_CONTAINER \
                  psql -U $PG_USER -d $PG_DB -v ON_ERROR_STOP=1 -f /tmp/pg_schema.sql"
    log "apply OK"
}

cmd_verify() {
    log "1/4 TimescaleDB extension"
    cmd_psql "SELECT extname, extversion FROM pg_extension WHERE extname='timescaledb';"

    log "2/4 samples is hypertable"
    cmd_psql "SELECT hypertable_schema, hypertable_name, num_dimensions FROM timescaledb_information.hypertables WHERE hypertable_name='samples';"

    log "3/4 retention + compression policies"
    cmd_psql "SELECT job_id, application_name, schedule_interval, hypertable_name FROM timescaledb_information.jobs WHERE hypertable_name='samples' ORDER BY job_id;"

    log "4/4 write/read smoke"
    cmd_psql "DELETE FROM hosts WHERE ssh_target='__pg_smoke__';"
    cmd_psql "INSERT INTO hosts(hostname, ssh_target, created_at, updated_at) VALUES ('smoke', '__pg_smoke__', extract(epoch from now())::BIGINT, extract(epoch from now())::BIGINT);"
    cmd_psql "INSERT INTO samples(host_id, ts, reachable, state) SELECT id, extract(epoch from now())::BIGINT, TRUE, 'FREE' FROM hosts WHERE ssh_target='__pg_smoke__';"
    cmd_psql "SELECT s.ts, s.state, s.reachable, h.hostname FROM samples s JOIN hosts h ON h.id=s.host_id WHERE h.ssh_target='__pg_smoke__';"
    cmd_psql "DELETE FROM hosts WHERE ssh_target='__pg_smoke__';"

    log "verify OK"
}

case "${1:-}" in
    push)         shift; cmd_push "$@";;
    up)           shift; cmd_up "$@";;
    down)         shift; cmd_down "$@";;
    purge)        shift; cmd_purge "$@";;
    status)       shift; cmd_status "$@";;
    logs)         shift; cmd_logs "$@";;
    psql)         shift; cmd_psql "$@";;
    apply-schema) shift; cmd_apply_schema "$@";;
    verify)       shift; cmd_verify "$@";;
    *) printf '[FAIL] unknown subcommand: %s\n\n' "${1:-}" >&2; usage 1;;
esac

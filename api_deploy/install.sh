#!/bin/bash -p
# root 管理下に展開した、信頼できるリリースから実行する。手順は doc/api.md。
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
umask 022

INSTALL_DIR=/opt/bra-db-api
ENV_FILE=/etc/bra-db-api.env
SERVICE_NAME=bra-db-api
SERVICE_USER=bradb-api
BUILD_USER=bradb-api-build
UNIT=/etc/systemd/system/bra-db-api.service
SITE=/etc/nginx/sites-available/bra-db-api
ENABLED_SITE=/etc/nginx/sites-enabled/bra-db-api
ACME_ROOT=/var/lib/bra-db-api-acme
PYTHON=/usr/bin/python3
DB_NAME=""
DB_USER=bra_api_writer
DB_HOST=localhost
DB_PORT=5432
CLIENT_NAME=braes
PORT=8080
DOMAIN=""
EMAIL=""
CREATE_DB_USER=1

usage() {
    cat <<'EOF'
使い方: sudo ./api_deploy/install.sh --db-name <DB名> [オプション]

  --db-name NAME        登録先の BRA-DB（必須）
  --db-user NAME        初回に作る専用 DB アカウント（既定: bra_api_writer）
  --db-host HOST        DB のホスト（既定: localhost）
  --db-port PORT        DB のポート（既定: 5432）
  --skip-db-user        アカウントは変更しない。初回は BRA_DB_PASSWORD を渡す
  --client NAME         最初に発行するトークンの名前（既定: braes）
  --port PORT           API のローカルポート（既定: 8080）
  --domain DOMAIN       nginx で HTTPS 公開するドメイン（省略時は nginx を触らない）
  --email EMAIL         Let's Encrypt の連絡先（--domain と一緒に使う）
  --install-dir DIR     設置先（既定: /opt/bra-db-api）
  -h, --help            この説明
EOF
}

step() { printf '\n==> %s\n' "$*"; }
fail() { printf '\nエラー: %s\n' "$*" >&2; exit 1; }

trusted_path() {
    local path=$1 type=$2 owner group mode
    [[ ! -L "$path" && ( ( "$type" == d && -d "$path" ) || ( "$type" == f && -f "$path" ) ) ]] \
        || fail "安全でないファイル種別: $path"
    read -r owner group mode < <(stat -c '%u %g %a' -- "$path")
    [[ $owner == 0 && $group == 0 ]] && (( (8#$mode & 022) == 0 )) \
        || fail "root:root 所有で、他ユーザーが書き込めないことが必要です: $path"
}

check_dir() {
    local path=$1 parent
    [[ "$path" =~ ^(/[a-zA-Z0-9_-][a-zA-Z0-9_.-]*)+$ ]] || fail "安全でないディレクトリ名: $path"
    parent=${path%/*}
    if [[ -n "$parent" ]]; then
        check_dir "$parent"
    else
        trusted_path / d
    fi
    trusted_path "$path" d
}

ensure_dir() {
    local path=$1
    check_dir "${path%/*}"
    if [[ ! -e "$path" && ! -L "$path" ]]; then
        mkdir -- "$path"
    fi
    check_dir "$path"
}

service_account() {
    local account=$1 uid gid shell
    if ! id "$account" >/dev/null 2>&1; then
        useradd --system --user-group --home-dir /nonexistent --shell /usr/sbin/nologin "$account"
    fi
    IFS=: read -r _ _ uid gid _ _ shell < <(getent passwd "$account")
    [[ "$uid" -gt 0 && "$gid" -gt 0 && "$(id -G "$account")" == "$gid" ]] \
        && [[ "$shell" == /usr/sbin/nologin || "$shell" == /sbin/nologin ]] \
        || fail "専用の非特権アカウントではありません: $account"
}

as_user() {
    local account=$1
    shift
    env -i PATH="$PATH" LC_ALL=C.UTF-8 runuser -u "$account" -- \
        env -i PATH="$PATH" HOME=/nonexistent LC_ALL=C.UTF-8 "$@" 9>&-
}

psql_admin() {
    as_user postgres setsid --wait psql -X -q -w -v ON_ERROR_STOP=1 \
        -h /var/run/postgresql -U postgres -p "$DB_PORT" -d "$DB_NAME" "$@"
}

env_value() {
    local key=$1 value=$2
    value=${value//\\/\\\\}
    value=${value//\"/\\\"}
    printf '%s="%s"\n' "$key" "$value"
}

port_valid() {
    [[ "$1" =~ ^[1-9][0-9]{0,4}$ ]] && (( $1 <= 65535 ))
}

write_site() {
    local mode=$1
    {
        printf '# BRA-DB API managed HTTPS site: %s\n' "$DOMAIN"
        cat <<EOF
server {
    listen 80;
    server_name $DOMAIN;
    location ^~ /.well-known/acme-challenge/ {
        root $ACME_ROOT;
        try_files \$uri =404;
    }
EOF
        if [[ "$mode" == tls ]]; then
            printf '    location / { return 308 https://%s$request_uri; }\n' "$DOMAIN"
        else
            printf '    location / { return 404; }\n'
        fi
        printf '}\n'
        if [[ "$mode" == tls ]]; then
            sed -e "s/bra-api\\.example\\.org/$DOMAIN/g" \
                -e "s/127\\.0\\.0\\.1:8080/127.0.0.1:$PORT/g" \
                "$SRC_DIR/api_deploy/nginx-bra-db-api.conf"
        fi
    } > "$site_tmp"
    mv -fT -- "$site_tmp" "$SITE"
}

finish_install() {
    local status=$?
    trap - EXIT
    if (( status != 0 )); then
        if (( site_changed )); then
            if [[ -f "$release/site.previous" ]]; then
                cat "$release/site.previous" > "$site_tmp" && mv -fT -- "$site_tmp" "$SITE" \
                    || printf 'エラー: nginx 設定を復元できませんでした\n' >&2
            else
                rm -f -- "$ENABLED_SITE" "$SITE"
            fi
            nginx -t && systemctl reload nginx \
                || printf 'エラー: nginx の復元設定を再読み込みできませんでした\n' >&2
        fi
        if (( unit_changed )); then
            if [[ -f "$release/unit.previous" ]]; then
                install -m 644 "$release/unit.previous" "$unit_tmp" && mv -fT -- "$unit_tmp" "$UNIT" \
                    && systemctl daemon-reload && systemctl restart "$SERVICE_NAME" \
                    || printf 'エラー: 以前のサービスを復元できませんでした\n' >&2
            else
                systemctl disable --now "$SERVICE_NAME" || printf 'エラー: サービスを停止できませんでした\n' >&2
                rm -f -- "$UNIT"
                systemctl daemon-reload
            fi
        fi
    fi
    rm -f -- "$env_tmp" "$site_tmp" "$unit_tmp"
    if (( status != 0 && ! unit_changed )); then
        rm -rf -- "$release"
    fi
    exit "$status"
}

main() {
    while (( $# )); do
        case "$1" in
            --db-name|--db-user|--db-host|--db-port|--client|--port|--domain|--email|--install-dir)
                (( $# >= 2 )) || fail "$1 には値が必要です" ;;
        esac
        case "$1" in
            --db-name)      DB_NAME="$2"; shift 2 ;;
            --db-user)      DB_USER="$2"; shift 2 ;;
            --db-host)      DB_HOST="$2"; shift 2 ;;
            --db-port)      DB_PORT="$2"; shift 2 ;;
            --skip-db-user) CREATE_DB_USER=0; shift ;;
            --client)       CLIENT_NAME="$2"; shift 2 ;;
            --port)         PORT="$2"; shift 2 ;;
            --domain)       DOMAIN="$2"; shift 2 ;;
            --email)        EMAIL="$2"; shift 2 ;;
            --install-dir)  INSTALL_DIR="$2"; shift 2 ;;
            -h|--help)      usage; exit 0 ;;
            *) fail "不明なオプション: $1" ;;
        esac
    done

    [[ $EUID == 0 ]] || fail "root で実行してください"
    [[ "$DB_NAME" =~ ^[A-Za-z0-9_]{1,63}$ ]] || fail "--db-name が不正です"
    [[ "$DB_USER" =~ ^[A-Za-z0-9_]{1,63}$ ]] || fail "--db-user が不正です"
    [[ "$DB_HOST" =~ ^[A-Za-z0-9_.:-]+$ ]] || fail "--db-host が不正です"
    [[ "$CLIENT_NAME" =~ ^[a-zA-Z0-9_.-]+$ ]] || fail "--client が不正です"
    port_valid "$PORT" && port_valid "$DB_PORT" || fail "ポート番号は 1–65535 です"
    [[ "$INSTALL_DIR" =~ ^(/[a-zA-Z0-9_-][a-zA-Z0-9_.-]*){2,}$ ]] || fail "--install-dir が不正です"
    local supplied_password=${BRA_DB_PASSWORD:-}
    unset BRA_DB_PASSWORD

    SRC_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
    cd /
    check_dir "$SRC_DIR/api_deploy"
    check_dir "$SRC_DIR/api_app"
    check_dir /etc/systemd/system
    for file in api_deploy/{install.sh,grant_api_writer.sql,bra-db-api.service,nginx-bra-db-api.conf} \
        api_app/{__init__.py,bra-db-api.py,requirements_api.txt} import_bra_project.py; do
        trusted_path "$SRC_DIR/$file" f
    done
    check_dir /run
    [[ ! -e /run/bra-db-api-install.lock && ! -L /run/bra-db-api-install.lock ]] \
        || trusted_path /run/bra-db-api-install.lock f
    exec 9>>/run/bra-db-api-install.lock
    flock -n 9 || fail "別のインストーラーが実行中です"

    local new_env=1 db_sslmode=verify-full
    if [[ -e "$ENV_FILE" || -L "$ENV_FILE" ]]; then
        trusted_path "$ENV_FILE" f
        [[ "$(stat -c %a -- "$ENV_FILE")" == 600 ]] || fail "$ENV_FILE の権限は 600 にしてください"
        new_env=0
        CREATE_DB_USER=0
        step "既存の設定と DB アカウントを変更せずに更新"
    fi
    [[ ! -e "$UNIT" && ! -L "$UNIT" ]] || trusted_path "$UNIT" f
    case "$DB_HOST" in
        localhost|127.0.0.1|::1) db_sslmode="" ;;
        *) (( ! CREATE_DB_USER )) || fail "リモート DB には --skip-db-user が必要です" ;;
    esac
    if [[ -n "$DOMAIN" ]]; then
        local label='[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?'
        [[ "$DOMAIN" =~ ^$label(\.$label)+$ && ${#DOMAIN} -le 253 ]] || fail "--domain が不正です（小文字の DNS 名）"
        [[ "$EMAIL" == ?*@?* && "$EMAIL" != -* && "$EMAIL" != *[[:space:]]* ]] || fail "--email を指定してください"
        command -v nginx >/dev/null && command -v certbot >/dev/null || fail "nginx と certbot が必要です"
        check_dir "${SITE%/*}"
        check_dir "${ENABLED_SITE%/*}"
        if [[ -e "$SITE" || -L "$SITE" || -e "$ENABLED_SITE" || -L "$ENABLED_SITE" ]]; then
            trusted_path "$SITE" f
            [[ -L "$ENABLED_SITE" && "$(readlink -- "$ENABLED_SITE")" == "$SITE" ]] \
                && [[ "$(head -n 1 -- "$SITE")" == "# BRA-DB API managed HTTPS site: $DOMAIN" ]] \
                || fail "既存の nginx サイトを上書きしません。doc/api.md の移行手順を参照してください"
        fi
        nginx -t
    elif [[ -n "$EMAIL" ]]; then
        fail "--email は --domain と一緒に指定してください"
    elif [[ -e "$ENABLED_SITE" || -L "$ENABLED_SITE" ]]; then
        fail "有効な nginx サイトがあります。更新には同じ --domain と --email が必要です"
    fi

    "$PYTHON" -I -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' \
        || fail "Python 3.9 以上が必要です"
    service_account "$SERVICE_USER"
    service_account "$BUILD_USER"
    [[ "$(id -u "$SERVICE_USER")" != "$(id -u "$BUILD_USER")" ]] || fail "サービスとビルドの UID が同一です"
    ensure_dir "$INSTALL_DIR"

    release=$(mktemp -d -- "$INSTALL_DIR/release.XXXXXXXX")
    env_tmp="" site_tmp="" unit_tmp="" unit_changed=0 site_changed=0
    trap finish_install EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM
    chmod 755 "$release"

    step "コードと依存パッケージを新規リリースに配置"
    install -d "$release/app/api_app"
    install -m 644 "$SRC_DIR/api_app/"{__init__.py,bra-db-api.py,requirements_api.txt} "$release/app/api_app/"
    install -m 644 "$SRC_DIR/import_bra_project.py" "$release/app/"
    install -m 644 "$SRC_DIR/api_deploy/grant_api_writer.sql" "$release/"
    install -d -o "$BUILD_USER" -m 755 "$release/venv"
    as_user "$BUILD_USER" "$PYTHON" -I -m venv "$release/venv" </dev/null \
        || fail "仮想環境を作れませんでした（python3-venv を確認してください）"
    as_user "$BUILD_USER" "$release/venv/bin/python" -I -m pip --isolated install \
        --no-input --no-cache-dir --only-binary=:all: psycopg2-binary==2.9.13 \
        -r "$release/app/api_app/requirements_api.txt" </dev/null
    chown -hR root:root "$release/venv"
    chmod -R go-w,a-s "$release/venv"
    (cd "$release/app" && as_user "$SERVICE_USER" "$release/venv/bin/python" -B -c \
        'from uvicorn.importer import import_from_string; import_from_string("api_app.bra-db-api:app")' </dev/null)

    if (( new_env )); then
        step "設定ファイルを準備"
        local db_password token
        if (( CREATE_DB_USER )); then
            db_password=$("$PYTHON" -I -c 'import secrets; print(secrets.token_urlsafe(32))')
        else
            db_password=$supplied_password
            [[ -n "$db_password" && "$db_password" != *[[:cntrl:]]* ]] \
                || fail "初回の --skip-db-user には制御文字を含まない BRA_DB_PASSWORD が必要です"
        fi
        token=$("$PYTHON" -I -c 'import secrets; print(secrets.token_urlsafe(32))')
        env_tmp=$(mktemp /etc/.bra-db-api.env.XXXXXXXX)
        {
            env_value BRA_DB_HOST "$DB_HOST"
            env_value BRA_DB_PORT "$DB_PORT"
            env_value BRA_DB_NAME "$DB_NAME"
            env_value BRA_DB_USER "$DB_USER"
            env_value BRA_DB_PASSWORD "$db_password"
            env_value BRA_DB_SSLMODE "$db_sslmode"
            env_value BRA_API_TOKENS "$CLIENT_NAME:$token"
            env_value BRA_API_MAX_UPLOAD_MB 50
            env_value BRA_API_IMPORT_WAIT_SEC 600
        } > "$env_tmp"
        if (( CREATE_DB_USER )); then
            step "専用 DB アカウント $DB_USER を新規作成"
            printf '%s\n%s\n' "$db_password" "$db_password" \
                | psql_admin --single-transaction -v "writer=$DB_USER" -f "$release/grant_api_writer.sql"
        fi
        ln -T -- "$env_tmp" "$ENV_FILE"
    fi

    step "systemd サービスを更新"
    if [[ -f "$UNIT" ]]; then
        install -m 600 "$UNIT" "$release/unit.previous"
    fi
    unit_tmp=$(mktemp /etc/systemd/system/.bra-db-api.XXXXXXXX)
    sed -e "s|/opt/BRA-DB/.venv_bra_db|$release/venv|g" \
        -e "s|^WorkingDirectory=/opt/BRA-DB$|WorkingDirectory=$release/app|" \
        -e "s|--port 8080 |--port $PORT |" "$SRC_DIR/api_deploy/bra-db-api.service" > "$unit_tmp"
    chmod 644 "$unit_tmp"
    mv -fT -- "$unit_tmp" "$UNIT"
    unit_changed=1
    systemctl daemon-reload
    systemctl restart "$SERVICE_NAME"
    local healthy=0
    for (( attempt=0; attempt<20; attempt++ )); do
        if systemctl is-active --quiet "$SERVICE_NAME" \
            && curl -q -fsS --noproxy '*' --max-time 2 "http://127.0.0.1:$PORT/healthz" \
            | grep -q '"db":"ok"'; then
            healthy=1
            break
        fi
        sleep 1
    done
    (( healthy )) || fail "API または DB に接続できません。journalctl -u $SERVICE_NAME を確認してください"

    local public_url="http://127.0.0.1:$PORT（サーバー内のみ）"
    if [[ -n "$DOMAIN" ]]; then
        step "nginx の HTTPS サイトを構成"
        ensure_dir "$ACME_ROOT"
        site_tmp=$(mktemp "${SITE%/*}/.bra-db-api.XXXXXXXX")
        chmod 644 "$site_tmp"
        if [[ -f "$SITE" ]]; then
            install -m 600 "$SITE" "$release/site.previous"
        fi
        site_changed=1
        if [[ ! -f "$SITE" ]]; then
            write_site acme
            ln -sT -- "$SITE" "$ENABLED_SITE"
            nginx -t && systemctl reload nginx || fail "ACME 用サイトを有効にできませんでした"
        fi
        certbot certonly --webroot -w "$ACME_ROOT" --cert-name "$DOMAIN" -d "$DOMAIN" \
            --keep-until-expiring --non-interactive --agree-tos -m "$EMAIL" \
            --deploy-hook '/usr/bin/systemctl reload nginx'
        write_site tls
        nginx -t && systemctl reload nginx || fail "HTTPS サイトを有効にできませんでした"
        public_url="https://$DOMAIN"
    fi
    systemctl enable "$SERVICE_NAME"
    step "完了"
    printf 'API の URL : %s\n設定ファイル: %s\n' "$public_url" "$ENV_FILE"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    main "$@"
fi

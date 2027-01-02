# BRA-DB 登録 API

BRA データを HTTP で BRA-DB に登録する API です。中身は `import_bra_project.py` の取り込み処理そのものなので、取り込みの規則や検査はコマンドラインで実行した場合と同じです。BRA-DB と同じサーバーで動かし、nginx などで TLS を終端する前提です。

## エンドポイント

すべての `/v1/...` は `Authorization: Bearer <token>` が必要です。トークンは呼び出し元ごとに発行し、環境変数 `BRA_API_TOKENS` に `name:token` の形で並べます。取り込み記録（`bradb_import_log.source_path`）には `api:<name>:<アップロードしたファイル名>` が残ります。

| メソッド | パス | 内容 |
|---|---|---|
| GET | `/healthz` | API と DB への接続を確かめます。認証は不要です。 |
| POST | `/v1/imports` | BRA データを取り込みます。`dry_run=true` なら検査だけ行います。 |
| GET | `/v1/projects` | 登録済みプロジェクトの一覧を返します。 |
| GET | `/v1/projects/{project_id}` | 1プロジェクトの登録内容、件数、直近5回の取り込み記録を返します。 |

### POST /v1/imports

`multipart/form-data` で送ります。

`files` には、シートを CSV にした `<project_id>_Project.csv`・`_References.csv`・`_Circuits.csv`・`_Connections.csv`・`_FRG.csv` を送ります。5枚を zip にまとめて1つで送っても、CSV を別々に送ってもかまいません。zip の中のフォルダ構成は問いません。ファイル名の大文字小文字は区別しません。`project_kind=bif` では FRG は不要です。CSV は Template-v2-3 のシートの形（BRA Data Converter の出力と同じ）で、文字コードは UTF-8 です。

フォームの項目は CLI のオプションと同じ意味です。

| 項目 | 必須 | 内容 |
|---|---|---|
| `project_id` | はい | 英数字と `. _ ~` だけを使えます。 |
| `roi_circuit_id` | はい | 対象脳領域の Circuit ID です。 |
| `contributor` | はい | 作成者名です。Project シートに記載があればそちらを優先します。 |
| `tlf` | bra では必須 | TLF の説明です。 |
| `project_kind` | | `bra`（既定）または `bif` です。 |
| `replace` | | `true` で同じ `project_id` のデータを入れ替えます。付けずに登録済みの ID を送ると 409 になります。 |
| `allow_shrink` | | `replace` で Circuit や Connection が減ることを認めます。 |
| `dry_run` | | `true` なら書き込みと整合性チェックまで行った後に ROLLBACK します。DB は変わりません。 |
| `id_format` | | `none`（既定）または `layer_first` です。 |
| `roi_label`・`tlf_label` | | 表示用の短いラベルです。 |
| `cobrac_generated` | | CoBRAC で作ったデータなら `true` にします。 |
| `cultivate_source` | | `HARVEST` または `GRAFT` です。 |

成功すると 200 で次のような JSON を返します。`status` は登録したときは `imported`、検査だけのときは `validated` です。`warnings` には取り込み中に出た警告がそのまま入ります。

```json
{
  "status": "imported",
  "client": "braes",
  "project_id": "ExampleBRA",
  "project_kind": "bra",
  "dry_run": false,
  "replaced": false,
  "counts": {"nodes": 48, "edges": 70, "circuits": 9, "bif_circuits": 12,
             "connections": 19, "references": 47},
  "warnings": [{"level": "WARNING", "message": "..."}],
  "log": [{"level": "INFO", "message": "..."}]
}
```

失敗したときは `{"error": {"code": ..., "message": ...}, "log": [...]}` を返します。失敗した取り込みはすべて ROLLBACK されます。

| ステータス | `code` | 意味 |
|---|---|---|
| 400 | `bad_request`・`bad_upload` | 項目の値やファイルの形が正しくありません。 |
| 401 | `unauthorized` | トークンがないか、正しくありません。 |
| 404 | `not_found` | そのプロジェクトは登録されていません。 |
| 409 | `already_exists` | 登録済みの `project_id` です。入れ直すなら `replace=true` を付けます。 |
| 413 | `too_large` | アップロードが上限を超えています。 |
| 422 | `validation_failed`・`import_failed`・`db_rejected` | 検査に通らなかったか、DB が書き込みを拒否しました。 |
| 503 | `db_unavailable`・`busy`・`not_configured` | DB に繋がらない、別の取り込みが長く続いている、またはトークンが未設定です。 |

取り込みは1件ずつ順に実行します。実行中に届いた依頼は、前の取り込みが終わるまで最大 `BRA_API_IMPORT_WAIT_SEC` 秒待ちます。

### 呼び出し例

```bash
curl -fsS https://bra-api.example.org/v1/imports \
  -H "Authorization: Bearer $BRA_API_TOKEN" \
  -F files=@ExampleBRA.zip \
  -F project_id=ExampleBRA -F roi_circuit_id=ExampleROI \
  -F tlf="対象とする機能の説明" -F contributor="作成者名" \
  -F dry_run=true
```

## サーバーへの設置

### インストーラーを使う（おすすめ）

BRA-DB が動いている Ubuntu / Debian サーバーで実行します。作業ツリーから直接 `sudo` でスクリプトを実行せず、内容を確認したコミットを root 管理の新しいディレクトリに展開してください。次は、確認済みのコミットが `HEAD` の場合の例です。

```bash
set -o pipefail
stage=$(sudo mktemp -d /opt/bra-db-api-src.XXXXXXXX)
git archive HEAD api_app api_deploy import_bra_project.py |
  sudo tar --no-same-owner --no-same-permissions -xf - -C "$stage" &&
  sudo "$stage/api_deploy/install.sh" --db-name bra_db_v4_7
```

インストーラーは次のことを行います。

1. `/opt/bra-db-api` に新しいリリースを作り、専用の非特権アカウント `bradb-api-build` で wheel を取得・インストールします。既存の仮想環境は使いません。依存パッケージの取得元は信頼できるものを使用してください。推移的依存はハッシュ固定されていません。`--install-dir` を指定する場合は、root 所有で他ユーザーが書き込めない親ディレクトリが必要です。シンボリックリンクは使えません。
2. 初回はローカルの PostgreSQL に専用ロール `bra_api_writer` を新規作成し、対象 DB の BRA-DB テーブル・シーケンスと AGE グラフへの書き込み権限を与えます。既存ロールは変更しません。既存の専用ロールを使う場合は `--skip-db-user` を指定し、初回だけ環境変数 `BRA_DB_PASSWORD` を安全に渡してください。パスワードをコマンド引数やシェル履歴に書かないでください。
3. `/etc/bra-db-api.env` を root 所有・権限 `0600` で作成します。呼び出し元 `braes` 用のトークンはこのファイルの `BRA_API_TOKENS` にのみ保存されます。管理者が安全な方法で取り出して配布してください。共有ログや端末記録には出さないでください。
4. 非特権アカウント `bradb-api` で systemd サービスを起動し、DB 接続を確認してから自動起動を有効にします。既定の待ち受けは `127.0.0.1:8080` です。

別ホストの DB には `--skip-db-user` が必要です。新規設定の TLS モードは `verify-full` です。必要に応じて `/etc/bra-db-api.env` に `PGSSLROOTCERT=/path/to/ca.pem` を設定し、サービスユーザーが CA を読めるようにしてください。初回の接続確認に失敗した場合も作成済みの設定は残ります。CA や接続先を修正してから再実行してください。以前からある設定は自動変更しないため、リモート DB の場合は更新前に `BRA_DB_SSLMODE=verify-full` と CA を確認してください。

外から HTTPS で使う場合は、対象ドメインの DNS をサーバーへ向け、証明書検証用に TCP 80 番を事前に開けてください。インストーラーは HTTP で ACME 検証だけを許可し、証明書取得後に HTTPS の API 転送と HTTP から HTTPS へのリダイレクトを有効にします。クライアントは最初から `https://` を指定してください。API の利用には TCP 443 番も必要です。

```bash
sudo apt install nginx certbot
sudo "$stage/api_deploy/install.sh" --db-name bra_db_v4_7 \
  --domain bra-api.example.org --email admin@example.org
```

更新では、確認済みの新しいコミットを別のステージに展開して同じオプションで実行します。既存の設定ファイルと DB ロールは変更せず、DB 接続先や認証情報は既存設定を使います。サービスの起動確認や HTTPS 化に失敗した場合は以前のサービス・nginx 設定の復元を試みます。リリースと設定の控えは配置先に残ります。不要なリリースは稼働中の unit が参照していないことを確認してから削除してください。

以前のインストーラーや手動設定で作成した nginx サイトは自動で上書きしません。移行する場合は管理者が既存設定を退避して無効化し、ポート 80 で API を公開していないことを確認してから実行してください。既存の Let's Encrypt 証明書を再利用する場合は、nginx の移行後に Certbot の更新方式が webroot（`/var/lib/bra-db-api-acme`）になっていることを確認し、`certbot renew --dry-run` で検証してください。オプションの一覧は `./api_deploy/install.sh --help` で確認できます。

前提として、PostgreSQL で AGE が読み込まれている必要があります（`shared_preload_libraries = 'age'`）。これはコマンドラインで取り込む場合と同じ条件です。グラフのラベルがまだ1つもない新しい DB では、最初の取り込みだけはグラフの所有者で行ってください。

### 手で設置する

[インストーラー](../api_deploy/install.sh)を起動せず、同じ構成を Ubuntu / Debian 上で手動で作ります。例では DB 名を `bra_db_v4_7`、DB ロールを `bra_api_writer`、ローカルの待ち受けを `127.0.0.1:8080` とします。公開する場合だけ `bra-api.example.org` と `admin@example.org` を実際の値に置き換えてください。

以下は同じ Bash セッションで、一工程ずつ実行します。各コマンドの成功を確認してから次に進んでください。インストーラーや別の管理者による変更とは並行して行わないでください。更新では、先に既存の unit、nginx サイト、自動起動の有効・無効を確認し、障害時に今のリリースへ戻せることを確認します。

#### 1. 配置元と PostgreSQL を確認する

Python 3.9 以上、`python3-venv`、PostgreSQL クライアント、`curl`、systemd が必要です。信頼できるコミットを選び、リポジトリのルートから必要なファイルだけを root 管理の場所に展開します。

例では確認済みのコミットが `HEAD` です。別のコミットを使う場合は、`HEAD` を GitHub で確認した完全なコミット ID に置き換えてください。展開に使う完全な ID を先に確定し、その ID を `git rev-parse --short` で短縮します。一時ファイルやディレクトリの名前にはこの短縮 ID と `mktemp` のランダムな末尾が付きます。短縮 ID の長さはローカルの Git が決めるため、GitHub の表示と異なる場合があります。

```bash
set -o pipefail
commit=$(git rev-parse --verify 'HEAD^{commit}') &&
  commit_short=$(git rev-parse --short "$commit") &&
  stage=$(sudo mktemp -d "/opt/bra-db-api-src.$commit_short.XXXXXXXX") &&
  git archive "$commit" api_app api_deploy import_bra_project.py |
    sudo tar --no-same-owner --no-same-permissions -xf - -C "$stage"
```

コミット ID の取得や展開に失敗した場合は、次の確認に進まないでください。

```bash
sudo namei -l "$stage/api_deploy/bra-db-api.service"
sudo find "$stage" -type l -print
/usr/bin/python3 --version
```

この手順で使う展開元、配置先、`/etc` の設定ファイルとその親ディレクトリが root 管理下にあり、他ユーザーが書き込めないことを確認します。`find` がリンクを表示した場合や、既存の配置先・設定ファイルがシンボリックリンクの場合は中止してください。後で作成する nginx の有効化リンクだけは例外です。

ローカル DB の場合は、実際に使用するポートと DB を指定して、AGE とグラフを確認します。`shared_preload_libraries` に `age` が含まれ、2つ目の結果に `bradb_graph` が表示されることが目安です。

```bash
sudo -u postgres env -i PATH=/usr/bin:/bin HOME=/nonexistent \
  psql -X -h /var/run/postgresql -p 5432 -U postgres \
  -d bra_db_v4_7 -v ON_ERROR_STOP=1 \
  -c 'SHOW shared_preload_libraries;' \
  -c "SELECT nspname FROM pg_namespace WHERE nspname = 'bradb_graph';"
```

#### 2. 専用ユーザーを用意し、新しいリリースを作る

`bradb-api`（実行用）と `bradb-api-build`（依存導入用）がなければ、それぞれ作成します。既存の場合は `getent passwd` と `id` で確認し、別々の非 root UID、専用の非 root グループ、`nologin` シェルを持つ専用アカウントの場合に限って再利用します。

```bash
sudo useradd --system --user-group --home-dir /nonexistent --shell /usr/sbin/nologin bradb-api
sudo useradd --system --user-group --home-dir /nonexistent --shell /usr/sbin/nologin bradb-api-build
```

`/opt/bra-db-api` が既存の場合は、先に `sudo namei -l /opt/bra-db-api` で実体と権限を確認し、問題がなければ最初の `install -d` は不要です。更新でも新しい `release.*` を作り、使用中のリリースや仮想環境を上書きしません。

```bash
sudo install -d -o root -g root -m 755 /opt/bra-db-api
release=$(sudo mktemp -d "/opt/bra-db-api/release.$commit_short.XXXXXXXX")
sudo chmod 755 "$release"
sudo install -d -m 755 "$release/app/api_app"
sudo install -m 644 \
  "$stage/api_app/__init__.py" "$stage/api_app/bra-db-api.py" \
  "$stage/api_app/requirements_api.txt" "$release/app/api_app/"
sudo install -m 644 "$stage/import_bra_project.py" "$release/app/"
sudo install -m 644 "$stage/api_deploy/grant_api_writer.sql" "$release/"
sudo install -d -o bradb-api-build -m 755 "$release/venv"
```

信頼できるパッケージ取得元から wheel のみを導入します。`pip` を root で実行しないでください。導入後に仮想環境を root 所有に戻し、実行用ユーザーで API を読み込めることを確認します。

```bash
sudo -u bradb-api-build env -i PATH=/usr/bin:/bin HOME=/nonexistent \
  /usr/bin/python3 -I -m venv "$release/venv"
sudo -u bradb-api-build env -i PATH=/usr/bin:/bin HOME=/nonexistent \
  "$release/venv/bin/python" -I -m pip --isolated install \
  --no-input --no-cache-dir --only-binary=:all: psycopg2-binary==2.9.13 \
  -r "$release/app/api_app/requirements_api.txt"
sudo chown -hR root:root "$release/venv"
sudo chmod -R go-w,a-s "$release/venv"
(
  cd "$release/app" &&
  sudo -u bradb-api env -i PATH=/usr/bin:/bin HOME=/nonexistent \
    "$release/venv/bin/python" -B -c \
    'from uvicorn.importer import import_from_string; import_from_string("api_app.bra-db-api:app")'
)
```

#### 3. DB ロールと秘密情報を設定する

**更新時は、この工程を飛ばします。** `/etc/bra-db-api.env` が既にある場合は `sudo namei -l /etc/bra-db-api.env` で、リンクではない通常ファイル、root 所有（`root:root`）、権限 `0600` であることを確認し、そのまま使用します。DB ロール、パスワード、API トークンも変更しません。

初回でローカル DB に専用ロールを新設する場合は、パスワードマネージャー等で強いパスワードを生成し、次の `psql` の非表示プロンプトに2回入力します。[権限設定 SQL](../api_deploy/grant_api_writer.sql) はトランザクション内で実行され、同名ロールが既にあれば失敗します。既存の専用ロールを使う場合やリモート DB の場合は、このコマンドを実行せず、DB 管理者に対象 DB の権限と資格情報を確認してください。

```bash
sudo -u postgres env -i PATH=/usr/bin:/bin HOME=/nonexistent \
  psql -X -h /var/run/postgresql -p 5432 -U postgres \
  -d bra_db_v4_7 -v ON_ERROR_STOP=1 --single-transaction \
  -v writer=bra_api_writer -f "$release/grant_api_writer.sql"
```

続いて、DB パスワードとは別に、インストーラーと同じ方法でランダムな API トークンを生成します。このコマンドはトークンを画面に表示するため、端末記録や画面共有をしていない管理セッションで実行し、出力を共有ログに残さないでください。

```bash
/usr/bin/python3 -I -c 'import secrets; print(secrets.token_urlsafe(32))'
```

root 所有・`0600` の一時ファイルを作り、バックアップやスワップファイルを残さない信頼できるエディターで以下を記入します。`BRA_API_TOKENS` の `実際のAPIトークン` は、上のコマンドが出力した値に置き換えてください。`nano` の例です。

```bash
env_tmp=$(sudo mktemp "/etc/.bra-db-api.env.$commit_short.XXXXXXXX")
sudo /usr/bin/nano --ignorercfiles "$env_tmp"
```

```ini
BRA_DB_HOST=localhost
BRA_DB_PORT=5432
BRA_DB_NAME=bra_db_v4_7
BRA_DB_USER=bra_api_writer
BRA_DB_PASSWORD="実際のDBパスワード"
BRA_DB_SSLMODE=
BRA_API_TOKENS="braes:実際のAPIトークン"
BRA_API_MAX_UPLOAD_MB=50
BRA_API_IMPORT_WAIT_SEC=600
```

これは systemd の `EnvironmentFile` です。`source` や `.` では読み込まないでください。二重引用符内の `\` と `"` は、それぞれ `\\` と `\"` として記述します。リモート DB の場合は証明書と一致するホスト名を使い、`BRA_DB_SSLMODE=verify-full` と、必要に応じて `PGSSLROOTCERT=/path/to/ca.pem` を指定します。CA ファイルはサービスユーザーが読める、ホームディレクトリ以外の場所に置きます。

値を置き換えたことを確認し、既存ファイルを上書きしない方法で公開します。最後の `rm` はリンク作成が成功した場合だけ実行されます。

```bash
sudo chown root:root "$env_tmp" &&
  sudo chmod 600 "$env_tmp" &&
  sudo ln -T "$env_tmp" /etc/bra-db-api.env &&
  sudo rm -- "$env_tmp"
```

#### 4. systemd に登録し、ローカルで確認する

既存の unit がある更新では、通常ファイルであることを確認してから `sudo install -m 600 /etc/systemd/system/bra-db-api.service "$release/unit.previous"` で退避します。既存のドロップイン設定も確認し、実行ユーザーやローカル待ち受けを変更する設定があれば解消してから進めます。

[unit のひな形](../api_deploy/bra-db-api.service)の起動パスを今回のリリースに差し替えます。サービスは非特権ユーザー `bradb-api`、ワーカー1つ、ループバック専用のまま起動します。

```bash
unit=/etc/systemd/system/bra-db-api.service
unit_tmp=$(sudo mktemp "/etc/systemd/system/.bra-db-api.$commit_short.XXXXXXXX")
sudo sed -e "s|/opt/BRA-DB/.venv_bra_db|$release/venv|g" \
  -e "s|^WorkingDirectory=/opt/BRA-DB$|WorkingDirectory=$release/app|" \
  "$stage/api_deploy/bra-db-api.service" |
  sudo tee "$unit_tmp" >/dev/null &&
  sudo chmod 644 "$unit_tmp" &&
  sudo mv -fT "$unit_tmp" "$unit"
sudo systemd-analyze verify "$unit"
sudo systemctl daemon-reload
sudo systemctl restart bra-db-api
sudo systemctl is-active bra-db-api
```

`active` と表示されても、API が待ち受けを始めるまで少し時間がかかります。数秒待ってから、次のコマンドで一度だけ確認します。

```bash
curl -fsS --noproxy '*' http://127.0.0.1:8080/healthz
```

応答に `"db":"ok"` が含まれることを確認します。失敗した場合は確認を繰り返さず、外部公開や自動起動にも進まないでください。管理者が `sudo journalctl -u bra-db-api -n 30 --no-pager` で原因を確認してください。ログや設定ファイルを共有する場合は認証情報を含めないでください。

#### 5. HTTPS で公開する場合のみ nginx を設定する

初回公開の例です。`nginx` と `certbot` を用意し、DNS をこのサーバーへ向け、証明書の検証前に TCP 80 番、公開前に TCP 443 番に到達できるようにします。この例は IPv4 用です。AAAA レコードを設定する場合は nginx とファイアウォールを IPv6 にも対応させてください。既存の同名サイトや同じドメインの仮想ホストがある場合は上書きせず、管理者が設定を退避して移行してください。すでに HTTPS で公開しているサイトの更新でドメインとポートが変わらない場合は、nginx 設定を維持し、公開 URL の確認だけ行います。

まず HTTP では ACME の認証ファイルだけを返し、それ以外は `404` にします。証明書が用意できるまで API をプロキシしません。作業前に `sudo nginx -t` が成功することを確認してください。

```bash
domain=bra-api.example.org
email=admin@example.org
sudo install -d -o root -g root -m 755 /var/lib/bra-db-api-acme
site=/etc/nginx/sites-available/bra-db-api
enabled_site=/etc/nginx/sites-enabled/bra-db-api
site_tmp=$(sudo mktemp "/etc/nginx/sites-available/.bra-db-api.$commit_short.XXXXXXXX")
sudo tee "$site_tmp" >/dev/null <<EOF
# BRA-DB API managed HTTPS site: $domain
server {
    listen 80;
    server_name $domain;
    location ^~ /.well-known/acme-challenge/ {
        root /var/lib/bra-db-api-acme;
        try_files \$uri =404;
    }
    location / { return 404; }
}
EOF
sudo chmod 644 "$site_tmp" &&
  sudo ln -T "$site_tmp" "$site" &&
  sudo rm -- "$site_tmp" &&
  sudo ln -sT "$site" "$enabled_site" &&
  sudo nginx -t && sudo systemctl reload nginx
```

証明書を取得します。失敗時は HTTPS の設定に進まず、DNS やファイアウォールを見直してください。

```bash
sudo certbot certonly --webroot -w /var/lib/bra-db-api-acme \
  --cert-name "$domain" -d "$domain" \
  --keep-until-expiring --non-interactive --agree-tos -m "$email" \
  --deploy-hook '/usr/bin/systemctl reload nginx'
```

現在の HTTP 専用設定を退避し、ACME 以外を HTTPS へリダイレクトするように変更します。続いて [nginx の HTTPS 設定例](../api_deploy/nginx-bra-db-api.conf)のドメインと証明書パスを今回の値に差し替えて追加します。既存の工事用設定を差し替えるためのコマンドであり、すでに HTTPS のある設定には繰り返し実行しないでください。

```bash
sudo install -m 600 "$site" "$release/site.acme"
site_tmp=$(sudo mktemp "/etc/nginx/sites-available/.bra-db-api.$commit_short.XXXXXXXX")
{
  sudo sed "s|location / { return 404; }|location / { return 308 https://$domain\$request_uri; }|" \
    "$release/site.acme" &&
  sudo sed "s/bra-api\.example\.org/$domain/g" "$stage/api_deploy/nginx-bra-db-api.conf"
} | sudo tee "$site_tmp" >/dev/null &&
  sudo chmod 644 "$site_tmp" &&
  sudo mv -fT "$site_tmp" "$site" &&
  sudo nginx -t && sudo systemctl reload nginx
```

外部から、HTTP は HTTPS にリダイレクトされ、HTTPS の証明書検証と DB 接続が成功することを確認します。HTTP の確認にトークンを付けないでください。

```bash
curl -sS -D - -o /dev/null "http://$domain/healthz"
curl -fsS "https://$domain/healthz"
sudo certbot renew --dry-run --cert-name "$domain"
```

#### 6. 自動起動を有効にする／失敗時に戻す

ローカルの接続確認と、公開する場合は HTTPS の確認が終わってから、自動起動を有効にします。

```bash
sudo systemctl enable bra-db-api
```

- **サービスの更新に失敗した場合:** `"$release/unit.previous"` を `/etc/systemd/system/bra-db-api.service` に権限 `0644` で復元し、`sudo systemctl daemon-reload`、`sudo systemctl restart bra-db-api` の順に実行します。再度 `/healthz` を確認し、自動起動の有効・無効も元に戻してください。旧リリースは復元先の unit が参照するため削除しないでください。
- **新規サービスを取り消す場合:** `sudo systemctl disable --now bra-db-api` で停止し、今回作った unit だけを削除して `sudo systemctl daemon-reload` を実行します。
- **nginx の変更に失敗した場合:** `"$release/site.acme"` があれば元のサイトパスに権限 `0644` で戻し、`sudo nginx -t` が成功してから `sudo systemctl reload nginx` を実行します。新規サイトそのものを取り消す場合は、この手順で作った有効化リンクとサイトファイルだけを削除し、同様に検査・再読み込みします。以前からあった HTTPS サイトを移行していた場合は、退避した設定と有効化状態に戻してください。
- **DB と秘密情報:** サービスや nginx を戻しても、作成済みのロール、設定ファイル、証明書は残ります。再試行時には既存の資格情報を利用し、不要になったものの削除や失効は利用状況を確認してから別途行ってください。

## テスト

DB を使わないテストは次のコマンドで動きます。

```bash
python -m pip install httpx pytest
python -m pytest test_scripts/test_api.py
```

DB を使うテストは、テスト用の空の BRA-DB を指定したときだけ動きます。`APITEST_` で始まるプロジェクトを書き込み、削除しないので、本番の DB には向けないでください。

```bash
BRA_API_TEST_DB=1 BRA_DB_NAME=bra_db_test BRA_DB_USER=... BRA_DB_PASSWORD=... \
  python -m pytest test_scripts/test_api.py
```

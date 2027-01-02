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

インストーラーを使わない場合は、次の例を参考にしてください。

- 依存パッケージ: [api_app/requirements_api.txt](../api_app/requirements_api.txt)
- 書き込み用アカウント: [api_deploy/grant_api_writer.sql](../api_deploy/grant_api_writer.sql)
- 設定ファイル: [api_app/.env.example](../api_app/.env.example)
- systemd: [api_deploy/bra-db-api.service](../api_deploy/bra-db-api.service)
- nginx: [api_deploy/nginx-bra-db-api.conf](../api_deploy/nginx-bra-db-api.conf)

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

# BRA-DB

BRA データを取り込み、PostgreSQL と Apache AGE で管理するツールです。

## 動作環境

Python 3、PostgreSQL、および PostgreSQL サーバーに対応する Apache AGE 拡張が必要です。リポジトリのルートで次を実行します。

```bash
python3 -m venv .venv_bra_db
source .venv_bra_db/bin/activate
python -m pip install -r requirements_venv.txt
```

新規 DB では、拡張の作成・ロードが可能な権限で、初期 DDL（v4.0）とマイグレーションを順番に適用します。次の例では PostgreSQL の接続先・ユーザーに `createdb` と `psql` の既定値を使います。必要に応じて接続オプションを指定してください。

```bash
createdb bra_db_v4_7 &&
psql -X -v ON_ERROR_STOP=1 -d bra_db_v4_7 \
  -f DDL/bradb_ddl.sql \
  -f DDL/bradb_migration_v4_to_v41.sql \
  -f DDL/bradb_migration_v41_to_v42.sql \
  -f DDL/bradb_migration_v42_to_v43.sql \
  -f DDL/bradb_migration_v43_to_v44.sql \
  -f DDL/bradb_migration_v44_to_v45.sql \
  -f DDL/bradb_migration_v45_to_v46.sql \
  -f DDL/bradb_migration_v46_to_v47.sql \
```

既存 DB を更新する場合は、先にバックアップを取り、現在のスキーマバージョンから先のマイグレーションだけを順番に適用してください。

v4.7 では `bradb_circuits` ビューを廃止し、実テーブル `bradb_local_circuits` にある `DHBA`、`MBA`、`UBERON`、`BNA`、`HOMBA` の表記を大文字に統一します。独自の SQL やビューが旧ビューを参照している場合は、適用前に実テーブルを参照するよう変更してください（旧ビューの `circuit_key` は実テーブルの `local_circuit_key` に対応します）。依存オブジェクトが残っている場合は連鎖削除せず、マイグレーション全体をロールバックします。

Circuits シートの `Source of ID` は必須です。列がない場合や、取り込み対象行の値が空欄または未対応の場合はインポートを中止します。行の値に問題がある場合は、行番号と Circuit ID を表示します。`reference` は既存行に限って残します。該当行を更新する場合は、元の `[著者, 年]` 形式の文献引用など有効な値に修正してください。

Apache AGE の既存の頂点にも大文字表記を反映する場合や、以前の取り込みで失われた文献引用、Taxon の `(No description)` を復元する場合は、元 CSV を `--replace` で再取り込みしてください。

### 復元後の Apache AGE グラフ OID の確認

対象 DB で [確認 SQL](./SQL/check_graph_oid.sql) を実行すると、`bradb_graph` の現在のスキーマ OID と Apache AGE のグラフ・ラベルに登録された OID を比較できます。データや制約は変更しません。

```bash
psql -X -v ON_ERROR_STOP=1 -d bra_db_v4_7 -f SQL/check_graph_oid.sql
```

- `OK`: OID の修正は不要です。
- `OID_MISMATCH`: グラフまたはラベルの OID が現在のスキーマ OID と異なります。修正が必要です。
- `CHECK_REQUIRED`: グラフ・スキーマの欠落、`stored_namespace_oid` の不一致、ラベルが 0 件、または対応する実テーブルが不明なラベル（`unmapped_label_count`）があります。先に原因を調べてください。

[更新 SQL](./DDL/update_graph_oid.sql) は旧 OID `20214` を固定で使用し、ラベルの更新先をグラフ名で絞っていません。`OID_MISMATCH` が出てもそのまま実行せず、対象グラフと新旧の OID を確認してください。

## インポートスクリプト

BRA データ（Google スプレッドシート形式）のシートを CSV に出力し、`<project_id>_Project.csv`、`<project_id>_References.csv`、`<project_id>_Circuits.csv`、`<project_id>_Connections.csv`、`<project_id>_FRG.csv` の形式で同じディレクトリに置きます。読み取り範囲は Project シートの `Review End Line` で指定できます。

次の例では、`BRA_DB_USER` と `BRA_DB_PASSWORD` を事前にシェルで設定し、入力パスやプロジェクト情報を実データに合わせて変更してください。認証情報はリポジトリに保存しないでください。

```bash
python import_bra_project.py \
  --dir ./import/bra \
  --project_id ExampleBRA \
  --roi_circuit_id ExampleROI \
  --tlf "対象とする機能の説明" \
  --contributor "作成者名" \
  --host localhost --port 5432 --dbname bra_db_v4_7 \
  --user "$BRA_DB_USER" --password "$BRA_DB_PASSWORD"
```

- 通常の BRA は既定の `--project_kind bra` で取り込みます。`--tlf` は必須です。
- BIF のみ（WholeBIF を含む）は `--project_kind bif` を指定します。`--tlf` は省略でき、FRG シートは読み込みません。BRA が参照する BIF の正本は先に登録してください。
- 書き込まずに検査だけ行うには `--dry_run` を指定します。取り込みと整合性チェックまで行った後に ROLLBACK します。
- 既存の `project_id` を入れ直す場合は `--replace` を指定します。Circuit または Connection の件数が減る場合は、意図した減少であることを確認したうえで `--allow_shrink` を追加してください。

## エクスポートスクリプト

プロジェクト単位で CSV・JSON・BRA シート形式を出力できます。次は BRA シート形式の例です。

```bash
python export_bra_nodes.py \
  --project_id ExampleBRA --format bra_sheets --out ./export \
  --host localhost --port 5432 --dbname bra_db_v4_7 \
  --user "$BRA_DB_USER" --password "$BRA_DB_PASSWORD"
```

- 全プロジェクトは `--all`、FRG の部分木は `--project_id` と `--subtree_root` で指定します。
- プロジェクトやノードの一覧には `--list projects` または `--list nodes` を指定します。ファイルを出力せず完備性だけを確認するには、エクスポート時に `--verify_only` を追加します。
- `bra_sheets` のデータシート出力には数式列が含まれません。BRA Data Converter を使用して、元の数式付き Google スプレッドシート形式に変換してください。

### インポート元 CSV と BRA シート出力の比較

[比較テスト](./test_scripts/test_export_bra_nodes_db.py) は、DB に接続せず、インポート元と `--format bra_sheets` で出力済みの CSV を読み取って比較できます。リポジトリの Python 環境で実行してください。

```bash
python test_scripts/test_export_bra_nodes_db.py \
  --import-dir ./import/bra \
  --export-dir ./export/YT25ITcAssociativeMemory \
  --project-id YT25ITcAssociativeMemory
```

`--export-dir` には CSV が入っているプロジェクト別ディレクトリを指定します。`--import-dir` には Project、References、Circuits、Connections、FRG の CSV が必要です。BIF の場合は `--project-kind bif` を追加すると、入力の FRG は読み込まず、出力に FRG がないことを確認します。

Project シートは全体を、データシートは `Review End Line` までの取り込み対象行と入力列を行順に比較します。元の数式列は比較せず、既知の値の正規化や、取り込み時に補完される空欄の Contributor は区別しません。CSV のバイト単位の比較ではありません。

結果は JSON で、`stats.difference_count` に差分の総件数、`stats.difference_count_by_sheet` にシート別の件数（差分なしは `0`）を出力します。差分の詳細にはシート名・出力上の行と列・入力値と出力値が含まれます。終了コードは `0` が一致、`1` が差分あり、`2` が引数または入力のエラーです。

## 対話操作のシェルスクリプト

対話操作のシェルスクリプトには [BRA](./import_interactive_bra.sh)・[BIF](./import_interactive_bif.sh)・[WholeBIF](./import_interactive_wholebif.sh) のインポートスクリプト用と、[エクスポートスクリプト](./export_bra.sh)用があります。いずれもリポジトリのルートから実行し、親ディレクトリの `bra_db_profile.sh` を読み込みます。スクリプトの入力パスやプロジェクト情報は固定なので、実行前に確認・変更してください。

CLI の全オプションは `python import_bra_project.py --help` と `python export_bra_nodes.py --help` で確認できます。

## 登録 API

BRA データを HTTP で登録する API（FastAPI）を [api_app/](./api_app/) に置いています。中身は上のインポートスクリプトと同じ処理です。使い方とサーバーへの設置手順は [登録 API の説明](./doc/api.md)、インストーラーを起動せずに設置する場合は [手動設置手順](./doc/api.md#手で設置する)を見てください。

## 関連資料

- [ER 図](./doc/er_diagram.md)
- BRA シートの取り込み先: [PostgreSQL](./doc/bra_import_destinations.md) / [Apache AGE](./doc/bra_import_age_destinations.md)
- [置き換え前後の DB 比較ガイド](./tool/compare_guide.md)

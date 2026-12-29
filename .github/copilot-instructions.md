# BRA-DB 開発ガイド

## 構成

- `import_bra_project.py` は BRA/BIF のシート CSV を読み込み、検証して PostgreSQL のテーブルと Apache AGE のグラフに書き込む。
- `export_bra_nodes.py` は DB から CSV・JSON・BRA シート形式を出力する。`tool/compare_bra_db.py` は置き換え前後の DB データを比較する。
- `DDL/bradb_ddl.sql` は初期スキーマ。現行スキーマは適用済みのマイグレーションも含めて確認する。既存 DB のスキーマ変更は `DDL/` に後続のマイグレーションを追加し、適用順を `README.md` に反映する。

## データの取り扱い

- 取り込みの変更では、PostgreSQL 側と Apache AGE 側の両方への影響を確認する。置換、両方への書き込み、履歴・ログ記録、整合性チェックはプロジェクト単位の同じトランザクションに保ち、整合性チェックが失敗したらロールバックする。
- `--replace` でも `bradb_import_log` の既存行は削除せず、インポートごとに追記する。Circuit または Connection の件数が減る置換には `--allow_shrink` を必要とする。
- CSV の読み書きを変更する場合は、Project シートの `Review End Line` による取り込み範囲、BRA/BIF の違い（BIF は FRG を読み込まない）、`bra_sheets` 出力との互換性を確認する。必須の `Source of ID` が不正な場合は読み飛ばさず、値のエラーには行番号と Circuit ID を含める。
- CLI やセットアップの変更は `README.md`、取り込み先の変更は該当する `doc/bra_import_destinations.md` / `doc/bra_import_age_destinations.md` に反映する。`doc/past/` は過去資料なので、通常のコード変更では更新しない。

## 検証

- リポジトリのルートで実行する。Python 環境のセットアップは `README.md` に従い、`.venv_bra_db` と `requirements_venv.txt` を使用する。
- DB 不要の `unittest` は次のコマンドで実行する。変更対象に絞る場合は `-p 'test_import_bra_project.py'` のようにファイル名を指定する。

  ```bash
  PYTHONPATH=tool .venv_bra_db/bin/python -m unittest discover -s test_scripts
  ```

- `test_scripts/test_import_bra_project_db.py` は指定先 DB の既存プロジェクトを置換する。DB を使う検証は接続先を明示し、専用の検証 DB でのみ行う。既存の入出力 CSV だけを比較する場合は、`README.md` にある `test_export_bra_nodes_db.py` の CSV 比較モードを使う。
- DB の認証情報は環境変数 `BRA_DB_USER` / `BRA_DB_PASSWORD` で渡し、ファイルやログには残さない。

<!-- mermaid-ai-skills:start -->
## Mermaid Diagrams

When the user asks to create, edit, or visualize a diagram, follow the
instructions in `.github/instructions/mermaid.instructions.md`.
<!-- mermaid-ai-skills:end -->

# DB複製と `--replace` 後の厳密比較

`compare_bra_db.py` は、インポート前に複製したDBを `--before-db`、
`--replace` 後のDBを `--after-db` に指定して、各テーブルの全列を読み取り専用で比較します。
同じホスト・ポート・認証情報で接続できる2つのDBを対象とします。

```bash
# 既存の仮想環境を使用。認証は BRA_DB_USER / BRA_DB_PASSWORD または .pgpass。
.venv_bra_db/bin/python compare_bra_db.py \
  --before-db bra_db_v4_6_backup \
  --after-db bra_db_v4_6 \
  --user your_db_user
```

- `--out` を省略すると、実行開始時のローカル日時を使い、カレントディレクトリからの相対パス
  `compare/report_yyyymmdd.HHMMSS`（例: `compare/report_20261017.211641`）へ出力します。
  `--out /tmp/bra_db_compare_20261017` のように出力先を明示することもできます。
  `bash compare.sh` も同じ既定値を使い、`bash compare.sh --out 出力先` で変更できます。
  同じ秒の再実行などで出力先が既に存在する場合は、上書きせずエラーにします。
- 既定では、`pg_*` と `information_schema` を除く全スキーマの通常・パーティション
  テーブルを自動検出します。`public`、AGEの `bradb_graph`、`ag_catalog` も含みます。
  `--schema public --schema bradb_graph` のように対象を限定することもできます。
  指定スキーマに両DBともテーブルがない場合はエラーにします。
- `ag_catalog.ag_graph`、`ag_catalog.ag_label`、`bradb_graph._ag_label_edge`、
  `bradb_graph._ag_label_vertex` は比較対象から除外します。
- 主キーが共通のテーブルは、主キーで行を突合し、追加・削除と変更列の前後値を報告します。
  主キーがない／異なる場合は、行全体を比較し、重複行の件数差も報告します。
  主キー自体の変更は削除＋追加になります。片側だけのテーブルや列名・型・NOT NULL・
  主キーの差も検出します。
- **自動採番ID、日時、version、履歴、ログは除外しません。**
  AGEの内部IDやエッジの端点IDもそのまま比較するため、再作成で大量の差分が出ることがあります。
  差分ありは「インポート不具合」を自動判定するものではありません。
- AGEラベルの継承による二重集計を防ぐため `SELECT ... FROM ONLY` を使用します。
  パーティションのデータも物理子テーブル側で比較し、親では重複集計しません。
- 値はPostgreSQLのテキスト表現で比較・記録し、小数の精度を落としません。
  SQL NULLはJSONの `null`、空文字は `""` です。JSON・配列・AGEプロパティもテキスト値です。
  JSON型の空白やキー順など、テキスト表現が違う場合も差分になります。
  セッションの時刻帯はUTC、日付などの出力設定は両DBで統一します。
- 出力先には**未作成のディレクトリ**を指定します。`report.md` は全テーブルの件数・
  追加／削除／変更件数の一覧、`report.json` は全差分（省略なし）と列定義です。
  `changed[].columns` に変更列と前後値、`added` / `removed` に行と件数を格納します。
  列の不存在は `before_present` / `after_present` でNULLと区別できます。
  レポートにはDB内の実データが含まれるため、保管・共有先の権限に注意してください。
- 終了コードは **0: 一致、1: 差分あり、2: 接続・読み取り・出力などのエラー**。
  読み取り権限不足や行レベルセキュリティで全行を参照できない場合もエラーにします。
- 両接続を `READ ONLY / REPEATABLE READ` とし、DBへの書き込みは行いません。
  ただし別DB間のスナップショット時刻は完全には同期できません。
  インポート完了後、他の更新・DDL操作を止めた状態で実行してください。
- 全テーブルの**データ**比較用です。ビュー、外部テーブル、マテリアライズドビュー、
  シーケンス現在値、インデックス、関数、権限、その他DDL定義の完全比較は対象外です。
  メモリにはテーブル単位の両DBデータと全差分を保持します。大規模DBでは空き容量に注意してください。

DBに接続しないユニットテスト:

```bash
.venv_bra_db/bin/python -m unittest discover -s test_scripts -p test_compare_bra_db.py -v
```

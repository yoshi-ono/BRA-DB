# BRA-DB v4.4 一式

作成: 2026-08-15 / 山川
対象: スキーマ v4.4 / `import_bra_project.py` v3.4 / `export_bra_nodes.py` v0.6

---

## 1. 中身

```
migrations/   01_v4_to_v41.sql   … v4.0 → v4.1
              02_v41_to_v42.sql  … v4.1 → v4.2
              03_v42_to_v43.sql  … v4.2 → v4.3
              04_v43_to_v44.sql  … v4.3 → v4.4
scripts/      import_bra_project.py  (v3.4)
              export_bra_nodes.py    (v0.6)
docs/         bradb_io_guide_v1_1.md  ※ §5 の注意参照
tools/        cortical_projection_browser.html
```

**ファイル名から版数を外し、番号順にしてあります。** 上から順に流せば現在のスキーマになります。

---

## 2. 適用順序

**既に適用済みのものは飛ばしてください。** 各マイグレーションは冪等なので、再実行しても問題ありません。判断がつかない場合は §3 で現在地を確認できます。

初回は必ずトランザクション内で確認してください。

```bash
psql -d bradb -v ON_ERROR_STOP=1 <<'EOF'
BEGIN;
\i migrations/03_v42_to_v43.sql
\i migrations/04_v43_to_v44.sql
ROLLBACK;   -- まず通るか確認。通ったら COMMIT に変えて本適用
EOF
```

そのうえで取り込み直します。

```bash
python scripts/import_bra_project.py \
  --dir ../csv \
  --project_id YT25ITcAssociativeMemory \
  --roi_circuit_id ITC \
  --tlf "連合記憶を実現する" \
  --contributor "Yoshimasa Tawatsuji" \
  --replace \
  --host localhost --dbname bra_db_v4_2 --user onodera --password xxxxxxxx
```

**`--replace` が必要です。** v4.4 で追加した `extra` 列と `bradb_bra_nodes` は、
再取り込みしないと埋まりません。

---

## 3. 現在地の確認

適用済みの版が分からない場合、以下で判定できます。

```sql
SELECT
  to_regclass('bradb_connections')  IS NOT NULL AS has_v42,
  EXISTS (SELECT 1 FROM information_schema.columns
          WHERE table_name='bradb_local_circuits'
            AND column_name='origin_project_key')  AS has_v43,
  to_regclass('bradb_bra_nodes')    IS NOT NULL AS has_v44;
```

---

## 4. 各マイグレーションの要点

| # | 変更 | 理由 |
|---|---|---|
| 01 | `project_kind` / Circuitマスタ一般化 / 認可フラグ / `node_role` 是正 | BIFのみプロジェクトへの対応と、オントロジーとの不整合修正 |
| 02 | `bradb_connections` / `bradb_source_rows` | WholeBIF-RDB 廃止に伴い、データをBRA-DB内に保持 |
| 03 | `origin_project_key` | `--replace` で通常BRAプロジェクトのCircuitが削除されなかった不具合 |
| 04 | 各テーブルに `extra` / `bradb_bra_nodes` / `bradb_source_rows` 廃止 | データ領域の一本化（下記） |

**04 が今回の設計変更です。** 02 で入れた `bradb_source_rows` を
`--format bra_sheets` の供給源にしていたため、「このプロジェクトのBRAデータは何か」
という問いに対して〈本体テーブル＋AGE（現在の状態）〉と〈原本アーカイブ（取り込み時点）〉の
2つの答えが並立していました。取り込み後に編集が入ると復元が現在の状態を反映しません。

04 では各本体テーブルに `extra JSONB` を持たせ、解釈しない列もそこに収めます。
別テーブルを作らないため、答えが1つになります。あわせて BRANode の属性の正を
SQL層（`bradb_bra_nodes`）へ移し、Circuit と同じ「構造はAGE、属性はSQL」に揃えました。

---

## 5. ドキュメントについての注意

`docs/bradb_io_guide_v1_1.md` は **import v3.2 / export v0.5 時点の記述**です。
以下は反映されていません。

- v4.3 の `origin_project_key`
- v4.4 の `extra` / `bradb_bra_nodes` / `bradb_source_rows` 廃止
- `--format bra_sheets` が本体テーブルからの再構成に変わったこと

§2（共通の語彙とスキーマ）と §6（トラブルシューティング）は引き続き有効です。
全面改訂は、v4.4 の実DB検証が済んでから行う予定です。

---

## 6. 未検証事項

**DB書き込みは実行していません。** 検証はCSV解析・バリデーション・
スタブによる経路確認までです。特に以下をお願いします。

- AGE書き込みの所要時間（Connection 18,398件を1件ずつ `cypher()` で書き込むため）
- `--replace` の `DETACH DELETE` が動作するか
- `bradb_bra_nodes` への書き込みと、AGE BRANode（3プロパティのみ）との整合

シート復元（`--format bra_sheets`）は、本体テーブル経由で168セル中166セルが一致しました。
差分2セルは `(No description)`（空欄を表す定型句）を空に正規化しているためで、意図した挙動です。

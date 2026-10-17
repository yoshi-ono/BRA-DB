# BRA-DB v4.5 一式

作成: 2026-08-15 / 山川
対象: スキーマ v4.5 / `import_bra_project.py` v3.5 / `export_bra_nodes.py` v0.7

---

## 1. 中身

```
migrations/   01_v4_to_v41.sql   … v4.0 → v4.1
              02_v41_to_v42.sql  … v4.1 → v4.2
              03_v42_to_v43.sql  … v4.2 → v4.3
              04_v43_to_v44.sql  … v4.3 → v4.4
              05_v44_to_v45.sql  … v4.4 → v4.5
scripts/      import_bra_project.py  (v3.5)
              export_bra_nodes.py    (v0.7)
docs/         bradb_io_guide_v1_1.md  ※ §6 の注意参照
tools/        cortical_projection_browser.html
```

**ファイル名から版数を外し、番号順にしてあります。** 上から順に流せば現在のスキーマになります。

---

## 2. 適用順序

**既に適用済みのものは飛ばしてください。** 各マイグレーションは冪等なので、
再実行しても問題ありません。判断がつかない場合は §4 で現在地を確認できます。

初回は必ずトランザクション内で確認してください。

```bash
psql -d bradb -v ON_ERROR_STOP=1 <<'EOF'
BEGIN;
\i migrations/03_v42_to_v43.sql
\i migrations/04_v43_to_v44.sql
\i migrations/05_v44_to_v45.sql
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

**`--replace` が必要です。** v4.4 以降で追加した `extra` 列・`bradb_bra_nodes`・
Projectシート第1表の項目は、再取り込みしないと埋まりません。

---

## 3. 各マイグレーションの要点

| # | 変更 | 理由 |
|---|---|---|
| 01 | `project_kind` / Circuitマスタ一般化 / 認可フラグ / `node_role` 是正 | BIFのみプロジェクトへの対応と、オントロジーとの不整合修正 |
| 02 | `bradb_connections` / `bradb_source_rows` | WholeBIF-RDB 廃止に伴い、データをBRA-DB内に保持 |
| 03 | `origin_project_key` | `--replace` で通常BRAプロジェクトのCircuitが削除されなかった不具合 |
| 04 | 各テーブルに `extra` / `bradb_bra_nodes` / `bradb_source_rows` 廃止 | データ領域の一本化 |
| 05 | `public_comment` / `bra_version` | Projectシート第1表への対応 |

### 04 について（設計変更）

02 で入れた `bradb_source_rows` を `--format bra_sheets` の供給源にしていたため、
「このプロジェクトのBRAデータは何か」という問いに対して
〈本体テーブル＋AGE（現在の状態）〉と〈原本アーカイブ（取り込み時点）〉の
2つの答えが並立していました。取り込み後に編集が入ると復元が現在の状態を反映しません。

04 では各本体テーブルに `extra JSONB` を持たせ、解釈しない列もそこに収めます。
別テーブルを作らないため、答えが1つになります。あわせて BRANode の属性の正を
SQL層（`bradb_bra_nodes`）へ移し、Circuit と同じ「構造はAGE、属性はSQL」に揃えました。

### 05 について

テンプレートへの `Public Comment` 列追加にあわせた対応です。

確認したところ、**Projectシート第1表**
（Contributor / Project ID / List of contributors / Description / BRA version）
**は取り込みで一度も解析されていませんでした。**
`bradb_projects.contributors` と `description` は列が存在するにもかかわらず常に NULL で、
`contributor` は CLI 引数から取っていました。Public Comment 列を足しても
同じように捨てられる状態だったため、第1表全体を解析するようにしています。

列は位置ではなく**列名で対応づける**ので、今後さらに列が増えても壊れません。
未対応の列名はログに出したうえで、`sheet_meta` に原本として残ります。

---

## 4. 現在地の確認

適用済みの版が分からない場合、以下で判定できます。

```sql
SELECT
  to_regclass('bradb_connections') IS NOT NULL AS has_v42,
  EXISTS (SELECT 1 FROM information_schema.columns
          WHERE table_name='bradb_local_circuits'
            AND column_name='origin_project_key') AS has_v43,
  to_regclass('bradb_bra_nodes')   IS NOT NULL AS has_v44,
  EXISTS (SELECT 1 FROM information_schema.columns
          WHERE table_name='bradb_projects'
            AND column_name='public_comment')    AS has_v45;
```

---

## 5. export v0.7 での修正

**`--list nodes` の出力が `R.XXXX` だけになっていた不具合を修正しました。**

既定で `node_role='Requirement'` に絞る実装になっていたためです。
既定を全ロールに変更し、絞り込みは `--role` で明示指定する形にしました
（`--all_roles` は互換のため受理しますが、指定は不要です）。

```bash
python scripts/export_bra_nodes.py --list nodes --project_id P ...        # 全ノード（既定）
python scripts/export_bra_nodes.py --list nodes --role Requirement ...    # R.ノードのみ
```

あわせて取得元を AGE から SQL層（`bradb_bra_nodes`）へ移しています。
v3.4 で `capability` 等の属性が AGE から外れており、そのままでは
`capability` が常に空になるためです。出力列に `requirements` と `circuit_id` も加えました。

---

## 6. ドキュメントについての注意

`docs/bradb_io_guide_v1_1.md` は **import v3.2 / export v0.5 時点の記述**です。
v4.3 以降の変更（`origin_project_key`・`extra`・`bradb_bra_nodes`・
Projectシート第1表・`--list nodes` の既定変更）は反映されていません。

§2（共通の語彙とスキーマ）と §6（トラブルシューティング）は引き続き有効です。
全面改訂は、実DBでの検証が済んでから行う予定です。

---

## 7. 未検証事項

**DB書き込みは実行していません。** 検証はCSV解析・バリデーション・
スタブによる経路確認までです。特に以下をお願いします。

- AGE書き込みの所要時間（Connection 18,398件を1件ずつ `cypher()` で書き込むため）
- `--replace` の `DETACH DELETE` が動作するか
- `bradb_bra_nodes` への書き込みと、AGE BRANode（3プロパティのみ）との整合

シート復元（`--format bra_sheets`）は、本体テーブル経由で168セル中166セルが一致しました。
差分2セルは `(No description)`（空欄を表す定型句）を空に正規化しているためで、意図した挙動です。

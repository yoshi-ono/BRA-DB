## Plan: ノード更新・削除の履歴化

`public.bradb_bra_nodes` のUPDATE/DELETEをDBトリガーで記録する。UPDATE後トリガーは更新前のOLD行を履歴化し、変更された列名を既存の`change_note`に記録する。削除後も保持できるよう履歴表にJSONBスナップショットを追加する。初回INSERTの履歴は既存アプリ処理を維持する。

**Steps**
1. `DDL/bradb_migration_v46_to_v46tr.sql` で履歴表に全列JSONB snapshotを追加し、変更列名は既存の`change_note`に保存する。既存履歴のsnapshotは過去値を復元できないためNULLとする。`change_type`に`delete`を許可し、カスケード削除時に参照先FKで履歴INSERTが失敗しないよう、履歴表からprojectへのFKを削除する。元の`project_key`は履歴列とsnapshotの両方に保持する。
2. migrationにトリガーを実装する。BEFORE UPDATEで`current_version`を旧値+1にし、AFTER UPDATEでOLD行全列を記録して履歴versionには`OLD.current_version`を使う。AFTER DELETEもOLD全列を記録し、versionは`OLD.current_version`とする。変更者はアプリ設定値`bradb.changed_by`を優先し、未設定時は`session_user`。UPDATEのchange_type/noteはトランザクション設定値から読み、未設定のtypeは`update`、DELETEは`delete`固定とする。UPDATEでは変更メモを保持し、改行に続けて`changed_columns: ["capability", "comments"]`の形式で列名を付記する。
3. `import_bra_project.py`の`import_project()`でアプリ設定値をトランザクション内に設定する。`write_to_sql()`のアプリ側version加算を除去し、version管理をトリガーへ集約する。`write_history()`は初回INSERT履歴を引き続き記録する。UPDATEのOLD状態は各UPDATEイベントごとに追加するため、初期履歴と同じversion番号の履歴行が存在する場合がある。
4. `check_integrity()`のノード件数照合を履歴表から`bradb_bra_nodes`へ変更する。削除済みノードの保持履歴を現存数として数えない。
5. 単体・DB統合テストでUPDATE/DELETE履歴、OLD snapshot、version、メタデータ、カスケード削除後の保持、初期履歴と同じversionのイベント行を検証する。

**Relevant files**
- `DDL/bradb_migration_v46_to_v46tr.sql` — v4.6trの列・制約・FK・トリガー変更。
- `import_bra_project.py` — `write_to_sql()`のversion更新、`write_history()`の初期履歴、`import_project()`の設定値、`check_integrity()`の現存ノード照合。
- `test_scripts/test_import_bra_project.py` — import処理とトランザクション設定の単体テスト。
- `test_scripts/test_import_bra_project_db.py` — DBトリガーおよび親プロジェクト削除の統合検証。
- `bra_db_v4_6_SchemaOnly_20260923dump.sql` — v4.6スキーマ参照用。v4.6 baselineは書き換えず、新版dumpが必要なら移行適用後に別途生成する。

**Verification**
1. v4.6検証DBへmigrationを適用し、関数・トリガー・制約作成を確認する。
2. UPDATEで現行versionが一度だけ増え、OLD全列とactor/type/noteが記録され、履歴versionが`OLD.current_version`になることを確認する。メモがない場合や同値UPDATEでも変更列情報が記録されること、初期履歴と同一versionになるケースも確認する。
3. 行DELETEと親プロジェクトのカスケードDELETEで`delete`イベントとOLD snapshotが残り、親削除後もsnapshot内のproject_keyを保持することを確認する。
4. 初回INSERT履歴が一度だけ作られること、replace後のインポートで現存ノード件数によるintegrity checkが通ることを確認する。
5. `python -m unittest test_scripts.test_import_bra_project` と専用v4.6tr検証DBで対象統合テストを実行する。

**Decisions**
- 対象はUPDATEとDELETE。INSERTの初回履歴は既存`write_history()`に残す。
- `--replace`を含め、プロジェクト削除に伴うカスケードDELETEも記録する。履歴表から親FKを削除し、元の`project_key`を保持する。
- 既存の型付き履歴列は互換性のため維持し、JSONB全列snapshotを追加する。過去行のsnapshotはNULL。
- UPDATE後トリガーはOLD行を記録し、履歴versionはOLD.current_version。初期履歴と重複する版番号も別イベントとして記録。同値UPDATEも対象。DELETEはOLD行を記録し、versionはOLD.current_version。
- UPDATEではOLD/NEWをJSONBで比較し、変更列名を`change_note`にJSON配列として追記する。トリガーが更新する`current_version`と`updated_at`は除外し、同値UPDATEでは空配列`[]`を記録する。DELETEのメモには追記しない。
- 旧案の`changed_columns`列が既に存在するDBでは、過去データを保護するため列・値の自動削除や`change_note`への転記はしない。
- 変更者はアプリ設定値を使い、直接SQLで未設定なら`session_user`を記録する。
- AGEグラフ同期や、既存履歴から過去全列を復元する作業は対象外。

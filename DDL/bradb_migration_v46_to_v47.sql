-- =============================================================================
-- BRA-DB マイグレーション  v4.6 → v4.7
-- 対象: v4.6 適用済み、または Source of ID 変更前の v4.7 のデータベース
-- 目的: BRAシートの入力列を列化し、Source of ID の型と値域を更新する
--
-- 背景:
--   export_bra_nodes.py の BRA_SHEET_INPUT_FIELDS（BRAシートの手動入力列）のうち、
--   次の項目は専用列を持たず、extra JSONB や AGE エッジにのみ保持されていた。
--     FRG         : Subnodes / Projected Circuits（AGEエッジのみ。元の並び順は失われる）
--                   Capability&Mechanism（capability / mechanism に分割。符号化スキーム部は失われる）
--                   Implementation of Uniform Circuit（extra）
--                   Requirements Realization by Interface（extra）
--     Connections : Project ID（extra）
--   また次の項目は列対応（mapped）があるのに、どこにも保存されていなかった。
--     References  : Contributor（contributor には取り込み実行者が入り、シートの値は捨てていた）
--                   Project ID
--     Circuits    : Super Class / Project ID
--
-- 変更の要点:
--   1. bradb_bra_nodes に5列を追加
--   2. bradb_connections に sheet_project_id を追加
--   3. bradb_literature に sheet_contributor / sheet_project_id を追加
--   4. bradb_local_circuits に super_class / sheet_project_id を追加
--   5. 既存データの extra に入っている値を新しい列へ移し、
--      bradb_projects.sheet_headers の列対応（mapped）を更新する
--   6. bradb_circuits ビューを廃止し、Source of ID に HOMBA と文献引用を許可する
--
-- Subnodes / Projected Circuits / Capability&Mechanism の原文は既存データに残っていない。
-- これらは再取り込みで埋まる。NULL の間、エクスポートは従来どおり
-- AGEエッジと capability / mechanism から復元する。
-- References / Circuits の4項目も既存データに残っていないため、再取り込みで埋まる。
--
-- 冪等。1トランザクションで実行する（psql --single-transaction または BEGIN / COMMIT）。
-- =============================================================================

--BEGIN;

-- 初期DDLから構築したDBとダンプから復元したDBでは配置スキーマが異なる。
SET LOCAL search_path = ag_catalog, public;

-- -----------------------------------------------------------------------------
-- 1. bradb_bra_nodes への列追加
-- -----------------------------------------------------------------------------
-- 構造の正は引き続き AGE の SUBNODE / PROJECTS_TO エッジ、
-- 属性の正は capability / mechanism とする。
-- 新しい列はシート上の原文（並び順・符号化スキームを含む）を保持する。

ALTER TABLE bradb_bra_nodes
    ADD COLUMN IF NOT EXISTS subnodes                              JSONB,
    ADD COLUMN IF NOT EXISTS projected_circuits                    JSONB,
    ADD COLUMN IF NOT EXISTS capability_mechanism                  TEXT,
    ADD COLUMN IF NOT EXISTS implementation_of_uniform_circuit     TEXT,
    ADD COLUMN IF NOT EXISTS requirements_realization_by_interface TEXT;

COMMENT ON COLUMN bradb_bra_nodes.subnodes IS
    'FRGシート Subnodes 列（シート上の順序）。格納フォーマット: ["node_id_1", ...]。構造の正はAGEのSUBNODEエッジ';
COMMENT ON COLUMN bradb_bra_nodes.projected_circuits IS
    'FRGシート Projected Circuits 列（シート上の順序）。格納フォーマット: ["circuit_id_1", ...]。構造の正はAGEのPROJECTS_TOエッジ';
COMMENT ON COLUMN bradb_bra_nodes.capability_mechanism IS
    'FRGシート Capability&Mechanism 列の原文。capability / mechanism はこれを分割した値';
COMMENT ON COLUMN bradb_bra_nodes.implementation_of_uniform_circuit IS
    'FRGシート Implementation of Uniform Circuit 列';
COMMENT ON COLUMN bradb_bra_nodes.requirements_realization_by_interface IS
    'FRGシート Requirements Realization by Interface 列';

-- -----------------------------------------------------------------------------
-- 2. bradb_connections への列追加
-- -----------------------------------------------------------------------------
-- 列名を project_id にしないのは、bradb_projects と USING (project_key) で
-- 結合する既存クエリの project_id が曖昧になるため。

ALTER TABLE bradb_connections
    ADD COLUMN IF NOT EXISTS sheet_project_id TEXT;

COMMENT ON COLUMN bradb_connections.sheet_project_id IS
    'Connectionsシート Project ID 列の値（シート記載のまま）。所属プロジェクトは project_key';

-- -----------------------------------------------------------------------------
-- 3. bradb_literature への列追加
-- -----------------------------------------------------------------------------
-- contributor は取り込み実行者（NOT NULL）のまま残し、シートの値は別列に持つ。
-- シートの Contributor 列は空欄が多く、実行者で補うと元の値に戻せないため。

ALTER TABLE bradb_literature
    ADD COLUMN IF NOT EXISTS sheet_contributor TEXT,
    ADD COLUMN IF NOT EXISTS sheet_project_id  TEXT;

COMMENT ON COLUMN bradb_literature.sheet_contributor IS
    'Referencesシート Contributor 列の値（シート記載のまま）。contributor は取り込み実行者';
COMMENT ON COLUMN bradb_literature.sheet_project_id IS
    'Referencesシート Project ID 列の値（シート記載のまま）';

-- -----------------------------------------------------------------------------
-- 4. bradb_local_circuits への列追加
-- -----------------------------------------------------------------------------
-- Super Class は "NCx" のような単独値と "NCx; Junction" のような列挙が混在するため、
-- 分割せず原文で持つ。

ALTER TABLE bradb_local_circuits
    ADD COLUMN IF NOT EXISTS super_class      TEXT,
    ADD COLUMN IF NOT EXISTS sheet_project_id TEXT;

COMMENT ON COLUMN bradb_local_circuits.super_class IS
    'Circuitsシート Super Class 列の原文';
COMMENT ON COLUMN bradb_local_circuits.sheet_project_id IS
    'Circuitsシート Project ID 列の値（シート記載のまま）。定義元プロジェクトは origin_project_key';

-- -----------------------------------------------------------------------------
-- 5. 既存データの extra から新しい列へ移す
-- -----------------------------------------------------------------------------
-- extra のキーはシートの列名（前後の空白を除いたもの）。
-- シート復元が新しい列から値を読むよう、sheet_headers の mapped も更新する。
-- FRGシートは前半（0-27）にCircuit側の転記列が並ぶため、取り込みと同じく
-- index 28 以降のみを対象にする。

DO $$
DECLARE
    p      RECORD;
    spec   RECORD;
    col    RECORD;
BEGIN
    FOR p IN
        SELECT project_key, sheet_headers
        FROM   bradb_projects
        WHERE  sheet_headers IS NOT NULL
    LOOP
        FOR spec IN
            SELECT * FROM (VALUES
                ('frg',         'bradb_bra_nodes',   28,
                 'implementation of uniform circuit',     'implementation_of_uniform_circuit',
                 'implementation_of_uniform_circuit'),
                ('frg',         'bradb_bra_nodes',   28,
                 'requirements realization by interface', 'requirements_realization_by_interface',
                 'requirements_realization_by_interface'),
                ('connections', 'bradb_connections', 0,
                 'project id',                            'project_id',
                 'sheet_project_id')
            ) AS v(sheet, tbl, start_at, header_name, mapped_key, db_col)
        LOOP
            CONTINUE WHEN p.sheet_headers -> spec.sheet IS NULL;
            -- 既に対応づけ済み（再実行時）なら何もしない
            CONTINUE WHEN EXISTS (
                SELECT 1
                FROM   jsonb_each_text(COALESCE(p.sheet_headers -> spec.sheet -> 'mapped',
                                                '{}'::jsonb)) m
                WHERE  m.value = spec.mapped_key
            );

            SELECT (c.ord - 1) AS idx, btrim(c.name) AS name
            INTO   col
            FROM   jsonb_array_elements_text(p.sheet_headers -> spec.sheet -> 'columns')
                       WITH ORDINALITY AS c(name, ord)
            WHERE  c.ord - 1 >= spec.start_at
            AND    lower(btrim(c.name)) = spec.header_name
            AND    NOT COALESCE(p.sheet_headers -> spec.sheet -> 'mapped', '{}'::jsonb)
                       ? (c.ord - 1)::text
            ORDER BY c.ord
            LIMIT 1;
            CONTINUE WHEN NOT FOUND;

            EXECUTE format(
                'UPDATE %I SET %I = extra ->> $1, '
                '       extra = NULLIF(extra - $1, ''{}''::jsonb) '
                'WHERE project_key = $2 AND extra ? $1',
                spec.tbl, spec.db_col)
            USING col.name, p.project_key;

            p.sheet_headers := jsonb_set(
                p.sheet_headers,
                ARRAY[spec.sheet, 'mapped'],
                COALESCE(p.sheet_headers -> spec.sheet -> 'mapped', '{}'::jsonb)
                    || jsonb_build_object(col.idx::text, spec.mapped_key));
        END LOOP;

        UPDATE bradb_projects
        SET    sheet_headers = p.sheet_headers
        WHERE  project_key = p.project_key
        AND    sheet_headers IS DISTINCT FROM p.sheet_headers;
    END LOOP;
END $$;

-- -----------------------------------------------------------------------------
-- 6. bradb_circuits ビューの廃止と Source of ID の型・値域の更新
-- -----------------------------------------------------------------------------
-- 外部の依存オブジェクトは連鎖削除しない。
DROP VIEW IF EXISTS bradb_circuits RESTRICT;

ALTER TABLE bradb_local_circuits
    DROP CONSTRAINT chk_lc_source_of_id,
    ALTER COLUMN source_of_id TYPE TEXT USING (
        CASE WHEN upper(source_of_id COLLATE "C") IN ('DHBA', 'MBA', 'UBERON', 'BNA', 'HOMBA')
             THEN upper(source_of_id COLLATE "C")
             ELSE source_of_id
        END
    );

-- 既存の reference は残し、新規登録・更新にだけ新しい値域を適用する。
ALTER TABLE bradb_local_circuits
    ADD CONSTRAINT chk_lc_source_of_id CHECK (
        source_of_id COLLATE "C" IN ('DHBA', 'MBA', 'UBERON', 'BNA', 'HOMBA')
        OR lower(source_of_id COLLATE "C") IN ('makeshift', 'collection')
        OR source_of_id COLLATE "C" LIKE '[%]'
    ) NOT VALID;

-- -----------------------------------------------------------------------------
-- 7. 適用後の確認クエリ（手動実行用・コメント）
-- -----------------------------------------------------------------------------
-- 新しい列の充足状況:
--   SELECT p.project_id,
--          COUNT(n.subnodes)                              AS subnodes,
--          COUNT(n.projected_circuits)                    AS projected_circuits,
--          COUNT(n.capability_mechanism)                  AS capability_mechanism,
--          COUNT(n.implementation_of_uniform_circuit)     AS impl_of_uniform,
--          COUNT(n.requirements_realization_by_interface) AS req_by_interface
--   FROM bradb_bra_nodes n JOIN bradb_projects p USING (project_key)
--   GROUP BY 1 ORDER BY 1;
--
-- extra に残っていないか:
--   SELECT COUNT(*) FROM bradb_bra_nodes
--   WHERE extra ?| ARRAY['Implementation of Uniform Circuit',
--                        'Requirements Realization by Interface'];
--   SELECT COUNT(*) FROM bradb_connections WHERE extra ? 'Project ID';
--
-- References / Circuits の新しい列（再取り込み後に埋まる）:
--   SELECT COUNT(sheet_contributor), COUNT(sheet_project_id) FROM bradb_literature;
--   SELECT COUNT(super_class), COUNT(sheet_project_id) FROM bradb_local_circuits;

--COMMIT;

-- =============================================================================
-- 本適用前の確認は COMMIT の代わりに ROLLBACK する。
-- コミット後に戻す必要がある場合は、適用前のバックアップから復元する。
-- =============================================================================

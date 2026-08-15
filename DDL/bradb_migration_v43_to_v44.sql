-- =============================================================================
-- BRA-DB マイグレーション  v4.3 → v4.4
-- 対象: bradb_migration_v42_to_v43.sql 適用済みのデータベース
-- 目的: BRAシートの全列を本体テーブルに保持し、データ領域を一本化する
--
-- 背景（小野寺さん指摘・2026-08-15）:
--   v4.2 で導入した bradb_source_rows（原本行アーカイブ）は、
--   --format bra_sheets の供給源として使われていた。その結果、
--   「このプロジェクトのBRAデータは何か」という問いに対して
--     ・本体テーブル + AGE（現在の状態）
--     ・bradb_source_rows（取り込み時点の原本）
--   という2つの答えが並立していた。
--   bradb_source_rows は取り込み時にINSERTされるのみで更新経路がないため、
--   Human-on-the-Loop による編集（change_type: update / ai_revision / merge）が
--   入ると、復元結果が現在の状態を反映しなくなる。
--
--   これは v3.0 決定③（AGE/SQL間の二重管理を排する）が避けようとしたものと
--   同じ構図である。アーカイブとして参照される限りは問題なかったが、
--   復元の供給源にした時点で生データと競合する第二の表現になっていた。
--
-- 変更の要点:
--   1. 各本体テーブルに extra JSONB を追加。
--      取り込みが解釈しない列をここに保持し、シートの全列を失わない。
--      別テーブルではなく本体に持たせることで、データ領域を一本化する。
--   2. bradb_bra_nodes を新設（BRANodeの現在状態・SQL層が属性の正）。
--      v3.0 決定③（bradb_frg_node_current の廃止）を意図的に取り消す。
--      FRGシートは76列あり、AGEのスキーマレスなプロパティでは
--      型・制約・集計のいずれも扱いにくいため。
--      Circuit は既に bradb_local_circuits が属性の正であり、
--      BRANode も同じ扱いに揃えることで設計が単純になる。
--      AGE層は構造（SUBNODE / PROJECTS_TO / MAPS_TO_*）と
--      探索に要る最小限のプロパティのみを持つ。
--   3. bradb_projects に sheet_headers / sheet_meta を追加。
--      復元時の列順と、Projectシート（縦持ちメタ情報）を保持する。
--   4. bradb_source_rows を廃止。
--
-- 冪等。再実行しても同じ結果になる。
-- =============================================================================

--BEGIN;

-- -----------------------------------------------------------------------------
-- 1. bradb_bra_nodes（BRANodeの現在状態）
-- -----------------------------------------------------------------------------
-- 設計意図:
--   FRGシートの解釈済み列を明示的に持ち、それ以外は extra に保持する。
--   AGE層の BRANode は node_id / project_id / node_role のみを持ち、
--   グラフ探索の起点として機能する（属性はこの表を参照する）。
--
--   bradb_bra_node_history は従来どおりバージョン履歴を保持する。
--   本表は「現在の状態」、履歴表は「変更の記録」で役割が異なる。

CREATE TABLE IF NOT EXISTS bradb_bra_nodes (
    bra_node_key     SERIAL PRIMARY KEY,
    project_key      INTEGER      NOT NULL REFERENCES bradb_projects(project_key)
                         ON DELETE CASCADE,
    node_id          VARCHAR(200) NOT NULL,
    source_row_no    INTEGER,

    -- FRGシート解釈済み列
    node_role        VARCHAR(20)  NOT NULL,
    capability       TEXT,
    requirements     TEXT,
    output_semantics TEXT,
    interface        TEXT,
    implementation   TEXT,
    region_category  VARCHAR(20),
    circuit_id       VARCHAR(100),          -- U.ノードが参照するCircuit
    comments         TEXT,

    -- 取り込みが解釈しない列（列名 → 値）
    extra            JSONB,

    current_version  INTEGER      NOT NULL DEFAULT 1,
    contributor      VARCHAR(200),
    created_at       TIMESTAMP    NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMP    NOT NULL DEFAULT NOW(),
    UNIQUE (project_key, node_id)
);

ALTER TABLE bradb_bra_nodes DROP CONSTRAINT IF EXISTS chk_bn_node_role;
ALTER TABLE bradb_bra_nodes ADD  CONSTRAINT chk_bn_node_role
    CHECK (node_role IN ('Requirement', 'Capability', 'Uniform', 'Assembly'));

ALTER TABLE bradb_bra_nodes DROP CONSTRAINT IF EXISTS chk_bn_region_category;
ALTER TABLE bradb_bra_nodes ADD  CONSTRAINT chk_bn_region_category
    CHECK (region_category IS NULL OR region_category IN
           ('inROI', 'outROI', 'input', 'output', 'input/output'));

CREATE INDEX IF NOT EXISTS idx_bn_project ON bradb_bra_nodes(project_key);
CREATE INDEX IF NOT EXISTS idx_bn_node    ON bradb_bra_nodes(node_id);
CREATE INDEX IF NOT EXISTS idx_bn_role    ON bradb_bra_nodes(node_role);
CREATE INDEX IF NOT EXISTS idx_bn_circuit ON bradb_bra_nodes(circuit_id);
CREATE INDEX IF NOT EXISTS idx_bn_extra   ON bradb_bra_nodes USING GIN(extra);

COMMENT ON TABLE  bradb_bra_nodes IS
    'BRANodeの現在状態。SQL層が属性の正、AGE層は構造探索用の最小限プロパティのみ';
COMMENT ON COLUMN bradb_bra_nodes.extra IS
    'FRGシートのうち取り込みが解釈しない列（列名→値）。シート復元時に用いる';
COMMENT ON COLUMN bradb_bra_nodes.source_row_no IS
    'FRGシート上の行番号（1始まり・ヘッダー除く）。復元時の行順に用いる';

-- -----------------------------------------------------------------------------
-- 2. 各本体テーブルに extra / source_row_no を追加
-- -----------------------------------------------------------------------------

ALTER TABLE bradb_local_circuits
    ADD COLUMN IF NOT EXISTS extra         JSONB,
    ADD COLUMN IF NOT EXISTS source_row_no INTEGER;

ALTER TABLE bradb_connections
    ADD COLUMN IF NOT EXISTS extra JSONB;

ALTER TABLE bradb_literature
    ADD COLUMN IF NOT EXISTS extra         JSONB,
    ADD COLUMN IF NOT EXISTS source_row_no INTEGER;

CREATE INDEX IF NOT EXISTS idx_lc_extra   ON bradb_local_circuits USING GIN(extra);
CREATE INDEX IF NOT EXISTS idx_conn_extra ON bradb_connections    USING GIN(extra);
CREATE INDEX IF NOT EXISTS idx_lit_extra  ON bradb_literature     USING GIN(extra);

COMMENT ON COLUMN bradb_local_circuits.extra IS
    'Circuitsシートのうち取り込みが解釈しない列（列名→値）';
COMMENT ON COLUMN bradb_connections.extra IS
    'Connectionsシートのうち取り込みが解釈しない列（信頼度スコア・レビュー列等）';
COMMENT ON COLUMN bradb_literature.extra IS
    'Referencesシートのうち取り込みが解釈しない列';

-- -----------------------------------------------------------------------------
-- 3. bradb_projects にシート構造の情報を追加
-- -----------------------------------------------------------------------------
-- sheet_headers: {sheet: {"columns": [列名...], "mapped": {"列index": "DB列名"}}}
--   復元時の列順と、どの列がDB列に対応するかを保持する。
--   mapped に無い列は各テーブルの extra から取り出す。
-- sheet_meta:    Projectシートの原本。縦持ちで複数の表が積まれた構造のため、
--   行＝エンティティのテーブルに写せない。

ALTER TABLE bradb_projects
    ADD COLUMN IF NOT EXISTS sheet_headers JSONB,
    ADD COLUMN IF NOT EXISTS sheet_meta    JSONB;

COMMENT ON COLUMN bradb_projects.sheet_headers IS
    'BRAシートの列順とDB列への対応。--format bra_sheets での復元に用いる';
COMMENT ON COLUMN bradb_projects.sheet_meta IS
    'Projectシートの原本（縦持ちメタ情報。行＝エンティティに写せないため生保持）';

-- -----------------------------------------------------------------------------
-- 4. bradb_source_rows の廃止
-- -----------------------------------------------------------------------------
-- 役割は各テーブルの extra と bradb_projects.sheet_headers / sheet_meta に移した。
-- 復元は本体テーブルからの SELECT のみで行うため、この表は不要になる。

DROP TABLE IF EXISTS bradb_source_rows;

-- -----------------------------------------------------------------------------
-- 5. 適用後の確認クエリ（手動実行用・コメント）
-- -----------------------------------------------------------------------------
-- ノードの保持状況:
--   SELECT p.project_id, n.node_role, COUNT(*)
--   FROM bradb_bra_nodes n JOIN bradb_projects p USING (project_key)
--   GROUP BY 1, 2 ORDER BY 1, 2;
--
-- 解釈されなかった列の把握（Connectionsの例）:
--   SELECT DISTINCT jsonb_object_keys(extra) FROM bradb_connections ORDER BY 1;
--
-- extra から値を取り出す（信頼度スコアの例）:
--   SELECT sender_circuit_id, receiver_circuit_id,
--          extra->>'Credibility rating (CR)' AS cr
--   FROM bradb_connections WHERE extra ? 'Credibility rating (CR)';
--
-- AGE と SQL のノード整合:
--   SELECT COUNT(*) FROM bradb_bra_nodes n JOIN bradb_projects p USING (project_key)
--   WHERE p.project_id = 'YT25ITcAssociativeMemory';

--COMMIT;

-- =============================================================================
-- AGEグラフ層の変更（DDLでは表現されないため、仕様として記載）
-- =============================================================================
-- BRANode は属性をSQL層（bradb_bra_nodes）へ移し、以下のみを保持する。
--   node_id / project_id / node_role
-- 構造（SUBNODE / PROJECTS_TO / MAPS_TO_BIF / MAPS_TO_LOCAL）は従来どおり。
-- =============================================================================

-- =============================================================================
-- ロールバック（必要な場合）
-- =============================================================================
-- 注意: bradb_source_rows は DROP されており、内容は復元できない。
--       ロールバック前に、必要であれば --replace での再取り込みで作り直すこと。
-- BEGIN;
-- ALTER TABLE bradb_projects      DROP COLUMN IF EXISTS sheet_headers,
--                                 DROP COLUMN IF EXISTS sheet_meta;
-- ALTER TABLE bradb_literature    DROP COLUMN IF EXISTS extra, DROP COLUMN IF EXISTS source_row_no;
-- ALTER TABLE bradb_connections   DROP COLUMN IF EXISTS extra;
-- ALTER TABLE bradb_local_circuits DROP COLUMN IF EXISTS extra, DROP COLUMN IF EXISTS source_row_no;
-- DROP TABLE IF EXISTS bradb_bra_nodes;
-- COMMIT;

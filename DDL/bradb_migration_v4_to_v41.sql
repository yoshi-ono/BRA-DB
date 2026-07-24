-- =============================================================================
-- BRA-DB マイグレーション  v4.0 → v4.1
-- 対象: bradb_ddl_v4.sql で構築済みのデータベース
-- 目的: 新皮質BIFの取り込み（プランB）に必要なスキーマ変更
--
-- 変更の要点:
--   1. プロジェクト種別（bra / bif）を導入し、BIFのみのプロジェクトを許容する
--   2. bradb_local_circuits を Circuit マスタに一般化する（local / bif）
--   3. 認可フラグ（approval_status / approval_source / verified_at）を導入する
--   4. node_role の値域を BRAオントロジー 5.1.1節 に合わせる（不具合修正）
--
-- 設計上の注意:
--   - 既存行はすべて従来の意味のまま残る（後方互換）
--   - layer 列にはCHECK制約を付けない。層プレフィックスは将来変更されうるため
--     （L5 → L5IT 等）、固定集合として扱わない
--   - 冪等。再実行しても同じ結果になる
-- =============================================================================

BEGIN;

-- -----------------------------------------------------------------------------
-- 1. bradb_projects: プロジェクト種別
-- -----------------------------------------------------------------------------
-- BRA駆動開発では BIF のみを登録するプロジェクトを認めている。
-- そのようなプロジェクトは TLF（最上位機能）を持たないため、
-- tlf_description を NULL 許容にし、種別による条件付き必須に置き換える。
-- 単に NOT NULL を外すだけにすると通常のBRAプロジェクトで
-- TLFの記入漏れを検出できなくなるため、種別で厳しさを分ける。

ALTER TABLE bradb_projects
    ADD COLUMN IF NOT EXISTS project_kind VARCHAR(10) NOT NULL DEFAULT 'bra';

ALTER TABLE bradb_projects DROP CONSTRAINT IF EXISTS chk_proj_kind;
ALTER TABLE bradb_projects ADD  CONSTRAINT chk_proj_kind
    CHECK (project_kind IN ('bra', 'bif'));

ALTER TABLE bradb_projects ALTER COLUMN tlf_description DROP NOT NULL;

ALTER TABLE bradb_projects DROP CONSTRAINT IF EXISTS chk_proj_tlf_required;
ALTER TABLE bradb_projects ADD  CONSTRAINT chk_proj_tlf_required
    CHECK (project_kind <> 'bra' OR tlf_description IS NOT NULL);

CREATE INDEX IF NOT EXISTS idx_proj_kind ON bradb_projects(project_kind);

COMMENT ON COLUMN bradb_projects.project_kind IS
    'bra=HCD/FRGを含む通常のプロジェクト / bif=BIFのみを登録するプロジェクト';
COMMENT ON COLUMN bradb_projects.tlf_description IS
    'TLF（最上位機能）の説明。project_kind=''bra'' では必須、''bif'' では省略可';

-- -----------------------------------------------------------------------------
-- 2. bradb_local_circuits: Circuit マスタへの一般化
-- -----------------------------------------------------------------------------
-- v4.0 は「WholeBIF-RDB由来CircuitはIDのみ参照するため本DBには格納しない」
-- という前提だった。新皮質BIFをBRA-DBに実体として持つため、この前提を更新し、
-- 本テーブルを local / bif 双方を収容する Circuit マスタとする。
-- テーブル名は互換のため変更せず、参照用に bradb_circuits ビューを用意する（§5）。

ALTER TABLE bradb_local_circuits
    ADD COLUMN IF NOT EXISTS circuit_kind    VARCHAR(10)  NOT NULL DEFAULT 'local',
    ADD COLUMN IF NOT EXISTS region          VARCHAR(100),
    ADD COLUMN IF NOT EXISTS layer           VARCHAR(20),
    ADD COLUMN IF NOT EXISTS approval_status VARCHAR(20)  NOT NULL DEFAULT 'unverified',
    ADD COLUMN IF NOT EXISTS approval_source VARCHAR(100),
    ADD COLUMN IF NOT EXISTS verified_at     TIMESTAMP;

ALTER TABLE bradb_local_circuits DROP CONSTRAINT IF EXISTS chk_lc_kind;
ALTER TABLE bradb_local_circuits ADD  CONSTRAINT chk_lc_kind
    CHECK (circuit_kind IN ('local', 'bif'));

-- 認可フラグ
--   approved    : 承認済みBIFプロジェクトに登録されている
--   provisional : 暫定版として登録されている
--   unverified  : 未検証（作りかけ・審査前のローカル定義）
ALTER TABLE bradb_local_circuits DROP CONSTRAINT IF EXISTS chk_lc_approval_status;
ALTER TABLE bradb_local_circuits ADD  CONSTRAINT chk_lc_approval_status
    CHECK (approval_status IN ('approved', 'provisional', 'unverified'));

-- 承認・暫定と判定したなら、その根拠（出所と版数）を必ず残す。
-- 例: 'YT26NeocortexBIF' / 'WholeBIF_20260801'
ALTER TABLE bradb_local_circuits DROP CONSTRAINT IF EXISTS chk_lc_approval_source;
ALTER TABLE bradb_local_circuits ADD  CONSTRAINT chk_lc_approval_source
    CHECK (approval_status = 'unverified' OR approval_source IS NOT NULL);

-- source_of_id: BIF由来Circuitはオントロジー由来のIDを持つため値域を拡張する。
-- v4.0 のインライン CHECK は自動命名されているため、定義を検索して削除する。
DO $$
DECLARE
    c RECORD;
BEGIN
    FOR c IN
        SELECT conname
        FROM   pg_constraint
        WHERE  conrelid = 'bradb_local_circuits'::regclass
        AND    contype  = 'c'
        AND    pg_get_constraintdef(oid) ILIKE '%source_of_id%'
        AND    conname <> 'chk_lc_source_of_id'
    LOOP
        EXECUTE format('ALTER TABLE bradb_local_circuits DROP CONSTRAINT %I', c.conname);
    END LOOP;
END $$;

ALTER TABLE bradb_local_circuits ALTER COLUMN source_of_id DROP NOT NULL;

ALTER TABLE bradb_local_circuits DROP CONSTRAINT IF EXISTS chk_lc_source_of_id;
ALTER TABLE bradb_local_circuits ADD  CONSTRAINT chk_lc_source_of_id
    CHECK (source_of_id IS NULL OR source_of_id IN
           ('makeshift', 'collection', 'reference',
            'dhba', 'mba', 'uberon', 'bna'));

CREATE INDEX IF NOT EXISTS idx_lc_kind     ON bradb_local_circuits(circuit_kind);
CREATE INDEX IF NOT EXISTS idx_lc_region   ON bradb_local_circuits(region);
CREATE INDEX IF NOT EXISTS idx_lc_approval ON bradb_local_circuits(approval_status, approval_source);

COMMENT ON COLUMN bradb_local_circuits.circuit_kind IS
    'local=ローカル定義 / bif=BIFプロジェクト由来';
COMMENT ON COLUMN bradb_local_circuits.region IS
    '所属領野。例: A8m_L。領野Circuit自身では circuit_id と同値';
COMMENT ON COLUMN bradb_local_circuits.layer IS
    '層プレフィックス。例: L3, L5IT。将来の体系変更に備えCHECK制約は設けない';
COMMENT ON COLUMN bradb_local_circuits.approval_source IS
    '認可の根拠となったBIFプロジェクトのID（版数を含む）。差し替え対象の特定に用いる';
COMMENT ON COLUMN bradb_local_circuits.is_uniform IS
    'TRUE=Uniform Circuit（層別・末端、FRGのU.が参照） / FALSE=複合Circuit（領野等、A.が参照）';
COMMENT ON COLUMN bradb_local_circuits.sub_circuit_ids IS
    '下位Circuit IDのJSON配列。複合Circuitのみ。例: ["L1.A8m_L","L2.A8m_L",...]';

-- -----------------------------------------------------------------------------
-- 3. bradb_bra_node_history: node_role の値域修正（不具合）
-- -----------------------------------------------------------------------------
-- BRA駆動開発オントロジー 5.1.1節では U.=Uniform、A.=Assembly。
-- v4.0 の CHECK 制約は ('Requirement','Capability','Action','Unit') であり、
-- A. プレフィックスのノードを含むBRAデータを取り込むと制約違反でROLLBACKする。
-- AGE側はスキーマレスで通るため「グラフには書けたがSQL履歴で落ちる」という
-- 原因の分かりにくい失敗になる。
--
-- 既存データの UPDATE を先に通す必要があるため、旧CHECKを先に落とす。

DO $$
DECLARE
    c RECORD;
BEGIN
    FOR c IN
        SELECT conname
        FROM   pg_constraint
        WHERE  conrelid = 'bradb_bra_node_history'::regclass
        AND    contype  = 'c'
        AND    pg_get_constraintdef(oid) ILIKE '%node_role%'
        AND    conname <> 'chk_bnh_node_role'
    LOOP
        EXECUTE format('ALTER TABLE bradb_bra_node_history DROP CONSTRAINT %I', c.conname);
    END LOOP;
END $$;

ALTER TABLE bradb_bra_node_history DROP CONSTRAINT IF EXISTS chk_bnh_node_role;

UPDATE bradb_bra_node_history SET node_role = 'Uniform'  WHERE node_role = 'Unit';
UPDATE bradb_bra_node_history SET node_role = 'Assembly' WHERE node_role = 'Action';

ALTER TABLE bradb_bra_node_history ADD CONSTRAINT chk_bnh_node_role
    CHECK (node_role IN ('Requirement', 'Capability', 'Uniform', 'Assembly'));

COMMENT ON COLUMN bradb_bra_node_history.node_role IS
    'Node IDプレフィックス由来。R.=Requirement / C.=Capability / U.=Uniform / A.=Assembly';

-- -----------------------------------------------------------------------------
-- 4. 適用後の確認クエリ（手動実行用・コメント）
-- -----------------------------------------------------------------------------
-- 旧値が残っていないこと:
--   SELECT node_role, COUNT(*) FROM bradb_bra_node_history GROUP BY node_role;
--
-- Circuit の種別・認可状況の内訳:
--   SELECT circuit_kind, approval_status, approval_source, COUNT(*)
--   FROM bradb_local_circuits GROUP BY 1,2,3 ORDER BY 1,2,3;
--
-- BIFプロジェクトの一覧:
--   SELECT project_id, roi_circuit_id, contributor
--   FROM bradb_projects WHERE project_kind = 'bif';
--
-- 暫定版の差し替え対象を特定する（版数で一括指定）:
--   SELECT circuit_id FROM bradb_local_circuits
--   WHERE approval_source = 'YT26NeocortexBIF';

-- -----------------------------------------------------------------------------
-- 5. bradb_circuits ビュー（Circuitマスタの参照名）
-- -----------------------------------------------------------------------------
-- 実テーブル名 bradb_local_circuits は互換のため据え置くが、
-- 一般化後の意味を表す名前で参照できるようにする。

CREATE OR REPLACE VIEW bradb_circuits AS
SELECT
    local_circuit_key AS circuit_key,
    circuit_id,
    circuit_kind,
    region,
    layer,
    is_uniform,
    sub_circuit_ids,
    names,
    graph_order,
    source_of_id,
    transmitter,
    modulation_type,
    approval_status,
    approval_source,
    verified_at,
    contributor,
    created_at,
    updated_at
FROM bradb_local_circuits;

COMMENT ON VIEW bradb_circuits IS
    'Circuitマスタ（local / bif 双方）。実体は bradb_local_circuits';

COMMIT;

-- =============================================================================
-- AGEグラフ層の変更（DDLでは表現されないため、仕様として記載）
-- =============================================================================
-- AGE はスキーマレスのため CREATE 文は不要。インポート側の実装で反映する。
--
-- ノード
--   Circuit（LocalCircuit / BIFCircuit を統合する場合の想定プロパティ）
--     circuit_id      : VARCHAR
--     names           : VARCHAR   ← 可視化に必須。v4.0では未投入だった
--     region          : VARCHAR
--     layer           : VARCHAR
--     is_uniform      : BOOLEAN
--     circuit_kind    : VARCHAR   -- local / bif
--     approval_status : VARCHAR
--     approval_source : VARCHAR
--
--   ※ BIFCircuit には v4.0 の定義に label プロパティがあるが、
--      import_bra_project.py v3.0.1 は一度も設定していない。
--      names を投入して可視化から参照できるようにする。
--
-- エッジ
--   PROJECTS        : Circuit → Circuit（BIFの投射）
--     relation        : VARCHAR   -- Feedforward / Feedback
--     approval_status : VARCHAR
--     approval_source : VARCHAR   -- 版数を含む。暫定版の一括差し替えに用いる
--
--   MAPS_TO_LOCAL   : BRANode → LocalCircuit
--     ※ import_bra_project.py v3.0 で追加されたが v4.0 のエッジ定義に未記載
--
-- =============================================================================
-- ロールバック（必要な場合）
-- =============================================================================
-- BEGIN;
-- DROP VIEW IF EXISTS bradb_circuits;
-- ALTER TABLE bradb_bra_node_history DROP CONSTRAINT IF EXISTS chk_bnh_node_role;
-- UPDATE bradb_bra_node_history SET node_role = 'Unit'   WHERE node_role = 'Uniform';
-- UPDATE bradb_bra_node_history SET node_role = 'Action' WHERE node_role = 'Assembly';
-- ALTER TABLE bradb_bra_node_history ADD CONSTRAINT bradb_bra_node_history_node_role_check
--     CHECK (node_role IN ('Requirement','Capability','Action','Unit'));
-- ALTER TABLE bradb_local_circuits
--     DROP COLUMN IF EXISTS circuit_kind,
--     DROP COLUMN IF EXISTS region,
--     DROP COLUMN IF EXISTS layer,
--     DROP COLUMN IF EXISTS approval_status,
--     DROP COLUMN IF EXISTS approval_source,
--     DROP COLUMN IF EXISTS verified_at;
-- ALTER TABLE bradb_projects DROP CONSTRAINT IF EXISTS chk_proj_tlf_required;
-- ALTER TABLE bradb_projects DROP CONSTRAINT IF EXISTS chk_proj_kind;
-- ALTER TABLE bradb_projects DROP COLUMN IF EXISTS project_kind;
-- ALTER TABLE bradb_projects ALTER COLUMN tlf_description SET NOT NULL;
-- COMMIT;

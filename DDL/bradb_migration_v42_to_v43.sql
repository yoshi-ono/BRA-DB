-- =============================================================================
-- BRA-DB マイグレーション  v4.2 → v4.3
-- 対象: bradb_migration_v41_to_v42.sql 適用済みのデータベース
-- 目的: Circuit の定義元プロジェクトを記録し、--replace での入れ替えを可能にする
--
-- 背景（小野寺さん報告・2026-08-15）:
--   --replace 実行時に「既存のcircuit_idが4件ありINSERTをスキップしました」となり、
--   Circuit の定義が更新されなかった。
--
--   原因は削除条件の設計にある。v4.1 では --replace の Circuit 削除条件を
--   approval_source（= BIF正本プロジェクトID）のみとしていた。
--   BIF正本以外の通常BRAプロジェクトが定義する LocalCircuit は
--   approval_source が NULL のため、削除対象から漏れていた。
--   その状態で ON CONFLICT (circuit_id) DO NOTHING の INSERT が走るため、
--   既存行が残ったまま新しい定義が捨てられていた。
--
--   「approval_source が NULL の LocalCircuit は共有マスタとして残す」という
--   v4.1 の想定自体が誤りで、実際には定義元プロジェクトが存在する。
--   定義元を記録する列がなかったことが根本原因である。
--
-- 変更の要点:
--   1. bradb_local_circuits.origin_project_key を追加（定義元プロジェクト）
--   2. import v3.3 が、この列で --replace の削除範囲を決め、
--      自プロジェクト定義のCircuitは ON CONFLICT DO UPDATE で更新する
--
-- 冪等。再実行しても同じ結果になる。
-- =============================================================================

--BEGIN;

-- -----------------------------------------------------------------------------
-- 1. bradb_local_circuits.origin_project_key（定義元プロジェクト）
-- -----------------------------------------------------------------------------
-- 設計意図:
--   circuit_id はDB全体でUNIQUEな共有語彙であり、複数プロジェクトから参照されうる。
--   一方で「どのプロジェクトのCircuitsシートで定義されたか」は一意に定まる。
--   その定義元を記録することで、--replace が自プロジェクト定義のCircuitのみを
--   安全に入れ替えられるようにする。
--
--   ON DELETE SET NULL とするのは、プロジェクト削除時にCircuit自体を巻き添えに
--   しないため。--replace は定義元のCircuitを明示的に先に削除する。
--
--   既存行は NULL のまま（定義元不明）。import v3.3 は定義元不明のCircuitを
--   自プロジェクトのものとして引き取る（ON CONFLICT DO UPDATE の対象に含める）ため、
--   次回の取り込みで自然に解消する。バックフィルは不要。

ALTER TABLE bradb_local_circuits
    ADD COLUMN IF NOT EXISTS origin_project_key INTEGER;

ALTER TABLE bradb_local_circuits DROP CONSTRAINT IF EXISTS fk_lc_origin_project;
ALTER TABLE bradb_local_circuits ADD  CONSTRAINT fk_lc_origin_project
    FOREIGN KEY (origin_project_key) REFERENCES bradb_projects(project_key)
    ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS idx_lc_origin ON bradb_local_circuits(origin_project_key);

COMMENT ON COLUMN bradb_local_circuits.origin_project_key IS
    'このCircuitを定義したプロジェクト。--replace の削除範囲と更新可否の判定に用いる。NULLは定義元不明（v4.3以前の取り込み）';

-- -----------------------------------------------------------------------------
-- 2. bradb_circuits ビューの更新
-- -----------------------------------------------------------------------------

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
    updated_at,
    origin_project_key
FROM bradb_local_circuits;

COMMENT ON VIEW bradb_circuits IS
    'Circuitマスタ（local / bif 双方）。実体は bradb_local_circuits';

-- -----------------------------------------------------------------------------
-- 3. 適用後の確認クエリ（手動実行用・コメント）
-- -----------------------------------------------------------------------------
-- 定義元が未設定のCircuit（次回取り込みで解消される）:
--   SELECT COUNT(*) FROM bradb_local_circuits WHERE origin_project_key IS NULL;
--
-- プロジェクト別のCircuit定義数:
--   SELECT p.project_id, c.circuit_kind, COUNT(*)
--   FROM bradb_local_circuits c
--   LEFT JOIN bradb_projects p ON p.project_key = c.origin_project_key
--   GROUP BY 1, 2 ORDER BY 1, 2;

--COMMIT;

-- =============================================================================
-- AGEグラフ層の変更（DDLでは表現されないため、仕様として記載）
-- =============================================================================
-- Circuit ノード（BIFCircuit / LocalCircuit）に origin_project_id を追加する。
-- SQL層の origin_project_key に対応する論理キーで、--replace の削除範囲決定に用いる。
-- import v3.3 が投入する。
-- =============================================================================

-- =============================================================================
-- ロールバック（必要な場合）
-- =============================================================================
-- BEGIN;
-- ALTER TABLE bradb_local_circuits DROP CONSTRAINT IF EXISTS fk_lc_origin_project;
-- ALTER TABLE bradb_local_circuits DROP COLUMN IF EXISTS origin_project_key;
-- COMMIT;

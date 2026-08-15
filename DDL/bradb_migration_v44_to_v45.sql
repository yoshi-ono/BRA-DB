-- =============================================================================
-- BRA-DB マイグレーション  v4.4 → v4.5
-- 対象: bradb_migration_v43_to_v44.sql 適用済みのデータベース
-- 目的: Projectシート第1表の項目（Public Comment 等）を保持する
--
-- 背景:
--   BRAデータテンプレートのProjectシートに "Public Comment" 列が追加される。
--
--   これを機に確認したところ、Projectシート第1表
--     Contributor / Project ID / List of contributors / Description / BRA version
--   は取り込みで一度も解析されていなかった。
--   bradb_projects.contributors と description は列が存在するにもかかわらず
--   常に NULL で、contributor はCLI引数（--contributor）から取っていた。
--   つまり Public Comment 列を足しても、同じように捨てられる状態だった。
--
--   import v3.5 で第1表を解析し、これらを揃って保持する。
--
-- 変更の要点:
--   1. public_comment を追加（今回の新設列）
--   2. bra_version を追加（第1表にありながら格納先が無かった）
--
-- 冪等。再実行しても同じ結果になる。
-- =============================================================================

--BEGIN;

ALTER TABLE bradb_projects
    ADD COLUMN IF NOT EXISTS public_comment TEXT,
    ADD COLUMN IF NOT EXISTS bra_version    VARCHAR(50);

COMMENT ON COLUMN bradb_projects.public_comment IS
    'Projectシート第1表の Public Comment。公開時に提示するコメント';
COMMENT ON COLUMN bradb_projects.bra_version IS
    'Projectシート第1表の BRA version。作成時のテンプレート版';
COMMENT ON COLUMN bradb_projects.contributors IS
    'Projectシート第1表の List of contributors。v4.5 より前は常にNULLだった';
COMMENT ON COLUMN bradb_projects.description IS
    'Projectシート第1表の Description。v4.5 より前は常にNULLだった';

-- -----------------------------------------------------------------------------
-- 適用後の確認クエリ（手動実行用・コメント）
-- -----------------------------------------------------------------------------
-- 第1表の取り込み状況:
--   SELECT project_id, contributor, contributors, bra_version,
--          left(description, 40)    AS description,
--          left(public_comment, 40) AS public_comment
--   FROM bradb_projects ORDER BY project_id;
--
-- 未取り込み（v4.5 より前に取り込まれた）プロジェクトの検出:
--   SELECT project_id FROM bradb_projects
--   WHERE contributors IS NULL AND description IS NULL;
--   → --replace での再取り込みで解消する。

--COMMIT;

-- =============================================================================
-- ロールバック（必要な場合）
-- =============================================================================
-- BEGIN;
-- ALTER TABLE bradb_projects
--     DROP COLUMN IF EXISTS public_comment,
--     DROP COLUMN IF EXISTS bra_version;
-- COMMIT;

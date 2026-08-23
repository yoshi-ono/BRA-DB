-- =============================================================================
-- BRA-DB マイグレーション  v4.5 → v4.6
-- 対象: bradb_migration_v44_to_v45.sql 適用済みのデータベース
-- 目的: テンプレート実物との照合で判明した2件を是正する
--
-- 背景（2026-08-19 の一次資料照合）:
--   BRAデータテンプレート実物（Template-v2-3.bra）と Error Code List（マスター）を
--   取得し、実装・DDL・オントロジーの三者を照合した。その結果、
--   Region Category の値域と、Capability&Mechanism の意味づけに誤りが見つかった。
--
-- 変更の要点:
--   1. region_category の CHECK 制約を、テンプレート AdminOnly の値に合わせる
--   2. bradb_bra_nodes に mechanism 列を追加（implementation との分離）
--
-- 冪等。再実行しても同じ結果になる。
-- =============================================================================

--BEGIN;

-- -----------------------------------------------------------------------------
-- 1. region_category の値域是正
-- -----------------------------------------------------------------------------
-- DDL v4.0 は ('inROI','outROI','input','output','input/output') としていたが、
-- テンプレートの AdminOnly シートに定義されている値は
--   ROI / inROI / Input / Output / Input/Output
-- である。'outROI' はテンプレートに存在せず、'ROI' が DDL に存在しない。
-- 大文字小文字も異なる。
--
-- Error Code List も 'ROI' を正としている:
--   431:Process 「Region Category」カラムが「ROI」「inROI」の個所であるが、
--               Processが記述されていない。
--   439:Output semantics 「Region Category」カラムが「ROI」「inROI」「Input」
--               「Input/Output」の個所であるが、Output Semanticsが記述されていない。
--
-- import v3.9 で FRGシートの Region Category 列（index 49）を読み込むようにしたため、
-- この是正をしないと CHECK 制約違反で取り込みが失敗する。
--
-- 互換のため、旧DDLの小文字表記も引き続き許容する。

-- 既存データの表記ゆれを吸収する（'outROI' はテンプレートに対応値がないため保持）
UPDATE bradb_bra_nodes SET region_category = 'inROI'
    WHERE region_category = 'inroi';
UPDATE bradb_bra_nodes SET region_category = 'Input'
    WHERE region_category = 'input';
UPDATE bradb_bra_nodes SET region_category = 'Output'
    WHERE region_category = 'output';
UPDATE bradb_bra_nodes SET region_category = 'Input/Output'
    WHERE region_category = 'input/output';

ALTER TABLE bradb_bra_nodes DROP CONSTRAINT IF EXISTS chk_bn_region_category;
ALTER TABLE bradb_bra_nodes ADD  CONSTRAINT chk_bn_region_category
    CHECK (region_category IS NULL OR region_category IN
           ('ROI', 'inROI', 'Input', 'Output', 'Input/Output',
            'outROI'));   -- outROI は旧DDL由来。テンプレートには存在しない

COMMENT ON COLUMN bradb_bra_nodes.region_category IS
    'テンプレート AdminOnly の値域: ROI / inROI / Input / Output / Input/Output';

-- 履歴テーブル側も同様に是正する
DO $$
DECLARE
    c RECORD;
BEGIN
    FOR c IN
        SELECT conname
        FROM   pg_constraint
        WHERE  conrelid = 'bradb_bra_node_history'::regclass
        AND    contype  = 'c'
        AND    pg_get_constraintdef(oid) ILIKE '%region_category%'
        AND    conname <> 'chk_bnh_region_category'
    LOOP
        EXECUTE format('ALTER TABLE bradb_bra_node_history DROP CONSTRAINT %I', c.conname);
    END LOOP;
END $$;

ALTER TABLE bradb_bra_node_history DROP CONSTRAINT IF EXISTS chk_bnh_region_category;
ALTER TABLE bradb_bra_node_history ADD  CONSTRAINT chk_bnh_region_category
    CHECK (region_category IS NULL OR region_category IN
           ('ROI', 'inROI', 'Input', 'Output', 'Input/Output', 'outROI'));

-- -----------------------------------------------------------------------------
-- 2. mechanism 列の追加（implementation との分離）
-- -----------------------------------------------------------------------------
-- 従来、Capability&Mechanism 列を区切りで分割し、後半を implementation として
-- 保存していた。しかしテンプレートには Implementation の実列（index 51）が別途あり、
-- 分割後半は Mechanism である。
--
-- BRA Data Review Manual 表8 が両者を明確に区別している:
--   「Capability realization by Implementation | Mechanism | Capability |
--     Implementation | ImplementationによってCapabilityを実現することを説明する」
--
-- import v3.9 で implementation を実列から読むようにしたため、
-- 分割後半（Mechanism）の格納先が必要になった。

ALTER TABLE bradb_bra_nodes
    ADD COLUMN IF NOT EXISTS mechanism TEXT;

ALTER TABLE bradb_bra_node_history
    ADD COLUMN IF NOT EXISTS mechanism TEXT;

COMMENT ON COLUMN bradb_bra_nodes.mechanism IS
    'Capability&Mechanism 列の後半（能力を実現する機構）。Implementation とは別概念';
COMMENT ON COLUMN bradb_bra_nodes.implementation IS
    'FRGシート Implementation 列（index 51）。ノード内で行われる計算処理';

-- -----------------------------------------------------------------------------
-- 3. 適用後の確認クエリ（手動実行用・コメント）
-- -----------------------------------------------------------------------------
-- Region Category の分布:
--   SELECT region_category, COUNT(*) FROM bradb_bra_nodes
--   GROUP BY 1 ORDER BY 1;
--
-- Mechanism と Implementation が別々に入っているか:
--   SELECT node_id,
--          left(capability, 30)     AS capability,
--          left(mechanism, 30)      AS mechanism,
--          left(implementation, 30) AS implementation
--   FROM bradb_bra_nodes WHERE mechanism IS NOT NULL LIMIT 10;

--COMMIT;

-- =============================================================================
-- ロールバック（必要な場合）
-- =============================================================================
-- BEGIN;
-- ALTER TABLE bradb_bra_node_history DROP COLUMN IF EXISTS mechanism;
-- ALTER TABLE bradb_bra_nodes        DROP COLUMN IF EXISTS mechanism;
-- ALTER TABLE bradb_bra_nodes DROP CONSTRAINT IF EXISTS chk_bn_region_category;
-- ALTER TABLE bradb_bra_nodes ADD  CONSTRAINT chk_bn_region_category
--     CHECK (region_category IS NULL OR region_category IN
--            ('inROI','outROI','input','output','input/output'));
-- COMMIT;

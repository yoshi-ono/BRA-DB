-- BRA-DB v4.7 → v4.8: Source of ID に HOMBA と文献引用を許可し、オントロジー識別子を大文字に統一する。
--BEGIN;

-- 初期DDLから構築したDBとダンプから復元したDBでは配置スキーマが異なる。
SET LOCAL search_path = ag_catalog, public;

-- 参照用ビューを廃止する。外部の依存オブジェクトは連鎖削除しない。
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

--COMMIT;

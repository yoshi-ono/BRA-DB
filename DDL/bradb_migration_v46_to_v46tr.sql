-- =============================================================================
-- BRA-DB migration v4.6 -> v4.6tr
-- Record OLD BRANode rows on UPDATE and DELETE.
-- An existing changed_columns column and its data from an earlier draft are retained.
-- =============================================================================

ALTER TABLE public.bradb_bra_node_history
    ADD COLUMN IF NOT EXISTS node_snapshot JSONB;

ALTER TABLE public.bradb_bra_node_history
    DROP CONSTRAINT IF EXISTS bradb_bra_node_history_project_key_fkey;

ALTER TABLE public.bradb_bra_node_history
    DROP CONSTRAINT IF EXISTS bradb_bra_node_history_change_type_check;
ALTER TABLE public.bradb_bra_node_history
    ADD CONSTRAINT bradb_bra_node_history_change_type_check
    CHECK (change_type IN ('create', 'update', 'ai_revision', 'merge', 'import', 'delete'));

COMMENT ON COLUMN public.bradb_bra_node_history.node_snapshot IS
    'UPDATE/DELETE時点のbradb_bra_nodes全列スナップショット。既存履歴ではNULL';
COMMENT ON COLUMN public.bradb_bra_node_history.change_note IS
    '変更メモ。UPDATEでは変更列名を changed_columns: の後にJSON配列で追記。current_versionとupdated_atは除外し、変更なしは[]。DELETEでは追記しない';

CREATE OR REPLACE FUNCTION public.bradb_bra_nodes_bump_version()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.current_version := OLD.current_version + 1;
    NEW.updated_at := now();
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION public.bradb_bra_nodes_write_history()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    v_changed_by varchar(200);
    v_change_type varchar(20);
    v_change_note text;
    v_changed_columns text[];
BEGIN
    v_changed_by := COALESCE(
        NULLIF(current_setting('bradb.changed_by', true), ''),
        session_user
    );
    IF TG_OP = 'DELETE' THEN
        v_change_type := 'delete';
    ELSE
        v_change_type := COALESCE(
            NULLIF(current_setting('bradb.change_type', true), ''),
            'update'
        );
    END IF;
    v_change_note := NULLIF(current_setting('bradb.change_note', true), '');
    IF TG_OP = 'UPDATE' THEN
        SELECT COALESCE(array_agg(old_column.key ORDER BY old_column.key), ARRAY[]::text[])
        INTO v_changed_columns
        FROM jsonb_each(to_jsonb(OLD) - ARRAY['current_version', 'updated_at']) AS old_column(key, value)
        JOIN jsonb_each(to_jsonb(NEW) - ARRAY['current_version', 'updated_at']) AS new_column USING (key)
        WHERE old_column.value IS DISTINCT FROM new_column.value;
        v_change_note := concat_ws(
            E'\n', v_change_note, 'changed_columns: ' || to_jsonb(v_changed_columns)::text
        );
    END IF;

    INSERT INTO public.bradb_bra_node_history (
        node_id, project_key, version,
        node_role, capability, requirements, output_semantics, interface,
        implementation, region_category, change_type, changed_by, change_note,
        mechanism, node_snapshot
    ) VALUES (
        OLD.node_id, OLD.project_key, OLD.current_version,
        OLD.node_role, OLD.capability, OLD.requirements, OLD.output_semantics,
        OLD.interface, OLD.implementation, OLD.region_category,
        v_change_type, v_changed_by, v_change_note,
        OLD.mechanism, to_jsonb(OLD)
    );

    RETURN OLD;
END;
$$;

DROP TRIGGER IF EXISTS bradb_bra_nodes_bump_version ON public.bradb_bra_nodes;
CREATE TRIGGER bradb_bra_nodes_bump_version
BEFORE UPDATE ON public.bradb_bra_nodes
FOR EACH ROW
EXECUTE FUNCTION public.bradb_bra_nodes_bump_version();

DROP TRIGGER IF EXISTS bradb_bra_nodes_write_history ON public.bradb_bra_nodes;
CREATE TRIGGER bradb_bra_nodes_write_history
AFTER UPDATE OR DELETE ON public.bradb_bra_nodes
FOR EACH ROW
EXECUTE FUNCTION public.bradb_bra_nodes_write_history();

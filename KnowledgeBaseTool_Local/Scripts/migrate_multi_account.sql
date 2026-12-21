BEGIN;
CREATE TABLE IF NOT EXISTS public.kb_operation_receipt (
    operation_id text PRIMARY KEY,
    actor text NOT NULL,
    request_digest text NOT NULL,
    result jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
COMMIT;

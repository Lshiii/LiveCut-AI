ALTER TABLE job_stage DROP CHECK ck_stage_worker_protocol,
    ADD CONSTRAINT ck_stage_worker_protocol CHECK (required_worker_protocol BETWEEN 1 AND 13
        AND (required_worker_protocol <> 12 OR (stage_type = 'ASR' AND owner_type = 'ANALYSIS'))
        AND (required_worker_protocol <> 13 OR (stage_type IN ('MEDIA', 'ASR') AND owner_type = 'ANALYSIS')));

ALTER TABLE job_stage DROP CHECK ck_stage_worker_protocol,
    ADD COLUMN asr_replacement_authorized_attempt INT UNSIGNED NULL,
    ADD CONSTRAINT ck_stage_worker_protocol CHECK (required_worker_protocol BETWEEN 1 AND 31
        AND (required_worker_protocol NOT IN (12,31) OR (stage_type = 'ASR' AND owner_type = 'ANALYSIS'))
        AND (required_worker_protocol <> 13 OR (stage_type IN ('MEDIA', 'ASR') AND owner_type = 'ANALYSIS'))
        AND (required_worker_protocol NOT IN (14,15,16,17,18,19) OR (stage_type = 'VISUAL_ROUGH_CUT' AND owner_type = 'CLIP_REQUEST'))
        AND (required_worker_protocol NOT BETWEEN 20 AND 30 OR (stage_type = 'SEGMENT' AND owner_type = 'CLIP_REQUEST')));

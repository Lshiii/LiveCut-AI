ALTER TABLE job_stage DROP CHECK ck_stage_worker_protocol,
    ADD CONSTRAINT ck_stage_worker_protocol CHECK (required_worker_protocol BETWEEN 1 AND 28
        AND (required_worker_protocol <> 12 OR (stage_type = 'ASR' AND owner_type = 'ANALYSIS'))
        AND (required_worker_protocol <> 13 OR (stage_type IN ('MEDIA', 'ASR') AND owner_type = 'ANALYSIS'))
        AND (required_worker_protocol NOT IN (14,15,16,17,18,19) OR (stage_type = 'VISUAL_ROUGH_CUT' AND owner_type = 'CLIP_REQUEST'))
        AND (required_worker_protocol NOT IN (20,21,22,23,24,25,26,27,28) OR (stage_type = 'SEGMENT' AND owner_type = 'CLIP_REQUEST')));

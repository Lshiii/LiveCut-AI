ALTER TABLE job_stage DROP CHECK ck_stage_worker_protocol,
    ADD CONSTRAINT ck_stage_worker_protocol CHECK (required_worker_protocol BETWEEN 1 AND 40
        AND (required_worker_protocol NOT IN (12,31,32,33) OR (stage_type = 'ASR' AND owner_type = 'ANALYSIS'))
        AND (required_worker_protocol <> 13 OR (stage_type IN ('MEDIA', 'ASR') AND owner_type = 'ANALYSIS'))
        AND (required_worker_protocol NOT IN (14,15,16,17,18,19,35,36) OR (stage_type = 'VISUAL_ROUGH_CUT' AND owner_type = 'CLIP_REQUEST'))
        AND (required_worker_protocol <> 38 OR (stage_type IN ('SEGMENT','TIMELINE') AND owner_type = 'ANALYSIS'))
        AND ((required_worker_protocol NOT BETWEEN 20 AND 30 AND required_worker_protocol NOT IN (34,37,39,40))
            OR (stage_type = 'SEGMENT' AND owner_type = 'CLIP_REQUEST')));

ALTER TABLE job_stage DROP CHECK ck_stage_worker_protocol, DROP CHECK ck_asr_chunk_progress,
    ADD CONSTRAINT ck_stage_worker_protocol CHECK (required_worker_protocol BETWEEN 1 AND 33
        AND (required_worker_protocol NOT IN (12,31,32,33) OR (stage_type = 'ASR' AND owner_type = 'ANALYSIS'))
        AND (required_worker_protocol <> 13 OR (stage_type IN ('MEDIA', 'ASR') AND owner_type = 'ANALYSIS'))
        AND (required_worker_protocol NOT IN (14,15,16,17,18,19) OR (stage_type = 'VISUAL_ROUGH_CUT' AND owner_type = 'CLIP_REQUEST'))
        AND (required_worker_protocol NOT BETWEEN 20 AND 30 OR (stage_type = 'SEGMENT' AND owner_type = 'CLIP_REQUEST'))),
    ADD CONSTRAINT ck_asr_chunk_progress CHECK (
        (asr_completed_chunks IS NULL AND asr_total_chunks IS NULL)
        OR (asr_completed_chunks IS NOT NULL AND asr_total_chunks IS NOT NULL
            AND required_worker_protocol IN (31,33) AND stage_type = 'ASR' AND owner_type = 'ANALYSIS'
            AND asr_completed_chunks BETWEEN 1 AND asr_total_chunks AND asr_total_chunks <= 10));

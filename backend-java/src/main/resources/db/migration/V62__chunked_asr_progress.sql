ALTER TABLE job_stage
    ADD COLUMN asr_completed_chunks TINYINT UNSIGNED NULL,
    ADD COLUMN asr_total_chunks TINYINT UNSIGNED NULL,
    ADD CONSTRAINT ck_asr_chunk_progress CHECK (
        (asr_completed_chunks IS NULL AND asr_total_chunks IS NULL)
        OR (asr_completed_chunks IS NOT NULL AND asr_total_chunks IS NOT NULL
            AND required_worker_protocol = 31 AND stage_type = 'ASR' AND owner_type = 'ANALYSIS'
            AND asr_completed_chunks BETWEEN 1 AND asr_total_chunks AND asr_total_chunks <= 10));

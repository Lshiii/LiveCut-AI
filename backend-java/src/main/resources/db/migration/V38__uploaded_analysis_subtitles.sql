CREATE TABLE analysis_subtitle_input (
    job_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    source_hash CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    subtitle_sha256 CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    cues_json JSON NOT NULL,
    PRIMARY KEY (job_id),
    CONSTRAINT fk_subtitle_input_job FOREIGN KEY (job_id) REFERENCES analysis_job(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

ALTER TABLE job_stage DROP CHECK ck_stage_worker_protocol,
    ADD CONSTRAINT ck_stage_worker_protocol CHECK (required_worker_protocol BETWEEN 1 AND 12
        AND (required_worker_protocol <> 12 OR (stage_type = 'ASR' AND owner_type = 'ANALYSIS')));

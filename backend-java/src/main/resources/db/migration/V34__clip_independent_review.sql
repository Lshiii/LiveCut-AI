ALTER TABLE clip_request ADD COLUMN review_model_id VARCHAR(128) NULL;
ALTER TABLE job_stage DROP CHECK ck_stage_worker_protocol,
    ADD CONSTRAINT ck_stage_worker_protocol CHECK (required_worker_protocol BETWEEN 1 AND 9);

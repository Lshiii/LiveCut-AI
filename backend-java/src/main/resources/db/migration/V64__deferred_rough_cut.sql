CREATE TABLE deferred_rough_cut (
    reservation_order BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    job_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    idempotency_key CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    clip_idempotency_key CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    video_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    video_sha256 CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    generation INT NOT NULL,
    instruction TEXT NOT NULL,
    max_text_calls INT NOT NULL,
    status VARCHAR(16) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    clip_request_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NULL,
    error_code VARCHAR(80) CHARACTER SET ascii COLLATE ascii_bin NULL,
    dispatch_failures TINYINT UNSIGNED NOT NULL DEFAULT 0,
    next_check_at DATETIME(6) NULL,
    active_job_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin
        GENERATED ALWAYS AS (CASE WHEN status IN ('WAITING','SUBMITTED') THEN job_id END) VIRTUAL,
    PRIMARY KEY (reservation_order),
    UNIQUE KEY uk_deferred_cut_id (id),
    UNIQUE KEY uk_deferred_cut_receipt (idempotency_key),
    UNIQUE KEY uk_deferred_cut_active_job (active_job_id),
    KEY idx_deferred_cut_job_history (job_id, reservation_order),
    KEY idx_deferred_cut_dispatch (status, next_check_at, reservation_order),
    CONSTRAINT fk_deferred_cut_job FOREIGN KEY (job_id) REFERENCES analysis_job(id) ON DELETE CASCADE,
    CONSTRAINT ck_deferred_cut_input CHECK (generation > 0 AND max_text_calls BETWEEN 2 AND 24),
    CONSTRAINT ck_deferred_cut_state CHECK (
        (status IN ('WAITING','CANCELLED') AND clip_request_id IS NULL AND error_code IS NULL)
        OR (status = 'SUBMITTED' AND clip_request_id IS NOT NULL AND error_code IS NULL)
        OR (status = 'FAILED' AND clip_request_id IS NULL AND error_code IS NOT NULL)
    )
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

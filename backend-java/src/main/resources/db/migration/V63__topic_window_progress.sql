ALTER TABLE job_stage
    ADD COLUMN topic_completed_windows TINYINT UNSIGNED NULL,
    ADD COLUMN topic_total_windows TINYINT UNSIGNED NULL,
    ADD CONSTRAINT ck_topic_window_progress CHECK (
        (topic_completed_windows IS NULL AND topic_total_windows IS NULL)
        OR (topic_completed_windows IS NOT NULL AND topic_total_windows IS NOT NULL
            AND stage_type = 'SEGMENT' AND owner_type = 'ANALYSIS'
            AND topic_total_windows BETWEEN 1 AND 40
            AND topic_completed_windows <= topic_total_windows));

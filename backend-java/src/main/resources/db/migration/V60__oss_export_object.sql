ALTER TABLE job_stage
    ADD COLUMN oss_prepared_manifest_hash CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL,
    ADD COLUMN oss_prepared_clip_hash CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL,
    ADD COLUMN oss_prepared_clip_bytes BIGINT NULL,
    ADD CONSTRAINT ck_oss_export_preparation CHECK (
        (oss_prepared_manifest_hash IS NULL AND oss_prepared_clip_hash IS NULL AND oss_prepared_clip_bytes IS NULL)
        OR (oss_prepared_manifest_hash IS NOT NULL AND oss_prepared_clip_hash IS NOT NULL AND oss_prepared_clip_bytes IS NOT NULL
            AND oss_prepared_clip_bytes > 0)
    );
ALTER TABLE export_clip
    ADD COLUMN oss_object_key VARCHAR(120) CHARACTER SET ascii COLLATE ascii_bin NULL;

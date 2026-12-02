ALTER TABLE upload_session DROP CHECK ck_upload_size,
    ADD CONSTRAINT ck_upload_size CHECK (size_bytes > 0 AND size_bytes <= 8589934592);

ALTER TABLE video_asset DROP CHECK ck_video_size,
    ADD CONSTRAINT ck_video_size CHECK (size_bytes > 0 AND size_bytes <= 8589934592);

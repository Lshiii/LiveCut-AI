ALTER TABLE source_import ADD COLUMN result_subtitle_descriptor_hash CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL;

CREATE TABLE source_import_subtitle (
    import_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,
    video_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    video_sha256 CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    format VARCHAR(3) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    language VARCHAR(35) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    sha256 CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    size_bytes INT NOT NULL,
    subtitle_bytes MEDIUMBLOB NOT NULL,
    UNIQUE KEY uk_source_import_subtitle_video (video_id),
    CONSTRAINT fk_source_import_subtitle_import FOREIGN KEY (import_id) REFERENCES source_import(id) ON DELETE CASCADE,
    CONSTRAINT ck_source_import_subtitle_format CHECK (format IN ('srt','vtt')),
    CONSTRAINT ck_source_import_subtitle_size CHECK (size_bytes BETWEEN 1 AND 1048576 AND size_bytes = OCTET_LENGTH(subtitle_bytes))
) ENGINE=InnoDB;

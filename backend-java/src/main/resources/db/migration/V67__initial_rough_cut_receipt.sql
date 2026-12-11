-- The exact startup reservation remains identifiable after cancellation or a later reservation.
ALTER TABLE analysis_job
    ADD COLUMN initial_rough_cut_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NULL;

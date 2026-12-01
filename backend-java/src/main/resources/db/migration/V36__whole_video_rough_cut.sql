ALTER TABLE clip_request DROP CHECK ck_clip_output_policy,
    ADD CONSTRAINT ck_clip_output_policy CHECK (
        output_policy IS NULL OR (
            output_policy IN ('single_montage_v1', 'whole_video_rough_cut_v1')
            AND source_answer_hash IS NULL AND source_answer_json IS NULL
            AND (output_policy <> 'whole_video_rough_cut_v1' OR review_model_id IS NULL)
        )
    );

ALTER TABLE job_stage DROP CHECK ck_stage_worker_protocol,
    ADD CONSTRAINT ck_stage_worker_protocol CHECK (required_worker_protocol BETWEEN 1 AND 10);

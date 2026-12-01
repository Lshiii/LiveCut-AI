-- Optional local configuration observation, immutable for an acknowledged worker session.
-- Existing workers remain unknown; this metadata never grants execution permission.
ALTER TABLE worker_instance ADD COLUMN analysis_readiness JSON NULL;

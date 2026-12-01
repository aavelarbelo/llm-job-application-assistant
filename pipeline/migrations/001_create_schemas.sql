-- 001: one schema per layer.
--   raw  : data exactly as received (alert emails, job pages, LLM responses). Never updated.
--   core : cleaned, deduplicated entities the pipeline works on (jobs, evaluations).
--   ops  : pipeline metadata (runs, counters, applied migrations).
CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS core;
CREATE SCHEMA IF NOT EXISTS ops;

-- Runs once, on the first start of an empty "db" volume.
-- Extensions the app needs (SPEC §6): pgvector for embeddings, btree_gist for the
-- booking exclusion constraint (BR-12).
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS btree_gist;

-- Separate databases for Langfuse so it never share tables with the app.
CREATE DATABASE langfuse;

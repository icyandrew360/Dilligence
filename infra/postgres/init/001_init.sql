-- Initial PostgreSQL extensions and schemas for Dilligence
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Logical schemas for platform modules
CREATE SCHEMA IF NOT EXISTS reference;
CREATE SCHEMA IF NOT EXISTS research;

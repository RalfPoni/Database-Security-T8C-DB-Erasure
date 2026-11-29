-- Streaming replication: role and slot used by pg-replica (lab-only password)
CREATE ROLE replicator WITH REPLICATION LOGIN PASSWORD 'lab-only-replication';
SELECT pg_create_physical_replication_slot('replica_slot');

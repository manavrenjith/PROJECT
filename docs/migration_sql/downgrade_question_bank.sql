INFO  [alembic.runtime.migration] Context impl PostgresqlImpl.
INFO  [alembic.runtime.migration] Generating static SQL
INFO  [alembic.runtime.migration] Will assume transactional DDL.
BEGIN;

INFO  [alembic.runtime.migration] Running downgrade f5b7d1e4c605 -> e4f6c0d3a504, create_question_bank_items_table
-- Running downgrade f5b7d1e4c605 -> e4f6c0d3a504

DROP INDEX ix_answer_events_bank_item_id;

ALTER TABLE answer_events DROP CONSTRAINT fk_answer_events_bank_item_id;

ALTER TABLE answer_events DROP COLUMN bank_item_id;

DROP INDEX ix_question_bank_items_subject_concept;

DROP INDEX ix_question_bank_items_subject_status_held;

DROP INDEX ix_question_bank_items_pyq_item_id;

DROP INDEX ix_question_bank_items_concept_id;

DROP INDEX ix_question_bank_items_subject_id;

DROP TABLE question_bank_items;

UPDATE alembic_version SET version_num='e4f6c0d3a504' WHERE alembic_version.version_num = 'f5b7d1e4c605';

COMMIT;


INFO  [alembic.runtime.migration] Context impl PostgresqlImpl.
INFO  [alembic.runtime.migration] Generating static SQL
INFO  [alembic.runtime.migration] Will assume transactional DDL.
BEGIN;

INFO  [alembic.runtime.migration] Running upgrade e4f6c0d3a504 -> f5b7d1e4c605, create_question_bank_items_table
-- Running upgrade e4f6c0d3a504 -> f5b7d1e4c605

CREATE TABLE question_bank_items (
    id UUID NOT NULL, 
    subject_id UUID NOT NULL, 
    concept_id UUID, 
    module VARCHAR(100), 
    source VARCHAR(20) NOT NULL, 
    pyq_item_id UUID, 
    question_type VARCHAR(20) NOT NULL, 
    stem TEXT NOT NULL, 
    options JSON, 
    correct_answer TEXT, 
    key_points JSON, 
    marks NUMERIC(6, 2), 
    citation JSON, 
    content_hash VARCHAR(64) NOT NULL, 
    status VARCHAR(20) DEFAULT 'DRAFT' NOT NULL, 
    reviewed_by VARCHAR(128), 
    reviewed_at TIMESTAMP WITH TIME ZONE, 
    held_out BOOLEAN DEFAULT false NOT NULL, 
    frozen_at TIMESTAMP WITH TIME ZONE, 
    created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    PRIMARY KEY (id), 
    CONSTRAINT ck_question_bank_items_source CHECK (source IN ('PYQ', 'LLM_DRAFT', 'MANUAL')), 
    CONSTRAINT ck_question_bank_items_type CHECK (question_type IN ('MCQ', 'SHORT', 'LONG')), 
    CONSTRAINT ck_question_bank_items_status CHECK (status IN ('DRAFT', 'REVIEWED', 'RETIRED')), 
    CONSTRAINT ck_question_bank_items_stem_nonempty CHECK (length(trim(stem)) > 0), 
    CONSTRAINT ck_question_bank_items_marks_positive CHECK (marks IS NULL OR marks > 0), 
    CONSTRAINT ck_question_bank_items_mcq_requires_options_answer CHECK (question_type != 'MCQ' OR (options IS NOT NULL AND correct_answer IS NOT NULL AND length(trim(correct_answer)) > 0)), 
    CONSTRAINT ck_question_bank_items_held_out_requires_frozen_at CHECK (NOT held_out OR frozen_at IS NOT NULL), 
    FOREIGN KEY(concept_id) REFERENCES concepts (id) ON DELETE SET NULL, 
    FOREIGN KEY(pyq_item_id) REFERENCES pyq_items (id) ON DELETE SET NULL, 
    FOREIGN KEY(subject_id) REFERENCES subjects (id) ON DELETE CASCADE, 
    CONSTRAINT uq_question_bank_items_subject_hash UNIQUE (subject_id, content_hash)
);

CREATE INDEX ix_question_bank_items_subject_id ON question_bank_items (subject_id);

CREATE INDEX ix_question_bank_items_concept_id ON question_bank_items (concept_id);

CREATE INDEX ix_question_bank_items_pyq_item_id ON question_bank_items (pyq_item_id);

CREATE INDEX ix_question_bank_items_subject_status_held ON question_bank_items (subject_id, status, held_out);

CREATE INDEX ix_question_bank_items_subject_concept ON question_bank_items (subject_id, concept_id);

ALTER TABLE answer_events ADD COLUMN bank_item_id UUID;

ALTER TABLE answer_events ADD CONSTRAINT fk_answer_events_bank_item_id FOREIGN KEY(bank_item_id) REFERENCES question_bank_items (id) ON DELETE SET NULL;

CREATE INDEX ix_answer_events_bank_item_id ON answer_events (bank_item_id);

UPDATE alembic_version SET version_num='f5b7d1e4c605' WHERE alembic_version.version_num = 'e4f6c0d3a504';

COMMIT;


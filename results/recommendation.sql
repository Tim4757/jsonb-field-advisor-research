-- Demonstration migration, exported only.
CREATE TABLE research.advised_documents (
  id bigint PRIMARY KEY,
  payload jsonb NOT NULL,
  p_citations numeric GENERATED ALWAYS AS (CASE WHEN jsonb_typeof(payload #> '{cited_by_count}') = 'number' THEN (payload #>> '{cited_by_count}')::numeric ELSE NULL END) STORED,
  p_year numeric GENERATED ALWAYS AS (CASE WHEN jsonb_typeof(payload #> '{publication_year}') = 'number' THEN (payload #>> '{publication_year}')::numeric ELSE NULL END) STORED,
  p_field text GENERATED ALWAYS AS (CASE WHEN jsonb_typeof(payload #> '{primary_topic,field,display_name}') = 'string' THEN (payload #>> '{primary_topic,field,display_name}')::text ELSE NULL END) STORED
);
INSERT INTO research.advised_documents (id,payload) SELECT id,payload FROM research.documents;

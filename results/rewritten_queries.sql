-- year_eq
SELECT count(*) FROM research.advised_documents WHERE p_year = 2022;

-- lang_eq
SELECT count(*) FROM research.advised_documents WHERE CASE WHEN jsonb_typeof(payload #> '{language}') = 'string' THEN CAST(payload #>> '{language}' AS text) ELSE NULL END = 'es';

-- type_eq
SELECT count(*) FROM research.advised_documents WHERE CASE WHEN jsonb_typeof(payload #> '{type}') = 'string' THEN CAST(payload #>> '{type}' AS text) ELSE NULL END = 'article';

-- status_eq
SELECT count(*) FROM research.advised_documents WHERE CASE WHEN jsonb_typeof(payload #> '{open_access,oa_status}') = 'string' THEN CAST(payload #>> '{open_access,oa_status}' AS text) ELSE NULL END = 'closed';

-- topic_eq
SELECT count(*) FROM research.advised_documents WHERE p_field = 'Social Sciences';

-- source_group
SELECT CASE WHEN jsonb_typeof(payload #> '{primary_location,source,display_name}') = 'string' THEN CAST(payload #>> '{primary_location,source,display_name}' AS text) ELSE NULL END AS source, count(*) FROM research.advised_documents GROUP BY CASE WHEN jsonb_typeof(payload #> '{primary_location,source,display_name}') = 'string' THEN CAST(payload #>> '{primary_location,source,display_name}' AS text) ELSE NULL END ORDER BY source NULLS FIRST;

-- citation_top
SELECT id, p_citations AS c FROM research.advised_documents ORDER BY c DESC NULLS LAST, id LIMIT 50;

-- year_group
SELECT p_year AS y, count(*) FROM research.advised_documents GROUP BY p_year ORDER BY y NULLS FIRST;

-- oa_eq
SELECT count(*) FROM research.advised_documents WHERE CASE WHEN jsonb_typeof(payload #> '{open_access,is_oa}') = 'boolean' THEN CAST(payload #>> '{open_access,is_oa}' AS boolean) ELSE NULL END = TRUE;

-- mixed
SELECT count(*) FROM research.advised_documents WHERE p_year >= 2022 AND p_citations >= 20;

-- document_read
SELECT id, payload FROM research.advised_documents WHERE p_field = 'Social Sciences' ORDER BY id LIMIT 20;
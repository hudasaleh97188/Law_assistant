-- The UAE law ontology. One PostgreSQL database holds the things, the links between them and the search.
-- Do not fill this by hand: build.py creates it from the law texts, knowledge/topics.yaml and knowledge/facts/*.yaml.
CREATE EXTENSION IF NOT EXISTS vector;

-- ── Things ─────────────────────────────────────────────────────────────────
-- in_corpus = false: a law we only know because another law names it (for example the repealed Law 8/1980).
CREATE TABLE law(
  law_id int PRIMARY KEY, type text, number text, year int, title_ar text, title_en text,
  issued date, effective date, repealed_on date, in_corpus boolean NOT NULL DEFAULT true);

-- One row per VERSION of an article. item_id is the site's own ID; the number is only a label, because a decree and
-- the law attached to it can both have an Article 1, and 15 can sit beside 15 bis.
-- A decree's own articles have no ID on the site, so they get a negative one.
CREATE TABLE article(
  item_id int PRIMARY KEY, law_id int NOT NULL REFERENCES law, position int NOT NULL,
  scope text NOT NULL DEFAULT 'law' CHECK (scope IN ('law','issuing_decree')),
  number text, section_path text, heading text, body text NOT NULL DEFAULT '',
  valid_from date, valid_to date, replaces int REFERENCES article,
  start_known boolean NOT NULL DEFAULT true,           -- false: valid_from is the day the amending decree was ISSUED; it started to apply later
  amended boolean NOT NULL DEFAULT false,              -- the site says this article had an earlier text
  topics_checked boolean NOT NULL DEFAULT false,       -- has the tagging step read this article yet?
  by_chapter boolean NOT NULL DEFAULT false,           -- its main topic comes from the law's own chapter heading; its clauses were not read one by one
  -- the article leaves details to the executive regulation, so an answer from it alone may be incomplete
  see_regulation boolean GENERATED ALWAYS AS (body ~ '(حدد|تقرر|بتحديد)\S*\s+(في\s+)?اللائحة التنفيذية') STORED);

CREATE TABLE definition(
  item_id int REFERENCES article, term text, meaning text NOT NULL, PRIMARY KEY(item_id, term));

-- The approved list of legal topics, from broad to narrow.
CREATE TABLE topic(
  topic text PRIMARY KEY, parent text REFERENCES topic, name_ar text UNIQUE NOT NULL, name_en text NOT NULL,
  also_called text[] NOT NULL DEFAULT '{}', means text NOT NULL DEFAULT '');

CREATE TABLE penalty(
  penalty_id serial PRIMARY KEY, item_id int NOT NULL REFERENCES article, clause text, punishes text,
  kind text NOT NULL CHECK (kind IN ('fine','prison','closure','total_cap','other')),
  min_aed numeric, max_aed numeric, min_months numeric, max_months numeric,
  per_worker boolean NOT NULL DEFAULT false, or_other boolean NOT NULL DEFAULT false,
  quote text NOT NULL, reviewed boolean NOT NULL DEFAULT false);

-- ── Links ──────────────────────────────────────────────────────────────────
-- Every link keeps the sentence it came from and whether a person has checked it.
CREATE TABLE law_link(
  from_law int REFERENCES law, relation text CHECK (relation IN
    ('amends','repeals','partially_repeals','supersedes','implements','suspends','refers_to','related')),
  to_law int REFERENCES law, from_item int REFERENCES article, effective date, ends date,
  quote text, reviewed boolean NOT NULL DEFAULT false,
  PRIMARY KEY(from_law, relation, to_law));
CREATE TABLE article_change(
  change_id serial PRIMARY KEY, by_law int NOT NULL REFERENCES law,
  action text NOT NULL CHECK (action IN ('replaces','adds','deletes','renumbers','suspends')),
  old_item int REFERENCES article, new_item int REFERENCES article,
  effective date NOT NULL, ends date,      -- ends: only for a suspension that is lifted
  start_known boolean NOT NULL DEFAULT true,  -- false: `effective` is the day the decree was issued
  quote text, reviewed boolean NOT NULL DEFAULT false,
  CHECK (old_item IS NOT NULL OR new_item IS NOT NULL));
CREATE TABLE article_cites(from_item int REFERENCES article, to_item int REFERENCES article, PRIMARY KEY(from_item, to_item));
-- is_main: the article is about this topic. Otherwise one clause touches it, and `quote` is that clause.
-- When the topic comes from the law's own chapters, `quote` is the chapter heading.
CREATE TABLE article_topic(
  item_id int REFERENCES article, topic text REFERENCES topic, is_main boolean NOT NULL,
  quote text, reviewed boolean NOT NULL DEFAULT false,
  PRIMARY KEY(item_id, topic), CHECK (is_main OR quote IS NOT NULL));

-- ── Search: two more columns on the article, not another system ────────────
-- PostgreSQL's Arabic stemmer treats إجازات and الإجازات differently, so every word is given the same prefix first.
CREATE FUNCTION ar_plain(t text) RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT regexp_replace(regexp_replace(coalesce(t,''), '[\u064B-\u065F\u0670\u0640\u200B-\u200F]', '', 'g'),
                        '\m([وف]?(ال|لل))?([ء-ي]{3,})', 'ال\3', 'g') $$;
-- Question words that would match almost any article.
CREATE FUNCTION ar_question(t text) RETURNS text LANGUAGE sql IMMUTABLE AS $$
  SELECT regexp_replace(t, '\m(كم|عدد|ما|ماذا|هو|هي|هل|عن|من|في|على|إلى|الى|مع|أو|كل|التي|الذي|المواد|المادة|مادة|تتحدث|أي|اي|يوجد)\M', ' ', 'g') $$;
ALTER TABLE article ADD COLUMN words tsvector GENERATED ALWAYS AS (
  setweight(to_tsvector('arabic', ar_plain(heading)), 'A') || setweight(to_tsvector('arabic', ar_plain(body)), 'B')) STORED;
CREATE INDEX ON article USING gin(words);
ALTER TABLE article ADD COLUMN meaning vector(1024);   -- one article, one vector (filled from embed.py's file)

-- ── What the agent uses ────────────────────────────────────────────────────
-- The law as it stands on a date. Everything below starts here, so repealed text is removed BEFORE searching.
CREATE FUNCTION articles_on(d date DEFAULT current_date) RETURNS SETOF article LANGUAGE sql STABLE AS $$
  SELECT a.* FROM article a JOIN law l USING(law_id)
  WHERE coalesce(a.valid_from, l.effective) <= d AND (a.valid_to IS NULL OR a.valid_to > d)
    AND (l.repealed_on IS NULL OR l.repealed_on > d)
    AND NOT EXISTS (SELECT 1 FROM article_change c WHERE c.old_item = a.item_id AND c.action = 'suspends'
                    AND c.effective <= d AND (c.ends IS NULL OR c.ends > d))
    AND NOT EXISTS (SELECT 1 FROM law_link k WHERE k.to_law = a.law_id AND k.relation = 'suspends'
                    AND k.effective <= d AND (k.ends IS NULL OR k.ends > d)) $$;

-- Anything here must be fixed before answering about an earlier date.
CREATE VIEW link_problems AS
  SELECT 'article '||old_item AS what, action||' was recorded but the end date was not' AS problem FROM article_change c JOIN article a ON a.item_id = c.old_item
   WHERE action IN ('replaces','deletes','renumbers') AND a.valid_to IS DISTINCT FROM c.effective
  UNION ALL SELECT 'article '||new_item, action||' was recorded but the start date was not' FROM article_change c JOIN article a ON a.item_id = c.new_item
   WHERE action IN ('replaces','adds','renumbers') AND a.valid_from IS DISTINCT FROM c.effective
  UNION ALL SELECT 'law '||to_law, relation||' was recorded but the law still looks in force' FROM law_link k JOIN law l ON l.law_id = k.to_law
   WHERE relation IN ('repeals','supersedes') AND l.repealed_on IS DISTINCT FROM k.effective
  UNION ALL SELECT 'law '||law_id||' article '||number, 'the site shows an earlier text; we have only today''s, without its start date'
   FROM article WHERE amended AND valid_from IS NULL AND valid_to IS NULL;

-- One law together with the regulations that carry it out: a search in the Labour Law must also see its executive regulation.
CREATE FUNCTION law_family(in_law int) RETURNS SETOF int LANGUAGE sql STABLE AS $$
  SELECT in_law UNION SELECT from_law FROM law_link WHERE to_law = in_law AND relation = 'implements' $$;

-- Search by words.
CREATE FUNCTION search_words(q text, k int DEFAULT 5, d date DEFAULT current_date, in_law int DEFAULT NULL)
RETURNS TABLE(item_id int, law_id int, number text, heading text, score real) LANGUAGE sql STABLE AS $$
  SELECT a.item_id, a.law_id, a.number, a.heading, ts_rank(a.words, t.q)
  FROM articles_on(d) a, (SELECT replace((plainto_tsquery('arabic', ar_plain(x)) ||
                        plainto_tsquery('arabic', ar_plain(regexp_replace(x, 'ه\M', 'ة', 'g'))))::text, '&', '|')::tsquery AS q
     FROM (SELECT ar_question(q) AS x) y) t
  WHERE a.words @@ t.q AND (in_law IS NULL OR a.law_id IN (SELECT law_family(in_law))) ORDER BY 5 DESC, 1 LIMIT k $$;

-- Search by meaning first, then add what only the words found. The two lists are kept apart on purpose: on the Labour Law
-- exam, meaning alone found 13 of 13 everyday questions, and blending the ranks (reciprocal rank fusion) dropped that to 7.
-- in_law: look inside one law and its regulations only. With 30 laws loaded, similar articles of other laws push the right one out of the first five.
CREATE FUNCTION search_articles(q text, v vector DEFAULT NULL, k int DEFAULT 5, d date DEFAULT current_date, in_law int DEFAULT NULL)
RETURNS TABLE(item_id int, law_id int, number text, heading text, found_by text, place bigint) LANGUAGE sql STABLE AS $$
  WITH a AS (SELECT * FROM articles_on(d) x WHERE in_law IS NULL OR x.law_id IN (SELECT law_family(in_law))),
       m AS (SELECT a.item_id, row_number() OVER (ORDER BY a.meaning <=> v, a.item_id) r FROM a
             WHERE v IS NOT NULL AND a.meaning IS NOT NULL AND (in_law IS NULL OR a.law_id = in_law) ORDER BY a.meaning <=> v LIMIT k),
       -- the best two from the regulations of that law, in places of their own
       g AS (SELECT a.item_id, row_number() OVER (ORDER BY a.meaning <=> v, a.item_id) r FROM a
             WHERE v IS NOT NULL AND a.meaning IS NOT NULL AND a.law_id <> in_law ORDER BY a.meaning <=> v LIMIT 2),
       w AS (SELECT s.item_id, row_number() OVER (ORDER BY s.score DESC, s.item_id) r FROM search_words(q, CASE WHEN v IS NULL THEN k ELSE 3 END, d, in_law) s),
       everything AS (SELECT item_id, 'meaning' how, r FROM m UNION ALL SELECT item_id, 'regulation', k + r FROM g UNION ALL SELECT item_id, 'words', k + 2 + r FROM w)
  SELECT item_id, a.law_id, a.number, a.heading, string_agg(how, ' + ' ORDER BY r), min(r) FROM everything JOIN a USING(item_id) GROUP BY 1, 2, 3, 4 ORDER BY 6 $$;

-- From the user's word to an approved topic.
CREATE FUNCTION find_topic(term text) RETURNS TABLE(topic text, name_ar text, name_en text) LANGUAGE sql STABLE AS $$
  SELECT topic, name_ar, name_en FROM topic
  WHERE ar_plain(term) IN (SELECT ar_plain(x) FROM unnest(also_called || name_ar) x)
     OR lower(term) = lower(name_en) OR lower(term) IN (SELECT lower(x) FROM unnest(also_called) x) $$;

-- Every article under a topic and all its narrower topics. A complete list, never "the best 5".
CREATE FUNCTION articles_about(about text, d date DEFAULT current_date)
RETURNS TABLE(item_id int, law_id int, number text, heading text, is_main boolean, quote text, reviewed boolean) LANGUAGE sql STABLE AS $$
  WITH RECURSIVE t AS (SELECT topic FROM topic WHERE topic = about UNION SELECT c.topic FROM topic c JOIN t ON c.parent = t.topic)
  SELECT a.item_id, a.law_id, a.number, a.heading, bool_or(x.is_main), string_agg(x.quote, ' … ' ORDER BY x.topic), bool_and(x.reviewed)
  FROM articles_on(d) a JOIN article_topic x USING(item_id) JOIN t USING(topic) GROUP BY 1,2,3,4,a.position ORDER BY a.law_id, a.position $$;

-- The count, plus how far it can be trusted.
CREATE FUNCTION count_about(about text, d date DEFAULT current_date)
RETURNS TABLE(main_articles bigint, touching_articles bigint, laws bigint, reviewed_by_person bigint, articles_checked bigint, articles_by_chapter bigint, articles_total bigint) LANGUAGE sql STABLE AS $$
  SELECT count(*) FILTER (WHERE is_main), count(*) FILTER (WHERE NOT is_main), count(DISTINCT law_id), count(*) FILTER (WHERE reviewed),
         (SELECT count(*) FROM articles_on(d) WHERE topics_checked), (SELECT count(*) FROM articles_on(d) WHERE by_chapter AND NOT topics_checked), (SELECT count(*) FROM articles_on(d)) FROM articles_about(about, d) $$;

-- Totals are calculated when asked, so they can never go stale.
CREATE VIEW law_totals AS
  SELECT l.law_id, coalesce(l.title_en, l.title_ar) AS title,
         count(a.item_id) FILTER (WHERE a.scope = 'law') AS law_articles,
         count(a.item_id) FILTER (WHERE a.scope = 'issuing_decree') AS decree_articles
  FROM law l LEFT JOIN articles_on() a USING(law_id) WHERE l.in_corpus GROUP BY 1, 2;

-- The agent logs in as this role: it can read everything and change nothing.
DO $$ BEGIN CREATE ROLE law_agent LOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END $$;
GRANT USAGE ON SCHEMA public TO law_agent;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO law_agent;
ALTER ROLE law_agent SET default_transaction_read_only = on;
ALTER ROLE law_agent SET statement_timeout = '10s';

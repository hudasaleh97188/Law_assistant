# UAE law assistant

[![Check](https://github.com/hudasaleh97188/law_assistant/actions/workflows/check.yml/badge.svg)](https://github.com/hudasaleh97188/law_assistant/actions/workflows/check.yml)

Ask questions about UAE federal law and get an answer with the article and the exact words of the law.

It holds 30 laws from [uaelegislation.gov.ae](https://uaelegislation.gov.ae/): 4,164 articles, 67 earlier texts of amended articles, and the links between them. Everything lives in one PostgreSQL database. Each article has a vector for its meaning, and an ontology around it: its dates, its topic, its penalties, and the laws that changed or cancelled it.

> A personal project, not an official service and not legal advice. The official text is the Arabic one on uaelegislation.gov.ae. No lawyer has reviewed the topics or the answers yet.

## What the tests say

| Question | Plain vector search | The ontology |
|---|---|---|
| Find the article for an everyday question | **123 of 150** in the first five results | No help: choosing the law first gives 116 of 150 |
| Give every article about a subject | 58% of the list on average, complete for 11 of 167 subjects | Has the list |
| Tell today's text from an earlier one | The earlier text comes first 35 times out of 67 | Every text has its dates |

So the project uses both: vectors to find, the ontology to list, count and date. How each number was measured, and what it does not show, is in [docs/results.md](docs/results.md).

The agent itself has not taken its 62-question exam with a strong model yet.

## Run it

You need Python 3.12, and PostgreSQL 16 with pgvector, for example:

```
docker run -d -p 5432:5432 -e POSTGRES_PASSWORD=law pgvector/pgvector:pg16
```

Build the database. On Windows, write `py` instead of `python`.

```
pip install "psycopg[binary]" pyyaml numpy openai sentence-transformers
python build.py --db "host=localhost user=postgres password=law dbname=postgres"
```

Ask a question. It works with any LLM service that speaks the OpenAI chat format and can call tools. On Windows, write `set` instead of `export`.

```
export LLM_BASE_URL=https://openrouter.ai/api/v1
export LLM_API_KEY=your-key
export LLM_MODEL=the-model
python agent.py --db "host=localhost user=law_agent password=read-only dbname=postgres" "كم يوم إجازتي السنوية؟"
```

Add `--show` to see each step.

## What is where

| Folder or file | What it holds |
|---|---|
| `build.py`, `ontology.sql` | Build the database from the files. It can be thrown away and built again at any time |
| `agent.py` | The assistant: one LLM, four tools, and a check that every quote is really in the law |
| `embed.py`, `vectors/` | Turn each article into a vector, and the vectors of all 30 laws |
| `tag.py` | Lets an AI draft the topics of a law, for a person to correct |
| `texts/` | The law texts and their history, and the list of the 30 laws |
| `knowledge/` | What the ontology knows: the topics, which chapter has which topic, and the facts of the Labour Law with their quotes |
| `get/` | How the texts were collected |
| `evals/` | The exam, the independent questions, and the scripts that measure |
| `tests/` | Tests of the code |
| `docs/` | [How it works](docs/how-it-works.md), [the results](docs/results.md), [sources and rules](docs/rules.md) |

## Run it on GitHub

**Check** runs by itself after each change and needs no key. For the other two, add your key once under Settings > Secrets and variables > Actions, with the name `LLM_API_KEY`. Then, under **Actions**:

- **Exam** asks the agent the 62 questions, marks the answers and saves them in `evals/results/`.
- **Tag** lets an AI draft the topics of the laws that have none. Start with one law and 50 articles.

## Not done yet

- No person has reviewed the topics, the facts or the exam answers.
- The agent has not taken the exam with a strong model.
- 24 laws, 1,042 articles, have no topics yet. `tag.py` has only been tested with a fake model.
- The five big codes have their topics from their chapter headings, so a count there can miss an article in another chapter.
- The site gives the day an amendment was issued, not the day it started. Answers about the weeks after a change can be wrong, and the agent says so.
- Two amended articles have no date on the site: Crimes Law 134 and Narcotics Law 93.

# UAE law assistant

Answers questions about UAE federal law from the text on [uaelegislation.gov.ae](https://uaelegislation.gov.ae/).
One ontology in PostgreSQL holds the laws, the articles, the topics, the penalties and the links between them. The vectors sit inside it.
It starts with the 30 laws in `laws_30.csv` and is built to grow to all of them.

**Now:** the Labour Law (33/2021) is in, all 74 articles, with vectors. The agent is written. The other 29 laws need step 1.

## Step 1: get the law texts (on your own computer)

The site refused the cloud server this was written on, so run this on a normal computer. You need Python 3.10 or newer.

```
git clone https://github.com/hudasaleh97188/law_assistant
cd law_assistant
py -m pip install playwright
py get_laws.py --limit 1
```

On a Mac or Linux, write `python3` instead of `py`.

You should see `1541 ar  ok  74/74 articles`. Then get the rest:

```
py get_laws.py
```

- It waits 6 seconds between pages on purpose, so 30 laws take at least 9 minutes. You can stop it and start it again; it skips what is done.
- It uses Edge or Chrome if they are installed. If it says no browser could be started: `py -m playwright install chromium`.
- `check` next to a law means an article came back empty. `failed` means the page did not load. Run it again for those.
- **If it says the site answered 403 or 429, stop.** Do not try to get around it. Open the site in a normal browser, wait, and try later.

**Give back one file: `corpus/laws.db`.** It has every article and a copy of each page, so nothing has to be downloaded twice.

```
git add corpus/laws.db
git commit -m "Law texts"
git push
```

This repository is public. Make it private first if you do not want the texts to be public here.

## Step 2: make the vectors

```
py -m pip install sentence-transformers pyyaml
py embed.py
```

The first run downloads the model BAAI/bge-m3 (about 2 GB) from huggingface.co. No graphics card is needed, but it is slower without one.
**Give back `vectors/bge-m3.npz`** the same way (`git add vectors/bge-m3.npz`).
The Labour Law's vectors are already here. Run it again after step 1: only new articles are done.

## Step 3: build the ontology

Needs PostgreSQL 16 with pgvector, for example `docker run -d -p 5432:5432 -e POSTGRES_PASSWORD=law pgvector/pgvector:pg16`.

```
py -m pip install "psycopg[binary]" pyyaml numpy
py build.py --db "host=localhost user=postgres password=law dbname=postgres"
```

The database can be thrown away and built again at any time. The truth is in the files:

| File | What it is | Made by |
|---|---|---|
| `corpus/laws.db`, `laws/*.json` | The law texts | `get_laws.py` |
| `topics.yaml` | The approved list of topics, from broad to narrow | A person approves it |
| `facts/<law>.yaml` | What each article is about, its penalties, its links | Drafted by AI, corrected by a person |
| `ontology.sql` | The tables, links and search functions | Written once |
| `vectors/*.npz` | The vectors | `embed.py` |
| `review/<law>.md` | The facts as a table, for checking | `build.py` |

`build.py` stops if a quote is not in the article word for word, if an amount is not in its quote, or if a topic is not on the list.

## Step 4: ask the agent

It works with any LLM service that speaks the OpenAI chat format and can call tools. On Windows, write `set` instead of `export`.

```
py -m pip install openai sentence-transformers
export LLM_BASE_URL=https://openrouter.ai/api/v1
export LLM_API_KEY=your-key
export LLM_MODEL=the-model
py agent.py --db "host=localhost user=law_agent password=read-only dbname=postgres" "كم يوم إجازتي السنوية؟"
```

Add `--show` to see each step. The agent has four tools: **query** (one read-only SQL SELECT), **articles about** (the count and complete list under a topic), **search** (by meaning, plus words) and **check every article** (reads all of them before it says something is not there).

Before an answer is shown, plain code checks that each cited article exists, is in force and contains the quoted words. If not, the model gets two chances to fix it, and then the answer is withheld. The agent refuses to start with a login that can change the database.

## How an article becomes part of the ontology

1. **Code, no AI:** the law, its dates, the article and its number, chapter, definitions, "Article (39) of this law", "Federal Law no. (8) of 1980".
2. **AI reads one article at a time** and fills a fixed form: which approved topics it is about, which it only touches (with the clause), penalties, and links to other laws.
3. **Code checks the form** against the article text.
4. **A person checks** `review/<law>.md` and corrects `facts/<law>.yaml`. Until then every fact is marked as not reviewed.
5. **The vector is added** to the same article row.

One article is one chunk. In the Labour Law only Article 1 is over 500 words, and it is the list of definitions, which is stored term by term as well.

## How we know it is right

No test proves a legal assistant is always right. These checks show where it is wrong, and each one can stop a release.

| Question | Check | Now |
|---|---|---|
| Is the text complete? | `get_laws.py` compares the articles with the site's own index | Labour Law 74 of 74 |
| Is each fact in the law? | `build.py` refuses a quote or amount that is not in the article | All pass |
| Are tags missing? | `evals/check_data.py` looks for a topic's words in articles without that topic | 6 real gaps found and fixed, 1 left to look at |
| Does the database answer correctly? | 17 exam answers are read straight from the database | 17 of 17 |
| Does search find the article? | `evals/score_search.py`, 28 questions | Table below |
| Does the AI answer correctly? | `evals/score_answers.py`, 49 questions | Not run yet with a strong model |
| Is the exam itself right? | A lawyer reads `evals/questions.yaml` | Not done yet |

The exam has counts, complete lists, single facts, everyday wording, questions that need two articles, penalties, links and 8 traps, where the right answer is "no" or "the law does not say".
An answer is a **serious mistake** if it invents an article or a quote, answers something the law does not say, or says something is missing when it is there.

**To test ChatGPT or any other AI:** give it only `evals/exam.md` and `laws/1541_ar.json`, not this repository, because the answers are in it. Save its reply as `answers.jsonl`, then:

```
py evals/score_answers.py answers.jsonl --db "..."
```

**To check the tags with a second reader:** give another AI `topics.yaml` and the law text, ask for the format of `facts/1541.yaml`, then run `py evals/check_data.py --db "..." --second its_file.yaml`. A person decides where the two differ.

Search score on the Labour Law. The questions, the tags and the topic picks have the same author, so treat this as a first look:

| | Questions in the law's words (15) | Questions in everyday words (13) |
|---|---|---|
| Word search, right article in the first 5 | 15 | 3 |
| Topic list, if the right topic is picked | 15 | 13 |
| Vectors (bge-m3), right article in the first 5 | 15 | 13 |
| Words and vectors with blended ranks | 15 | 7 |

Blending made search worse, because wrong word matches pushed out the right article. So the agent gets the five best by meaning first, and then up to three that only the words found. With one law of 74 articles this is an easy test; it has to be repeated with all 30.

The code has its own tests:

```
py tests/test_download.py                 the downloader, on a small copy of the site's layout
py tests/test_ontology.py --db "..."      the rules: versions, repeals, suspensions, counts, read-only agent
py tests/test_exam.py --db "..."          the exam marker, with planted mistakes
py tests/test_agent.py --db "..."         the agent, with a fake model that invents quotes and tries to delete data
```

## Not done yet

- A person has not reviewed any fact.
- `get_laws.py` has only been tested on a small copy of the site's layout, not on the real site from start to finish.
- Articles 8, 54 and 60 of the Labour Law were amended. Only today's text is stored, so do not use it for questions about an earlier date.
- 32 of the 74 articles leave details to the executive regulation (Cabinet Resolution 1/2022), which comes with step 1.
- The agent has not taken the whole exam with a strong model. That needs an LLM key.
- `later/pdf_text.py` reads PDFs. It is not part of the first version and has not been run on a real PDF.

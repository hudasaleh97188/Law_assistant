# UAE law assistant

Answers questions about UAE federal law from the text on [uaelegislation.gov.ae](https://uaelegislation.gov.ae/).
One ontology in PostgreSQL holds the laws, the articles, the topics, the penalties and the links between them. The vectors sit inside it.
It starts with the 30 laws in `laws_30.csv` and is built to grow to all of them.

**Now:** the Labour Law (33/2021) is in, all 74 articles. The other 29 laws need step 1.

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

## Step 2: make the vectors (same computer)

```
py -m pip install sentence-transformers pyyaml
py embed.py
```

The first run downloads the model BAAI/bge-m3 (about 2 GB) from huggingface.co. No graphics card is needed, but it is slower without one.
**Give back `vectors/bge-m3.npz`** the same way (`git add vectors/bge-m3.npz`).
It can be run for the Labour Law alone, before step 1.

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

## How an article becomes part of the ontology

1. **Code, no AI:** the law, its dates, the article and its number, chapter, definitions, "Article (39) of this law", "Federal Law no. (8) of 1980".
2. **AI reads one article at a time** and fills a fixed form: which approved topics it is about, which it only touches (with the clause), penalties, and links to other laws.
3. **Code checks the form** against the article text.
4. **A person checks** `review/<law>.md` and corrects `facts/<law>.yaml`. Until then every fact is marked as not reviewed.
5. **The vector is added** to the same article row.

One article is one chunk. In the Labour Law only Article 1 is over 500 words, and it is the list of definitions, which is stored term by term as well.

## Tests

```
py tests/test_download.py                 the downloader, on a small copy of the site's layout
py tests/test_ontology.py --db "..."      the rules: versions, repeals, suspensions, counts, read-only agent
py tests/score_search.py --db "..."       18 questions: how often is the right article found?
```

Search score on the Labour Law. The questions and the topic picks were written by the same author as the tags, so treat this as a first look:

| | Questions in the law's words (8) | Questions in everyday words (10) |
|---|---|---|
| Word search, right article in the first 5 | 8 | 3 |
| Topic list, if the right topic is picked | 8 | 10 |
| Vectors | not measured yet | not measured yet |

## Not done yet

- A person has not reviewed any fact.
- `get_laws.py` has only been tested on a small copy of the site's layout, not on the real site from start to finish.
- Articles 8, 54 and 60 of the Labour Law were amended. Only today's text is stored, so do not use it for questions about an earlier date.
- 32 of the 74 articles leave details to the executive regulation (Cabinet Resolution 1/2022), which comes with step 1.
- The agent that uses all this. It gets three tools: query, search, and list everything under a topic.
- `later/pdf_text.py` reads PDFs. It is not part of the first version and has not been run on a real PDF.

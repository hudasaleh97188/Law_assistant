# How it works

![From law text to a checked answer](pictures/7_architecture.png)

## One row per article

![One article in the database: its text and vector, then the dates, topic and fines that the ontology adds](pictures/2_one_article.png)

Plain RAG stores the text of each article and its vector. Here the same row also carries what the law itself says around that text.

| Table | What it holds |
|---|---|
| `law` | Each law: number, dates, whether it was repealed |
| `article` | Each version of each article: text, place in the law, start and end date, vector |
| `definition` | Terms the law defines |
| `topic`, `article_topic` | The list of topics, and which article is about which topic, with the clause that shows it |
| `penalty` | Fines, prison terms and other penalties, with the sentence they come from |
| `law_link` | Which law amends, repeals, implements or refers to which |
| `article_change` | Which decree replaced which text |
| `article_cites` | "Article (39) of this law" as a link |

The view that matters most is `articles_on('2022-06-01')`: the law as it stood on that day.

## How an article gets its place

1. **Code, no AI.** The law, its dates, the article, chapter and definitions. The earlier texts and the decree that replaced each one. "Article (39) of this law". Which law repeals which.
2. **The law's own chapters.** In the five big codes, the chapter heading gives the main topic ("Bribery", Articles 275 to 287). An AI assistant wrote that table from the headings (`knowledge/chapters.yaml`). No AI read the articles for it.
3. **AI, last.** For the other laws an AI fills a fixed form (`tag.py`). Code sends it back if a quote is not in the article, an amount is not in its quote, or a topic is not on the list. Only the Labour Law has been read clause by clause so far.
4. **A person checks** `knowledge/review/<law>.md` and corrects `knowledge/facts/<law>.yaml`. Until then every fact is marked as not reviewed.
5. **The vector** goes into the same row.

`build.py` stops if a quote is not in the article word for word, if an amount is not in its quote, or if a topic is not on the list.

One article is one chunk. The middle article has 47 words, and only 17 of 4,164 have more than 500, mostly lists of definitions.

## How the agent answers

It has four tools:

- **search**: find articles by meaning, in all laws or in one, today or on an earlier day
- **articles about**: the complete list and the count under a topic
- **query**: one read-only SQL `SELECT`, for dates, penalties, totals and links
- **check every article**: read a whole law before saying that something is not in it

Before an answer is shown, plain code checks that each cited article exists, is in force on that day and contains the quoted words. If not, the model gets two chances to fix it. After that the answer is withheld. The agent refuses to start with a login that can change the database.

## Dates

The site gives the day an amending decree was *issued*, not the day it started to apply. The database keeps that difference (`start_known`), and the agent adds a note to its answer.

## Add or refresh laws

1. Open <https://uaelegislation.gov.ae/ar/legislations/1541> in Chrome or Edge, press F12 and open **Console**. Paste all of `get/browser_get.js` and press Enter. To add laws, put their numbers in the first list. It reads one page at a time with pauses, about an hour for 30 laws, and carries on where it stopped if you paste it again. If the site refuses a page, it stops. Do not try to get around that.
2. It saves `uae_laws.json.gz`. Then run:

```
pip install beautifulsoup4
python get/from_browser.py uae_laws.json.gz
python tests/test_corpus.py
python embed.py
python build.py --db "..."
```

`embed.py` downloads the model BAAI/bge-m3 (about 2 GB) once and only does new articles. No graphics card is needed. `--fast` is about twice as fast.

`get/get_laws.py` is an older way to collect the pages, with Playwright. It does not fetch the earlier texts and has not been run on the real site. `get/pdf_text.py` reads PDFs. It is not used and has not been run on a real PDF.

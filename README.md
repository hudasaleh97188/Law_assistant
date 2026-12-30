# UAE law assistant

Answers questions about UAE federal law from the text on [uaelegislation.gov.ae](https://uaelegislation.gov.ae/).
One ontology in PostgreSQL holds the laws, the articles, the topics, the penalties and the links between them. The vectors sit inside it.
It starts with the 30 laws in `laws_30.csv` and is built to grow to all of them.

**Now:** all 30 laws are in: 4,164 articles, 67 earlier texts of amended articles, the links between laws, and a vector for every text. The Labour Law was read clause by clause for topics. The five big codes have their topics from their own chapters. The other 24 laws have no topics yet.

You do not need steps 1 and 2 again unless a law changes or you add new ones.

## Step 1: get the law texts (on your own computer)

The site refused the cloud server this was written on, so this runs in a normal browser.

1. Open <https://uaelegislation.gov.ae/ar/legislations/1541> in Chrome or Edge, press F12 and open **Console**.
2. Paste all of `browser_get.js` and press Enter. To add laws, put their numbers in the first list. Leave the tab open. It reads one page at a time with pauses, about an hour for 30 laws, and it carries on where it stopped if you paste it again.
3. It saves `uae_laws.json.gz`. Then run `py -m pip install beautifulsoup4`, `py from_browser.py uae_laws.json.gz` and `py tests/test_corpus.py`.

It stops by itself if the site refuses a page. Do not try to get around that. `get_laws.py` is an older way to do the same with Playwright. It does not fetch the earlier texts and has not been run on the real site.

## Step 2: make the vectors

```
py -m pip install sentence-transformers pyyaml
py embed.py
```

The first run downloads the model BAAI/bge-m3 (about 2 GB) from huggingface.co. No graphics card is needed, but it is slower without one.
**Give back `vectors/bge-m3.npz`** the same way (`git add vectors/bge-m3.npz`).
The vectors of all 30 laws are already here. Run it again after step 1: only new articles are done. `--fast` is about twice as fast.

## Step 3: build the ontology

Needs PostgreSQL 16 with pgvector, for example `docker run -d -p 5432:5432 -e POSTGRES_PASSWORD=law pgvector/pgvector:pg16`.

```
py -m pip install "psycopg[binary]" pyyaml numpy
py build.py --db "host=localhost user=postgres password=law dbname=postgres"
```

The database can be thrown away and built again at any time. The truth is in the files:

| File | What it is | Made by |
|---|---|---|
| `corpus/laws.db` | The law texts and their history | `browser_get.js`, `from_browser.py` |
| `topics.yaml` | The approved list of topics, from broad to narrow | A person approves it |
| `chapters.yaml` | The topics of the five big codes, by their own chapters | Written from the chapter headings |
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

1. **Code, no AI:** the law, its dates, the article, chapter and definitions; the earlier texts and the decree that replaced each one; "Article (39) of this law"; which law repeals which; which regulation carries out which law.
2. **The big codes:** the law's own chapter heading gives the main topic ("Bribery", Articles 275 to 287).
3. **The other laws:** an AI reads each article and fills a fixed form (`tag.py`). Code sends it back if a quote is not in the article, an amount is not in its quote, or a topic is not on the list.
4. **A person checks** `review/<law>.md` and corrects `facts/<law>.yaml`. Until then every fact is marked as not reviewed.
5. **The vector is added** to the same article row.

One article is one chunk. The middle article has 47 words, and only 17 of 4,164 have more than 500, mostly lists of definitions.

**Dates.** The site gives the day an amending decree was *issued*, not the day it started. So an answer about the weeks after a change can be wrong, and the agent says which day it used.

## How we know it is right

No test proves a legal assistant is always right. These checks show where it is wrong, and each one can stop a release.

| Question | Check | Now |
|---|---|---|
| Is the text complete? | `tests/test_corpus.py`: every law counts 1, 2, 3 to its last article | 30 of 30 laws |
| Is each fact in the law? | `build.py` refuses a quote or amount that is not in the article | All pass |
| Are tags missing? | `evals/check_data.py`, and a second AI that tagged the Labour Law without seeing our tags | Same main topic in 73 of 74 articles; 12 missing tags found and added |
| Does the database answer correctly? | 22 exam answers are read straight from the database | 22 of 22 |
| Does search find the article? | `evals/score_search.py`, 36 questions | Table below |
| Does the AI answer correctly? | `evals/score_answers.py`, 62 questions | **Not run yet with a strong model** |
| Is the exam itself right? | A lawyer reads `evals/questions.yaml` | **Not done yet** |

The exam has counts, complete lists, single facts, everyday wording, questions that need two articles, penalties, links, the law on an earlier day, and traps, where the right answer is "no" or "the law does not say".
An answer is a **serious mistake** if it invents an article or a quote, answers something the law does not say, or says something is missing when it is there.

**To test ChatGPT or any other AI:** give it only `evals/exam.md` and `laws/1541_ar.json`, not this repository, because the answers are in it. Save its reply as `answers.jsonl`, then:

```
py evals/score_answers.py answers.jsonl --db "..." --labour
```

**To check the tags with a second reader:** give another AI `topics.yaml` and the law text, ask for the format of `facts/1541.yaml`, then run `py evals/check_data.py --db "..." --second its_file.yaml`. A person decides where the two differ.

Search score with all 30 laws loaded. Found = the right article is in the first five, or under the chosen topic:

| Way of looking | The law's words (20) | Everyday words (16) |
|---|---|---|
| Words only | 17 | 1 |
| Vectors, all laws together (plain RAG) | 19 | 10 |
| Vectors inside the right law | 18 | 15 |
| The topic's list of articles | 16 | 14 |
| Inside the right law, or the topic | 19 | 15 |

In the last three rows the law and the topic were chosen by an independent AI that saw only the names of the laws and topics, not our answers (`evals/second_reader/picks_nemotron.txt`). With only the Labour Law loaded, plain vectors had found 13 of 13 everyday questions. With 30 laws, similar articles of other laws hide the right one, and the ontology brings it back.
The questions were written by the author of the tags, so a lawyer's own questions would be a harder and fairer test.

The code has its own tests:

```
py tests/test_download.py                 the downloader, on a small copy of the site's layout
py tests/test_ontology.py --db "..."      the rules: versions, repeals, suspensions, counts, read-only agent
py tests/test_exam.py --db "..."          the exam marker, with planted mistakes
py tests/test_agent.py --db "..."         the agent, with a fake model that invents quotes and tries to delete data
py tests/test_corpus.py                   the law texts: complete, in order, with dates
py tests/test_tag.py                      the AI tagging, with a fake model that sends a wrong form
```

## Run it on GitHub

Add your key once: Settings > Secrets and variables > Actions > New repository secret, name `LLM_API_KEY`. Then, under **Actions**:

- **Exam** builds everything, runs all tests, takes the exam and saves the result in `evals/results/`.
- **Tag** lets the AI draft the topics of the laws that have none. Start with one law and 50 articles, and read the result.

## Not done yet

- No person has reviewed any fact or any exam answer.
- The agent has not taken the exam with a strong model. That needs a key.
- 24 laws, 1,042 articles, have no topics yet. `tag.py` is written and tested with a fake model only.
- The big codes have main topics but no clause-by-clause reading, so a topic count there can miss an article in another chapter.
- Two amended articles have no date on the site: Crimes Law 134 and Narcotics Law 93.
- `later/pdf_text.py` reads PDFs. It is not part of the first version and has not been run on a real PDF.

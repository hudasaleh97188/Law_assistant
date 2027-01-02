# Results, and how to repeat them

Measured on 30 December 2026 with 30 laws (4,164 articles) and the embedding model BAAI/bge-m3. The vectors are in the repository, so the search tests need no model and no key:

```
python evals/score_search.py --db "..."
python evals/score_lists.py --db "..."
```

## 1. Finding one article

150 articles were picked at random (seed 20261230). An AI, NVIDIA Nemotron 3 Ultra, wrote one everyday question for each. It saw the article, not our topics. "Found" means that this exact article is among the first results. Every way of searching gets the same number of results.

| Way of searching | First 5 | First 10 | First 20 |
|---|---|---|---|
| PostgreSQL's word search | 62 | 73 | 85 |
| Hybrid: words and vectors blended by reciprocal rank fusion | 101 | 118 | 130 |
| **Vectors, all laws together (plain RAG)** | **123** | **131** | **139** |
| An AI picks one law, then vectors inside it | 116 | 118 | 127 |
| An AI picks one or two topics, then vectors inside them | 79 | 84 | 85 |
| Vectors inside the right law, if it were always known | 132 | 134 | 144 |

The AI picked the right law 133 times. With five results, picking the law first won 8 questions that plain vectors had missed and lost 15 that they had found. With ten results it won 2 and lost 15. The AI that picked was the same model that wrote the questions, in a separate conversation, and it saw only the names of the laws and topics.

![Right article in the first five results: word search 62, hybrid 101, vectors 123, an AI picks the law first 116](pictures/3_fair_test.png)

Hybrid search takes the first 60 places of both lists, with equal weight and the usual constant of 60. The word list is much weaker, so it pulls wrong articles up. PostgreSQL's built-in word ranking is used; a stronger keyword engine or tuned weights could do better.

The older set of 36 questions was written by the author of the topics. There, picking the law first is a little ahead: 32 against 29 with five results, 32 against 31 with ten, 33 against 34 with twenty.

**A correction.** The first version of this comparison said "ontology 34, plain vectors 29" out of 36. That was not fair. Plain search could return five articles, while the other side could return up to ten, plus every article under a topic. With equal numbers of results the lead almost disappears, and on the 150 independent questions it is gone.

What this does not show:

- The question writer had just read the article, so real people's questions will be harder for every method.
- Another article may also answer a question. It still counts as wrong here, for every method.
- In use, the agent can read the results and search again with better words. That is not measured here.

## 2. Complete lists

167 chapters of the five big codes have 5 to 60 articles, 2,682 articles in all. For each one the question is "Which articles regulate X?", and vector search may return exactly as many articles as the chapter has.

| | Average share found | Complete lists |
|---|---|---|
| As many results as the chapter has articles | 58% | 11 of 167 |
| Three times as many results | 79% | 64 of 167 |

![167 chapters by the share of their articles that the search found](pictures/4_complete_lists.png)

The answer key is the law's own chapter. The ontology takes its topics from the same chapters, so it has these lists by design. This is not a race between the two. It shows how much a search leaves out without saying so. A chapter can hold an article about something else, and an article of another law counts as wrong, so 100% is not quite reachable.

## 3. Old and new text

67 texts were replaced by an amendment. The similarity between an old text and today's text is 0.98 (middle value). Two random articles have 0.52. With old and new texts in one pile, a search by the article's heading puts the old text above today's text 35 times out of 67.

![Article 60 of the Labour Law: the fine changed, the vector hardly did](pictures/5_old_and_new.png)

## 4. With one law and with 30

28 of the 36 older questions are about the Labour Law. With only that law loaded, vectors find 28 of 28 in the first five. With all 30 laws loaded, 22 of 28.

## 5. Is the data itself right?

| Question | Check | Result |
|---|---|---|
| Is the text complete? | `tests/test_corpus.py`: every law counts 1, 2, 3 to its last article | 30 of 30 laws |
| Is each fact in the law? | `build.py` refuses a quote or amount that is not in the article | All pass |
| Are topics missing? | A second AI tagged the Labour Law without seeing our tags | At least one main topic in common in 73 of 74 articles, all of them in 66. Six of its extra tags were confirmed in the text and added |
| Does the database answer correctly? | `evals/check_data.py`: 22 exam answers read straight from the database | 22 of 22 |
| Does the agent answer correctly? | `evals/score_answers.py`, 62 questions | **Not run yet with a strong model** |
| Is the exam itself right? | A lawyer reads `evals/questions.yaml` | **Not done yet** |

The exam has counts, complete lists, single facts, everyday wording, questions that need two articles, penalties, links, the law on an earlier day, and traps, where the right answer is "no" or "the law does not say". An answer is a **serious mistake** if it invents an article or a quote, answers something the law does not say, or says something is missing when it is there.

## 6. What the database holds

```sql
SELECT count(*) FROM articles_on();                                                                     -- 4,164 articles in force
SELECT count(*) FROM article WHERE valid_to IS NOT NULL;                                                -- 67 earlier texts
SELECT count(*) FROM article_cites;                                                                     -- 494 links between articles
SELECT count(*) FROM law_link WHERE relation = 'repeals';                                               -- 23 repeals
SELECT count(*) FROM articles_on() WHERE by_chapter AND NOT topics_checked;                             -- 3,032 topics from chapters
SELECT count(*) FROM articles_on() WHERE scope = 'law' AND NOT by_chapter AND NOT topics_checked;       -- 1,042 without a topic yet
```

## Test it yourself

**A fresh set of questions.** `python evals/new_questions.py --seed 7 > task.txt` picks 150 other articles and writes the task for any AI.

**ChatGPT or any other AI.** Give it only `evals/exam.md` and `texts/1541_ar.json`, not this repository, because the answers are in it. Save its reply as `answers.jsonl`, then run `python evals/score_answers.py answers.jsonl --db "..." --labour`.

**A second reader for the topics.** Give another AI `knowledge/topics.yaml` and a law text, and ask for the format of `knowledge/facts/1541.yaml`. Then run `python evals/check_data.py --db "..." --second its_file.yaml`. A person decides where the two differ.

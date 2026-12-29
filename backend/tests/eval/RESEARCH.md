# Evaluating penKeep Research

The first 20 questions all passed. On [50 new questions across 53 companies](research_holdout.py#L78),
penKeep passed 30. Every failure was a refusal to answer a question the system
had enough evidence to answer.

Take “What’s the last closing price you have for FedEx stock?” The model chose
the right source. The application tried to look up a company called “you have
for FedEx”. Removing “you have” made the same request pass.

## How I isolated the failure

I [scored the model’s first choice of source and metric](research_runner.py#L73)
separately from the final answer. On 18 of the 20 failures, that first choice
was correct. I then replayed all 20 with the correct company and metric supplied
instead of calling the model. All 20 still failed.

The fix was to ask the model for the exact company words in the question,
the metric and the reporting period. The server checks those against the
original question and the issuer record before using [filings](../../app/services/idea_figures.py)
or [closing prices](../../app/services/idea_quotes.py). It must still reject a
company-wide total when the user asks about one product.

## Results

Both runs used `gpt-5.6-luna`, the same questions, the same fixed evidence and
the same [grader](research_runner.py#L44). The baseline ran on
[`4515d84`](https://github.com/chudah1/copilot/commit/4515d84b7242c52357e603f0930ee636638a9710).

| Check | First run | After the fix |
| --- | ---: | ---: |
| Filing figures, including comparisons and former names | 10/26 | 26/26 |
| Closing prices | 3/7 | 7/7 |
| News | 5/5 | 5/5 |
| Business explanations | 6/6 | 6/6 |
| Expected refusals | 6/6 | 6/6 |
| **Overall** | **30/50** | **50/50** |
| First choice of source and metric, answerable questions only | 42/44 | 44/44 |

The model was live. The financial records, prices and news were fictional and
fixed so a change in the data couldn't change the score. The grader checks
issuer identity, routing and, for sourced answers, the dated answer and
citations. [Negative controls](test_research_evals.py) swap figures between
issuers, remove citations and inject provider errors. A timeout is not a
correct refusal.

The second run is a regression result. I had already seen the failures.
It doesn't measure performance on another unseen set, live data retrieval
or the factual quality of free-form explanations.

## Second holdout: 53 different companies

The [next 50 questions](research_generalisation.py) scored **40/50** on the
first run and **49/50** after the validation changes. The model identified
the source and metric on all 44 answerable questions in both runs. The
validator still needed to recognise equivalent formulas and distinguish a
comparison between companies from a sale by one company to another.

One case exposed a problem in the test itself. The question specifies NYSE
but the mock SEC record says Nasdaq. The grader expects a price. Research
refused the conflicting listing and passed an offline replay when only the
venue changed. The original test and its failed score are preserved.

## Run it

From `backend/` with the project dependencies installed:

```sh
# Check fixture coverage without a model, then exercise the grader's controls.
python -m tests.eval.research_holdout
python -m tests.eval.research_generalisation
python -m pytest -q tests/eval/test_research_evals.py

# Paid: requires OPENAI_API_KEY. Up to two model attempts per question.
python -m tests.eval.research_holdout --live
python -m tests.eval.research_generalisation --live
```

The live command prints a diagnostic row for each question, then a JSON
scorecard. A failed case returns a nonzero exit code. Model outputs can vary.

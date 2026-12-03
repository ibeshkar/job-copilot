# Retrieval evaluation corpus (fictional)

Everything in this folder is **made up**. "Lena Hartmann" is not a real person; Nordwind
Telematics, Hafenlogik Systems, Kranich Mobility, Elbe Robotics and Wattenmeer Energy do not
exist. The eight documents in `corpus/` form one user's knowledge base (an English CV, a
German CV with different facts, a German reference letter, certificates, two project READMEs,
a brag doc and private application notes). The app's ingestion splits them into 36 chunks.

`queries.json` holds 81 queries in seven kinds (exact tokens, paraphrases, planner-style
keyword lists, German ↔ English, distractors, and two kinds whose right answer is "no hit").
For each query it labels the chunks that are real evidence. A label is a chunk id
("<file>#<chunk number>") plus a quote that must be in that chunk, so a change to the chunking
breaks the loader instead of silently changing the meaning of the numbers. `distractors` are
chunks that only look relevant (the same words in another context).

Changing a document or a query changes the numbers in docs/EVALUATION.md §10: re-run
`uv run python -m evals.retrieval.run --embeddings offline`, commit the new artifact and
update the doc (`tests/test_retrieval_eval.py` fails until you do).

Used by `evals/retrieval/` (see docs/EVALUATION.md, "Retrieval") and
`tests/test_retrieval_eval.py`.

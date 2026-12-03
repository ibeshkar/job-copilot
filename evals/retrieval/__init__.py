# What: the retrieval evaluation: a labelled set of queries over a fictional knowledge base,
#       ranking metrics, a deterministic stand-in embedding and the runner that compares
#       exact-word, embedding and hybrid search.
# Why: "hybrid search is better" is a claim; this package turns it into numbers that anyone
#      can reproduce offline, and into a regression test.
# Used by: `uv run python -m evals.retrieval.run`, tests/test_retrieval_eval.py, CI.

# RAG Part 7: Put a number on retrieval

A guided notebook for [Your RAG System Is Wrong. Here's How to Find Out Why.](https://aiinpracticehub.com/articles/your-rag-system-is-wrong-heres-how-to-find-out-why/), from [AI in Practice Hub](https://aiinpracticehub.com).

No API key is needed. No language model is called. The notebook measures a search over five documents with four test questions.

## Run it on your own computer

You need Python 3.12 or newer and Git.

Windows (PowerShell):

```
git clone --branch rag-v1.0 https://github.com/aiinpracticehub/try-it-yourself.git
cd try-it-yourself\rag\part7
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install notebook
jupyter notebook part7_guided.ipynb
```

macOS and Linux:

```
git clone --branch rag-v1.0 https://github.com/aiinpracticehub/try-it-yourself.git
cd try-it-yourself/rag/part7
python3 -m venv .venv
source .venv/bin/activate
pip install notebook
jupyter notebook part7_guided.ipynb
```

Git reports that the copy is in "detached HEAD" state. That is expected: you have the fixed release rag-v1.0.

The notebook's first two steps fetch the TechNova project and install its four pinned packages into this environment. Nothing is installed outside it.

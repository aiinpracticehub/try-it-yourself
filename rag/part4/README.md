# RAG Part 4: Two ways to search, and what combining them does

A guided notebook for [Chunking, Retrieval, and the Decisions That Break RAG](https://aiinpracticehub.com/articles/chunking-retrieval-and-the-decisions-that-break-rag/), from [AI in Practice Hub](https://aiinpracticehub.com).

No API key is needed. The exercise stops at retrieval: no answer is generated.

## Run it on your own computer

You need Python 3.12 or newer and Git.

Windows (PowerShell):

```
git clone --branch rag-v1.0 https://github.com/aiinpracticehub/try-it-yourself.git
cd try-it-yourself\rag\part4
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install notebook
jupyter notebook part4_guided.ipynb
```

macOS and Linux:

```
git clone --branch rag-v1.0 https://github.com/aiinpracticehub/try-it-yourself.git
cd try-it-yourself/rag/part4
python3 -m venv .venv
source .venv/bin/activate
pip install notebook
jupyter notebook part4_guided.ipynb
```

Git reports that the copy is in "detached HEAD" state. That is expected: you have the fixed release rag-v1.0.

The notebook's first two steps fetch the TechNova project and install its four pinned packages into this environment. Nothing is installed outside it.

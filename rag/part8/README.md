# RAG Part 8: When the document changes

A guided notebook for [RAG in Production: What Breaks After Launch](https://aiinpracticehub.com/articles/rag-in-production-what-breaks-after-launch/), from [AI in Practice Hub](https://aiinpracticehub.com).

## Run it on your own computer

You need Python 3.12 or newer and Git.

Windows (PowerShell):

```
git clone --branch rag-v1.0 https://github.com/aiinpracticehub/try-it-yourself.git
cd try-it-yourself\rag\part8
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install notebook
jupyter notebook part8_guided.ipynb
```

macOS and Linux:

```
git clone --branch rag-v1.0 https://github.com/aiinpracticehub/try-it-yourself.git
cd try-it-yourself/rag/part8
python3 -m venv .venv
source .venv/bin/activate
pip install notebook
jupyter notebook part8_guided.ipynb
```

Git reports that the copy is in "detached HEAD" state. That is expected: you have the fixed release rag-v1.0.

The notebook's first two steps fetch the TechNova project and install its four pinned packages into this environment. Nothing is installed outside it.

No API key is needed. The exercise stops at retrieval: no answer is generated.

# RAG Part 5: Find the evidence, then ask a model

A guided notebook for [Build a RAG System in Practice](https://aiinpracticehub.com/articles/build-a-rag-system-in-practice/), from [AI in Practice Hub](https://aiinpracticehub.com).

## Run it on your own computer

You need Python 3.12 or newer and Git.

Windows (PowerShell):

```
git clone https://github.com/aiinpracticehub/try-it-yourself.git
cd try-it-yourself\rag\part5
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install notebook
jupyter notebook part5_guided.ipynb
```

macOS and Linux:

```
git clone https://github.com/aiinpracticehub/try-it-yourself.git
cd try-it-yourself/rag/part5
python3 -m venv .venv
source .venv/bin/activate
pip install notebook
jupyter notebook part5_guided.ipynb
```

The notebook's first two steps fetch the TechNova project and install its four pinned packages into this environment. Nothing is installed outside it.

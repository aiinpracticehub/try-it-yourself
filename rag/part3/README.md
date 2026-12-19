# RAG Part 3: Prepare once, search many times

A guided notebook for [How RAG Works: The Complete Pipeline](https://aiinpracticehub.com/articles/how-rag-works-the-complete-pipeline/), from [AI in Practice Hub](https://aiinpracticehub.com).

No API key is needed. No language model is called. The notebook prepares five documents and searches that index.

## Run it on your own computer

You need Python 3.12 or newer and Git.

Windows (PowerShell):

```
git clone https://github.com/aiinpracticehub/try-it-yourself.git
cd try-it-yourself\rag\part3
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install notebook
jupyter notebook part3_guided.ipynb
```

macOS and Linux:

```
git clone https://github.com/aiinpracticehub/try-it-yourself.git
cd try-it-yourself/rag/part3
python3 -m venv .venv
source .venv/bin/activate
pip install notebook
jupyter notebook part3_guided.ipynb
```

The notebook's first two steps fetch the TechNova project and install its four pinned packages into this environment. Nothing is installed outside it.

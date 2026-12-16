# find-that-chat

Find saved Claude Code and Codex conversations from a local web page, your terminal, or Python. Start with exact words; turn on search by meaning when you choose.

Install in your project's virtual environment (Python 3.10–3.14; Git required):

```sh
pip install "find-that-chat @ git+https://github.com/fuellabs-ai/find-that-chat@v0.2.0"
```

Open the web page:

```sh
find-that-chat
```

Search from the terminal:

```sh
find-that-chat search "why did people keep getting logged out?"
```

Use Python:

```sh
python - <<'PY'
from find_that_chat import search

results = search("session", by="words")
print(results.mode, results.note)
for hit in results:
    print(hit.title, hit.resume_command)
PY
```

Turn on search by meaning with a one-time **145 MB** download:

```sh
find-that-chat download-model
```

The first scan for search by meaning can take an hour or more if you have a lot of chats. Exact-word search works while it runs, and you can stop and continue later.

It asks first; `--yes` skips the question. You can also choose **Turn on search by meaning** on the page, with Cancel and Resume. From Python, call `download_model()` explicitly. Powered by [HobbyLM-Embed (140M)](https://huggingface.co/harims95/hobbylm-embed-140m).

The page scans chats modified in the last 30 days. **Add older chats** remembers your choice for all three interfaces. Newest chats are indexed first. Meaning updates get about 20 seconds per terminal or Python search, then search uses what is ready. Auto keeps exact words fresh and available until meaning covers at least 95% of the selected chats. At the storage limit, it compares meaning with exact-word coverage instead. Its note shows readiness and how to finish: search again, call `refresh()` in Python, or leave the page running. Saved work continues on the next call, including partway through a large file.

The two indexes share a real 500 MB disk limit, including temporary SQLite files. Space is reserved for rollback journals. When full, older indexed chats are removed first to make room for new ones. If storage or disk space runs out, saved matches remain searchable and the remaining scan pauses; it does not retry the same blocked work on every search. Source chats are never changed.

Tested on **macOS**. **Linux is untested.** Windows is unsupported because file locking uses `fcntl` and gives a clear error.

## What stays on your laptop

The tool reads `~/.claude/projects/` and `$CODEX_HOME/sessions/` (default `~/.codex/sessions/`). Private indexes live in `~/.find-that-chat/`; model files live in `~/.cache/find-that-chat/model-v1/`. Fonts and page assets are local. There is no telemetry. Only an explicit model download can use the network in the Python API. The web page and terminal block outbound networking except during that download.

The API leaves your environment, umask, networking, signals and logging alone. **Chat text returned by `search()` goes wherever the caller's own code sends it.** Common secret formats are masked; the masker cannot recognize every possible secret. Resume commands are quoted and displayed, never executed by this tool.

## Use the model in your own app

This complete example uses the same local model without indexing chats:

```sh
python - <<'PY'
from find_that_chat import download_model, embed

download_model()  # Explicit download; reuses verified local files afterwards.
questions = embed(["How can I recover my account?"], kind="query")
passages = embed(["Reset your password from account settings."], kind="passage")
print(questions.dtype, questions.shape)  # float32, (1, 512)
print(questions @ passages.T)  # similarity, not confidence
PY
```

The full model checksum is verified once per process. Size, modification time and inode are checked on later calls; changed or replaced files are verified again.

## Limits

Only saved local Claude Code and Codex files are supported; either app alone works. Website/app chats and deleted files cannot be found. First-time meaning indexing can take a while. Text uses `query: ` / `passage: ` prefixes, 512-token truncation and normalized vectors. The model, masking and ranking are unchanged. Resume needs the relevant CLI installed; a missing project folder omits `cd` from its command.

While the page or another writer is updating an index, searches read saved progress. A first scan may still have no saved matches. Free disk space to resume a disk-space pause. A capacity pause is reconsidered when sources change, the limit changes, or index space is reclaimed.

## Reference

`search(query, *, by="auto", limit=5, app=None, project=None, after=None, before=None, refresh=True, progress=None)` returns a list of frozen `SearchResult` dataclasses with `.mode` (`"words"` or `"meaning"`) and optional `.note`. With a saved model, `auto` refreshes words and spends the normal update budget on meaning while waiting for 95% complete coverage. At capacity, that threshold uses chats covered by words. Once qualified, auto stays on meaning as new chats arrive, separately for recent-only and older-inclusive history. Readiness is coverage, not confidence. `meaning` requires the model and searches whatever is embedded so far; `words` always uses exact words. `refresh=False` reads saved results only.

Each match has `title`, `app`, `project`, `date`, `asked`, `text`, `chat_id`, `file`, `line`, `resume_command` (or `None`), and `to_dict()`. Scores are not exposed as confidence. `app` is `"claude"` or `"codex"`; `project` matches a full path. Dates are inclusive `YYYY-MM-DD` result filters and never shrink the index.

`refresh(*, by="auto", progress=None)` does the full update of the selected index. With `auto`, it finishes both words and meaning until meaning qualifies. Both calls accept a callback receiving count-only progress dictionaries. Invalid inputs raise `ValueError`; operational failures raise `FindThatChatError` with the actual cause. Storage pauses return partial results and a note instead of failing the search. The API never calls `sys.exit()`.

`embed(texts, kind="query")` accepts an iterable of strings and returns normalized float32 vectors of shape `(len(texts), 512)`. Use `kind="passage"` for content to match. `download_model(progress=None)` explicitly downloads and verifies the model and returns its directory.

Inference batches use at most 1,024 padded tokens: at most two 512-token texts, or up to eight short texts. Existing saved vectors are reused.

Terminal filters and JSON output:

```sh
find-that-chat search "session" --by words --app codex --limit 10 --json
```

JSON stdout contains `mode` and `results`; notes and progress go to stderr. Other options are `--project "/path/with spaces"`, `--after 2026-01-01`, `--before 2026-12-31`, and `--no-refresh`.

For an existing uv project using a supported Python version:

```sh
uv add "find-that-chat @ git+https://github.com/fuellabs-ai/find-that-chat@v0.2.0"
```

For a one-off search:

```sh
uvx --from git+https://github.com/fuellabs-ai/find-that-chat@v0.2.0 find-that-chat search "question"
```

`--no-browser`, `--port`, `--index-only`, `--serve-only`, `--test`, `--help`, and `--version` remain available.

## Removing it

Remove the optional model and partial downloads:

```sh
find-that-chat remove-model
```

Stop the page before deleting the index. Deletion asks first and keeps source chats:

```sh
find-that-chat --delete-index
```

Then remove the package:

```sh
pip uninstall find-that-chat
```

[Report an issue](https://github.com/fuellabs-ai/find-that-chat/issues) using made-up chats only.

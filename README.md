# find-that-chat

Find the Claude Code or Codex conversation where you already fixed it. Read the original messages, resume that session or save a Markdown transcript.

## Install and use

Requires [uv](https://docs.astral.sh/uv/getting-started/installation/) and Git. Tested on macOS. Linux is untested; Windows is unsupported.

```sh
uv tool install --python 3.12 "git+https://github.com/fuellabs-ai/find-that-chat@v0.3.0"
```

Open the app. Running it again opens the existing app:

```sh
ftc
```

If uv’s tool directory is not on your shell’s PATH yet, open the app with `uv tool run --from find-that-chat ftc`. The same prefix works for the commands below.

Search from your terminal:

```sh
ftc "why were people logged out"
```

For Python, install into your Python environment as well:

```sh
pip install "find-that-chat @ git+https://github.com/fuellabs-ai/find-that-chat@v0.3.0"
```

```sh
python - <<'PY'
from find_that_chat import search

for hit in search("session expired"):
    print(hit.title, hit.resume_command)
PY
```

The old `find-that-chat` command works identically. Open a result to read one conversation. The folder name and app in the header identify its source.

- **Copy resume command** copies a command for Claude Code or Codex. Paste it in Terminal and press Enter to resume. The command changes to the project folder when available. The reader indicates when only the parent session can be resumed.
- **Download .md** saves the selected chat’s indexed messages, including earlier and later pages. Review the text for private details, then attach the file or paste its contents into a new chat for context. This file omits anything skipped during indexing, including successful tool output.

## Search by meaning

Exact-word search needs no model. Download the optional 145 MB model explicitly:

```sh
ftc download-model
```

The first scan for search by meaning can take an hour or more if you have a lot of chats. Exact-word search works while it runs, and you can stop and continue later.

Finish the scan with progress (Ctrl+C stops safely):

```sh
ftc scan
```

Or request a low-priority background scan. It survives closing the terminal and exits when finished; it installs no service:

```sh
ftc scan --background
ftc scan --status
ftc scan --stop
```

Searches answer from saved progress. After the first word index, they spend about one second adding new or changed chats to exact-word search. They never start a meaning scan. Auto uses words until at least 95% of selected chats are completely embedded, then remembers that choice so new arrivals do not toggle modes. At the storage limit it compares with word-covered chats. Use `ftc scan` again to add new chats to meaning search, or `refresh()` for a full Python update.

## Privacy

Local chat files are read-only. The app binds to `127.0.0.1` with Host, Origin and session-token checks. No telemetry or chat uploads. After installation, only explicit model downloads contact a model host. The website's labelled, made-up sample uses our server; installed search runs on your laptop.

The index is in `~/.find-that-chat/`; the model is in `~/.cache/find-that-chat/model-v1/`. Common secret formats are masked before indexing. Masking cannot recognize every secret; review text before sharing it. Python results go wherever your own code sends them.

## Limits

Saved Claude Code and Codex chats only, initially the last 30 days. Add older chats in Settings. Normal website/app conversations and deleted chats are unavailable. Results are possible matches, not generated answers. HobbyLM-Embed is built for English.

The two indexes share a real 500 MB limit, including temporary database files. Newest chats are indexed first; oldest indexed chats leave first when room is needed. Storage or disk-space stops keep saved search working. Sources are never deleted. Inference batches have at most 1,024 padded tokens: two full-length texts, or more short texts, up to eight.

## Reference

`ftc "question"` is shorthand for `ftc search "question"`. Exact reserved first arguments (`search`, `scan`, `download-model`, `remove-model`) are subcommands. A quoted question such as `"scan the old session issue"` is a question. For a question that is exactly a reserved word, use:

```sh
ftc search -- scan
```

`search` supports `--by auto|words|meaning`, `--limit`, `--app claude|codex`, `--project`, inclusive `--after`/`--before` dates, `--json` and `--no-refresh`. Filters change results, not the selected source history. A short stderr line names the actual search mode. Explicit meaning searches whatever vectors are saved.

App options: `--no-browser`, `--port`, `--serve-only`, `--index-only`, `--test`, `--version`, `--delete-index`. Settings includes appearance, older chats, scan controls, removal and links to the optional comparison test and how-it-works example.

Python: `search(query, *, by="auto", limit=5, app=None, project=None, after=None, before=None, refresh=True, progress=None)` returns a list with `.mode` and `.note`. Each frozen result has `title`, `app`, `project`, `date`, `asked`, `text`, `chat_id`, `file`, `line`, `resume_command`, and `to_dict()`. `refresh=False` only reads saved progress. `refresh(by="auto", progress=None)` finishes selected indexes; another writer returns a skipped note. `download_model(progress=None)` is the only network operation. `embed(texts, kind="query")` returns normalized float32 `(n, 512)` vectors; kind is `query` or `passage`. Invalid input raises `ValueError`; local setup failures raise `FindThatChatError`. Progress callbacks contain counts, never chat text.

`download-model --yes` skips the download question without starting a scan. `--scan` explicitly starts one afterwards. Interactive download asks separately before background work. Scan status, counts and a private count-only log are saved in the index directory. A crashed scan can be resumed with `ftc scan`.

To install a later release, use its tag in the install command with `--reinstall`. To reinstall this version:

```sh
uv tool install --reinstall --python 3.12 "git+https://github.com/fuellabs-ai/find-that-chat@v0.3.0"
```

Remove the model and index separately (index deletion asks first):

```sh
ftc remove-model
ftc --delete-index
```

Uninstall the command; your original chats, index and model are kept:

```sh
uv tool uninstall find-that-chat
```

If you also installed the Python package:

```sh
pip uninstall find-that-chat
```

[Model card](https://huggingface.co/harims95/hobbylm-embed-140m) · [Code](https://github.com/fuellabs-ai/find-that-chat) · [Model docs](https://fuellabs.in/docs/embed)

## Website and development

The product website is in `website/`. It includes the same workspace assets as the installed app and a fictional sample corpus. Private chat data, model weights, indexes and internal reports are excluded from this repository.

Tests use disposable HOME and CODEX_HOME directories and fictional chats. Set `FTC_TEST_MODEL_DIR` to a verified local copy of the model files to run the real-model checks. Browser checks use `FTC_PLAYWRIGHT` and `FTC_CHROMIUM` to locate Playwright and Chromium.

The public demo can be served with `python3 website/serve.py --host example.com` behind an HTTPS reverse proxy. It binds to loopback and forwards only validated search questions to an existing local embedding service. It has no private-chat search routes. Set `--upstream` to that local embedding endpoint.

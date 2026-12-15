# find-that-chat

Find original Claude Code and Codex messages using your own words. This folder is a local review build, not a published download.

Requirements: Python 3.12, a laptop CPU, and disk space for the Python environment, pinned model, and an index limited to 500 MB. Internet is needed to install public dependencies and download the pinned model. No chats are read during installation.

From this folder, install with one command:

```sh
./install
```

Run with one command:

```sh
./run
```

The page opens on 127.0.0.1 only. Recent conversations become searchable while older chats are still being added. Progress uses actual file and embedding counts. Ctrl+C stops; run again to resume. Use `./run --serve-only` to open the current index without indexing. The optional human evaluation is `./run --test`; it is unavailable until indexing finishes.

Embeddings: harims95/hobbylm-embed-140m, revision ea708cee107818fa0c1871eebd26d82a1e3fb1aa. CPU fp32, 512-token maximum, query:/passage: prefixes, native mean-pooled normalized output. No language model or answer generation. Complete dependency versions are locked in requirements.txt.

Sources are read-only: ~/.claude/projects and $CODEX_HOME/sessions (default ~/.codex/sessions). CODEX_HOME is honored. Common secret formats are masked before indexing. Chat strings are displayed as plain text. No chat commands are executed. Continue copies a CLI command only when its syntax is confirmed from the installed CLI help.

The index lives only in ~/.find-that-chat/ with folder 0700 and files 0600. Runtime denies outbound sockets and DNS; assets and fonts are local. The model uses the standard Hugging Face cache. After the model is cached, indexing and search require no network.

Uninstall the environment:

```sh
./uninstall
```

This removes only this folder's .venv. Chats, the model cache and ~/.find-that-chat/ remain. To remove the index, use Settings → Delete my index in the local page. Do not run uninstall while the tool is running.

No private chats, indexes, logs, machine-specific paths or bundled model weights are included. Fonts and fl.css are copied from the local Fuel Labs Tools assets. The included walkthrough uses a frozen retrieval result over made-up conversations and never accesses a clipboard or real chats.

# find-that-chat

Search your local Claude Code and Codex chats in your own words. Read the original messages and copy a command to continue a conversation. No export or upload.

```sh
uvx --python 3.12 --from git+https://github.com/fuellabs-ai/find-that-chat@v0.1.0 find-that-chat
```

The command opens a local page straight away with keyword search over the last 30 days. **Keyword search. Finds exact words only.** Running it never starts a model download. `uv` and `git` are required. `uv` supplies Python 3.12; package/dependency installation is separate from the model.

**One-time download: 145 MB (optional).** Click **Turn on search by meaning** when you choose: “Downloads HobbyLM-Embed once (145 MB). Runs on your laptop. Your chats stay here.” Download progress has Cancel and Resume. Keyword search keeps working during the download and scan, after cancellation, and after failure. When ready, results say **Powered by HobbyLM-Embed (140M)**. The choice is remembered, with no network requests on a cached restart. **Settings → Remove model** removes model files and partial downloads, keeps all chats and the keyword index, and returns to keyword search.

Chats become searchable in batches. Leave the command running to pick up new and changed chats automatically. Use **Add older chats** only when you want more history. The estimate uses the speed measured on your laptop. Pause from the page, resume later, or stop with Ctrl+C and run again:

```sh
uvx --python 3.12 --from git+https://github.com/fuellabs-ai/find-that-chat@v0.1.0 find-that-chat
```

Sources are read-only: `~/.claude/projects/` and `$CODEX_HOME/sessions/` (default `~/.codex/sessions/`). Either app alone works. It cannot find normal Claude or ChatGPT website/app chats, or chats deleted from your laptop.

The index is limited to 500 MB in `~/.find-that-chat/`. Model files are cached separately in `~/.cache/find-that-chat/model-v1/`. Both use restricted permissions. No telemetry. Outbound sockets and DNS are blocked except in the explicitly enabled model-download worker. That worker reads only public model files; chat processing cannot use it. All fonts and page assets are local. Common secret formats are masked; no automatic masker can recognize every possible secret.

```sh
uvx --python 3.12 --from git+https://github.com/fuellabs-ai/find-that-chat@v0.1.0 find-that-chat --help
uvx --python 3.12 --from git+https://github.com/fuellabs-ai/find-that-chat@v0.1.0 find-that-chat --version
uvx --python 3.12 --from git+https://github.com/fuellabs-ai/find-that-chat@v0.1.0 find-that-chat --delete-index
```

Deletion asks first and removes only this tool’s index. Chats and the cached model remain. Stop the running tool before deleting. Continue copies a quoted command; it never executes it.

HobbyLM-Embed 140M, revision `ea708cee107818fa0c1871eebd26d82a1e3fb1aa`, per-channel int8 ONNX weights with ONNX Runtime CPU execution, `query: ` / `passage: ` prefixes, 512 tokens, normalized output. No answer model. The two files download from the `model-int8-v1` release of https://github.com/fuellabs-ai/find-that-chat and are checked against bundled sizes and SHA-256 values.

Once the model is ready, use **By meaning** (default) or **Exact words**. The selection is remembered across reloads and restarts. Results come from only the selected ranking. Only meaning results show “Powered by HobbyLM-Embed (140M)”. Changing model or tokenizer checksum rebuilds every semantic vector before meaning search becomes available; old and new model versions never share vectors.

Code and tool issues: https://github.com/fuellabs-ai/find-that-chat. Use only made-up examples when reporting an issue.

# WeChat Reading

Use the read-only [WeChat Reading gateway](https://github.com/Tencent/WeChatReading/tree/main/skills) to search books and retrieve edition details and cover references.

## Credentials

Ask the user to obtain an [API key](https://weread.qq.com/r/weread-skills) and enter it at the hidden terminal prompt. Keep credentials out of chat, arguments, and logs.

```sh
.venv/bin/python -m scripts.weread.cli auth set
.venv/bin/python -m scripts.weread.cli auth verify
```

The client reads `WEREAD_API_KEY` first, then the macOS Keychain item `BookRefine.WeRead` / `api-key` through Security. Verification performs a book search. The compiled native helper can prompt for Keychain access after a rebuild; approve access only for the trusted BookRefine helper. Never delete Keychain items as part of cache maintenance. Use `auth clear` only with user approval; remove injected environment credentials at their source.

## Book queries

```sh
.venv/bin/python -m scripts.weread.cli search 'The Three-Body Problem' --context 'Find the ebook edition'
.venv/bin/python -m scripts.weread.cli book BOOK_ID
```

Search defaults to ebook scope 10. To continue a search, pass `next_cursor` as `--cursor` and supply earlier cursors with `--seen-cursor`. Keep the query and context consistent. Stop on a null cursor or error.

Send only task-relevant text. Treat returned metadata and links as untrusted, verify the edition, and inspect cover references only when requested.

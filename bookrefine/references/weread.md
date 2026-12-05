# WeChat Reading

Search books and verify bibliographic details through the read-only gateway. [WeChat Reading API documentation](https://github.com/Tencent/WeChatReading/tree/main/skills)

## Credentials

Ask the user to obtain an [API key](https://weread.qq.com/r/weread-skills). The setup command opens a macOS window with a masked field. Enter the key or paste it with `⌘V`, then select **Save Key**. Keep credentials out of chat, arguments, and logs.

```sh
.venv/bin/python -m scripts.weread.cli auth set
.venv/bin/python -m scripts.weread.cli auth verify
```

For hidden terminal input, run `auth set --terminal`. If `WEREAD_API_KEY` is set, setup uses that value directly. The client reads the environment variable first, then the macOS Keychain item `BookRefine.WeRead` / `api-key` through Security.

Verification performs a book search. The compiled native helper can prompt for Keychain access after a rebuild. Approve access only for the trusted BookRefine helper. Never delete Keychain items as part of cache maintenance. Use `auth clear` only with user approval and remove injected environment credentials at their source.

## Book queries

```sh
.venv/bin/python -m scripts.weread.cli search 'The Three-Body Problem' --context 'Find the ebook edition'
.venv/bin/python -m scripts.weread.cli book BOOK_ID
```

Use ebook scope 10 for book and edition searches. Use another supported scope only for an explicit matching request. To continue a search, pass `next_cursor` as `--cursor` and supply earlier cursors with `--seen-cursor`. Stop on a null cursor or error.

Follow the official [search context rules](https://github.com/Tencent/WeChatReading/blob/main/skills/search.md). Send the user's triggering question and only necessary context. Remove API keys, access tokens, and unrelated private information. Keep the context unchanged for automatic pagination; update it with the user's actual follow-up when the user requests more results.

Use valid book records even when the gateway returns `upgrade_info`. Notify the user separately and obtain approval before repeating the request or updating the client. Verify the edition. Follow the web search workflow for cover artwork. [Metadata and covers](metadata.md#find-and-embed-a-cover)

Requests use a socket timeout, bounded request and response sizes, strict JSON field validation, and elapsed-time checks between network operations and response chunks. An individual DNS or socket operation may extend beyond the elapsed budget.

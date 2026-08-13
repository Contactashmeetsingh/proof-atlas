# Security and privacy

- Never commit `runtime/config/credentials.json`, `.env` files, API keys, access tokens, or browser profiles.
- Andy is designed to bind to `127.0.0.1` by default. Do not expose the local server directly to the public Internet.
- Uploaded papers, prompts, model outputs, session traces, memories, and reports are stored locally under the runtime directory. Treat that directory as research data.
- Use `runtime/config/credentials.json` only on the local machine after initialization. The repository intentionally contains no working API credentials.
- Mathematical output must be independently reviewed before publication or operational use.

If a credential is ever committed, revoke it at the provider first, then remove it from Git history.


# Hygge Support UI

React + TypeScript + Vite. One responsive customer support playground.

```bash
npm ci
npm run dev
```

Start the API with `.venv/bin/uvicorn app.main:app --reload` from the repository root. Vite proxies `/api` to localhost:8000. `npm run build` produces `dist/`, which FastAPI serves in production. Run `npm run lint` for static checks.

The main UI is `src/App.tsx`; its typed client is `src/chat-api.ts`. The old review queue screens have been deleted. API failures are displayed directly; the UI does not fabricate tool results or AI responses. See the root README for Azure setup, session rules and known gaps.

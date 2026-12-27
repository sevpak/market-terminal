# frontend

Vite + React + TypeScript SPA for Terminal. The design system is
documented in `../docs/frontend-design-notes.md`; charts are vendored Bklit
components in `src/charts/` (excluded from lint on purpose).

```bash
npm install
npm run dev      # Vite dev server on :5173, proxies /api/* to :8080
npm test         # vitest
npm run build    # outputs dist/, which app.py serves in production
```

Run `python app.py` (on :8080) alongside `npm run dev` for API data.

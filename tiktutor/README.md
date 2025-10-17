# Looped Frontend (Next.js)

This directory contains the Next.js application that powers the Looped upload studio and feed. It expects the Express backend to be available at `http://localhost:5001`.

## Setup

```bash
npm install
```

Create `.env.local`:

```env
NEXT_PUBLIC_SERVER_URL=http://localhost:5001
```

## Development

```bash
npm run dev
```

Visit `http://localhost:3000` for the landing page, `/upload` to generate new videos, and `/feed` to browse the catalog returned by the backend.

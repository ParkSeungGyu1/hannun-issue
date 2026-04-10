# News Aggregator MVP

Fast, category-aware news collector for Korean and international sources.

## What it does

- Polls multiple sources concurrently
- Supports RSS, JSON, and HTML headline extraction
- Normalizes records into one schema
- Deduplicates repeated stories across outlets
- Stores results in SQLite
- Exposes a small FastAPI service for refresh, listing, and stats

## Quick start

1. Create a virtual environment.
2. Install dependencies:

```bash
pip install -r news_aggregator/requirements.txt
```

3. Start the API:

```bash
uvicorn news_aggregator.app.main:app --reload
```

Or run the single-file app:

```bash
python news_alerts_app.py
```

This single entrypoint includes:

- Telegram breaking-news alerts
- Keyword-based urgency scoring
- Korean category labels and article reclassification
- Country/region inference from article text
- Original text plus Korean translation view for foreign-language articles via Papago
- A built-in dashboard at `http://127.0.0.1:8000/`
- SQLite storage and scheduled source polling

Optional environment variables:

```bash
set TELEGRAM_BOT_TOKEN=your_bot_token
set TELEGRAM_CHAT_ID=your_chat_id
set PAPAGO_CLIENT_ID=your_papago_client_id
set PAPAGO_CLIENT_SECRET=your_papago_client_secret
set NEWS_PORT=8000
set NEWS_DB_PATH=C:\path\to\news_alerts.db
set NEWS_SOURCES_PATH=C:\path\to\sources.json
```

Papago credentials:

- Create an application in the Naver Cloud Platform console and issue a `Client ID` and `Client Secret` for Papago.
- The app uses Papago's text translation endpoint directly, so no custom translation URL is needed.

4. Open:

- `http://127.0.0.1:8000/docs`
- `http://127.0.0.1:8000/articles`
- `http://127.0.0.1:8000/stats`

## Main endpoints

- `GET /articles`
- `GET /stats`
- `GET /sources`
- `POST /refresh`

## Notes

- Default source list is in `news_aggregator/sources.example.json`.
- Poll intervals are per source, so urgent topics can be checked more often.
- This MVP favors fast headline ingestion. Full article extraction can be added later.

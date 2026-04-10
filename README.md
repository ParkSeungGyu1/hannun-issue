# hannun-issue

Personal news radar and content brief workflow for Korean and international issues.

## Apps

- `news_alerts_app.py`
  - FastAPI dashboard for article collection, issue candidates, alerts, and brief creation
- `content_brief_studio.py`
  - Prompt generator for turning saved briefs into platform-specific AI prompt packages

## Main features

- Korean and international article collection
- Category-aware issue candidate ranking
- Telegram alerts for breaking articles and issue candidates
- Brief creation from issue candidates or regular articles
- Separate content prompt studio for Instagram, blog, and YouTube Shorts workflows
- Local-first operation with SQLite storage

## Quick start

Install dependencies:

```bash
pip install -r news_aggregator/requirements.txt
```

Run the news radar:

```bash
python news_alerts_app.py
```

Run the content brief studio:

```bash
python content_brief_studio.py
```

## Local helper scripts

- `run_news_radar_local.bat`
- `run_content_studio_local.bat`
- `run_local_stack.bat`
- `backup_local_data.bat`
- `cleanup_local_backups.bat`

## Oracle deployment

Oracle Always Free deployment examples are in:

- `deploy/oracle/README.md`
- `deploy/oracle/news-radar.service`
- `deploy/oracle/content-studio.service`

## Notes

- Database files are intentionally excluded from Git.
- Local runtime artifacts such as `output/` and backups are excluded from Git.
- `local_env.example.bat` can be copied to `local_env.bat` for private local settings.

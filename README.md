# Today Page

Today Page puts your weather, calendar, news and tasks on one page in your browser. It runs on your own computer or home server. Weather and headlines work right away. Calendars and AI summaries are optional.

## Quick start

**On your own computer**, install Docker Desktop, paste one command and open the dashboard. You don't need to download the source code, edit files or get an API key.

**For access from your phone or tablet**, skip to [installing on a TrueNAS or Docker home server](#install-on-a-home-server).

### 1. Install Docker Desktop

[Download Docker Desktop](https://www.docker.com/products/docker-desktop/) for your computer. Install it, open it and wait for Docker to finish starting. Docker runs Today Page in the background.

### 2. Copy and run one command

- **Windows** — Open the Start menu, type **PowerShell** and open it.
- **Mac** — Press **Command + Space**, type **Terminal** and press **Return**.
- **Linux** — Open **Terminal**. If you already have Docker Engine running, you can use it directly.

Use the **Copy** button in the top right of the box below. Paste the command into the window you just opened and press **Enter**.

```sh
docker run -d --name today-page --restart unless-stopped -p 127.0.0.1:8787:8080 -v today-page-data:/app/data ghcr.io/arlesmauck/today-page:latest
```

Docker downloads Today Page the first time. When you see a long string of letters and numbers, you can close the command window. Leave Docker running.

### 3. Open your dashboard

**[Open Today Page at http://localhost:8787](http://localhost:8787)** on the same computer. Bookmark it for next time. You only need to run the install command once.

Look for **Your Morning Paper** in the browser tab. If you see a message about fetching data or the page doesn't open yet, wait a minute and reload. [Still stuck?](#troubleshooting)

## Make it yours

Denver is the starting location. To change it, scroll to the bottom of the dashboard and click the **⚙** button to open **Settings**.

1. Fill in **Your name** and **Location name**. The city name controls local news.
2. For the weather, find your city in [Google Maps](https://maps.google.com) and [right-click near the city center](https://support.google.com/maps/answer/18539?hl=en). Enter the first number under **Latitude** and the second under **Longitude**. Keep any minus signs.
3. Enter your **Timezone** using a name like `America/New_York`, `Europe/London` or `Asia/Tokyo`. [Find your time zone](https://en.wikipedia.org/wiki/List_of_tz_database_time_zones) if you're unsure.
4. Scroll down and click **Save**. The page reloads. Give the weather and headlines a moment to update.

For example, the settings for New York City are `New York, NY`, latitude `40.7128`, longitude `-74.0060` and timezone `America/New_York`.

That's all you need. You can also [add a calendar](#calendar-setup), [choose news sources](#news-feeds) or pick a theme under **Appearance**.

## Opening it again

For the computer setup above, keep Docker Desktop running and use your bookmark. After restarting your computer, open Docker Desktop if it didn't start automatically.

In Docker Desktop, select **Containers** and find **today-page**. Use **Stop** to pause it or **Start** to bring it back. Docker keeps your settings and tasks in a [volume](https://docs.docker.com/engine/storage/volumes/) called `today-page-data`. Keep that volume when updating.

## Troubleshooting

| What you see | What to do |
| --- | --- |
| “docker” isn't recognized or “command not found” | Finish installing Docker Desktop, then close and reopen PowerShell or Terminal. |
| “Cannot connect to the Docker daemon” | Open Docker Desktop and wait until it's running. Try the command again. |
| “The container name ... is already in use” | Find **today-page** in Docker Desktop → **Containers**. If it's stopped, click **Start**. Open your bookmark. |
| “Port is already allocated” | For a failed first install, delete the **failed** today-page container in Docker Desktop. In the install command, change `8787` to `8788` and run it again. Open [http://localhost:8788](http://localhost:8788). |
| Your city is shown but the weather is wrong | Check both coordinates in **Settings**, especially the minus sign on the longitude. Click **Save**. |
| The page works on your computer but not your phone | The computer setup [limits access to that computer](https://docs.docker.com/engine/network/port-publishing/). For access from other devices, use the home server instructions below. |

## Install on a home server

Choose this setup if you want to open Today Page on a phone, tablet or another computer while the server stays on.

> **Keep this on a trusted home network.** Today Page has no sign-in screen. Anyone who can reach the server on port `8787` can read your calendar and change your settings. Don't forward this port to the internet.

### TrueNAS SCALE

1. With Apps enabled, open **Apps → Discover**. Click the **⋮** menu and choose [**Install via YAML**](https://apps.truenas.com/managing-apps/installing-custom-apps/).
2. Name the app `todaypage`. Copy the entire [configuration below](#home-server-configuration) into **Custom Config**.
3. Click **Save** and wait for the app to show **Running**. Then [open the dashboard](#open-the-dashboard-on-your-home-network).

### Other servers with Docker Compose

Save the configuration below as `compose.yaml` in a new folder on the server. From that folder, run `docker compose up -d`.

### Home server configuration

```yaml
services:
  today-page:
    image: ghcr.io/arlesmauck/today-page:latest
    restart: unless-stopped
    ports:
      - "8787:8080"
    volumes:
      - today-page-data:/app/data

volumes:
  today-page-data:
```

### Open the dashboard on your home network

Connect your phone or tablet to your home Wi-Fi. In a browser, enter `http://YOUR-SERVER-IP:8787`, replacing `YOUR-SERVER-IP` with your server's address.

For example, if you open TrueNAS at `https://192.168.1.50`, open Today Page at `http://192.168.1.50:8787`. Bookmark the page and [set your name and location](#make-it-yours).

## Features

- **Weather** — current conditions, daily high, wind, and humidity via [Open-Meteo](https://open-meteo.com) (free, no API key, works anywhere in the world)
- **Calendar** — pulls from any iCal feed (Google Calendar, Apple Calendar, Outlook). Shows today, tomorrow, and the next 7 days
- **News** — headlines from configurable RSS feeds, organized into tabs by category. With an AI key configured, stories are curated, deduplicated, and summarized; a prose morning briefing opens the page (see [AI News Pipeline](#ai-news-pipeline))
- **Calendar-aware news** — highlights up to three stories from your configured feeds for events today through the next seven days, including stories set aside by curation. When an event title has several keywords, at least two must match, including one in the headline. An explicit location or a related policy topic can also qualify a story. The section stays hidden when nothing qualifies. Matching runs locally and sends no calendar data to news or AI services.
- **Tasks** — a small to-do list for the day, persisted to disk, with automatic cleanup
- **Settings panel** — change your name, theme, location, calendars and news sources in the browser. Changes are saved in `data/settings.json`
- **Themes** — keep the original paper look or pick an illustrated scene (Daybreak, Windowsill, Lighthouse, Rooftops, Canyon) that changes from dawn to night with the sun at your location
- **Auto-refresh** — a background scheduler refetches everything on a configurable interval and rebuilds the page as static HTML; the browser reloads itself to pick it up
- **Self-hosted** — runs entirely in Docker on your own hardware. No cloud accounts, no subscriptions

The [design preview](./index.html) shows a sample page based on the [Calm Editorial sketch](./sketches/001-calm-editorial/). Use the [quick start](#quick-start) for live data.

## Calendar Setup

Find your calendar's iCal (`.ics`) link using the instructions below. Treat the link like a password. Anyone with the link may be able to read your events.

In Today Page, open **⚙ Settings → Calendars → + Add calendar**. Enter a name, paste the link into the second box and click **Save**. The link is hidden when you reopen Settings.

**Google Calendar**
1. Go to [calendar.google.com](https://calendar.google.com) → Settings (gear icon)
2. Click a calendar name in the left sidebar → "Integrate calendar"
3. Copy the **"Secret address in iCal format"** link

**Apple / iCloud Calendar**
1. Calendar app → right-click a calendar → Share Calendar
2. Enable "Public Calendar" and copy the link

**Outlook**
1. Calendar settings → "Publish a calendar" → copy the ICS link

Calendars can also be seeded via env vars — any variable ending in `_CALENDAR_URL` is picked up automatically:

```bash
PERSONAL_CALENDAR_URL=https://calendar.google.com/calendar/ical/.../basic.ics
WORK_CALENDAR_URL=https://calendar.google.com/calendar/ical/.../basic.ics
```

## News Feeds

Default feeds are included out of the box — BBC World, Ars Technica Technology, ScienceDaily, BBC Health, and NPR US — with Google News topic feeds merged in alongside for broader coverage. No configuration required.

Manage feeds and categories in the app: click the ⚙ gear at the bottom of the page. Adding, renaming, or removing a category updates the tabs and the feeds that fill them.

To override or add feeds via env vars instead, set these before first run (the settings panel then takes over):

```bash
NEWS_FEED_WORLD_URL=https://feeds.reuters.com/reuters/topNews
NEWS_FEED_TECH_URL=https://feeds.arstechnica.com/arstechnica/technology-lab
NEWS_FEED_LOCAL_URL=https://your-local-paper.com/rss
```

Any variable matching `NEWS_FEED_*_URL` is loaded; the label comes from the variable name (`NEWS_FEED_LOCAL_URL` → "Local"). Google News supplements can be disabled per category with `NEWS_GNEWS_WORLD=false` (etc.).

## Tasks

The page includes a small task list: type a task, check it off when done, click the pencil (or press Enter in the editor) to edit its text, and click the ✕ to delete it outright. Today's tasks are listed first; tasks from earlier in the week appear in a collapsed panel below.

Tasks clean themselves up — completed tasks disappear at the end of their day, and anything still unfinished is cleared at the end of its week (Monday-based). Everything lives in `data/tasks.json`.

## AI News Pipeline

With `AI_API_KEY` set (or a local Ollama model), the news goes through an editorial pipeline before it reaches the page. Without a key, the page falls back to raw RSS headlines and excerpts.

Summaries are powered by [litellm](https://github.com/BerriAI/litellm), so `AI_MODEL` accepts any litellm model string:

```bash
AI_MODEL=openrouter/google/gemini-2.5-flash-lite   # cheap, fast (openrouter.ai/keys)
AI_MODEL=claude-haiku-4-5-20251001                 # Anthropic direct
AI_MODEL=gpt-4o-mini                               # OpenAI direct
AI_MODEL=ollama/llama3.2                           # local; AI_API_BASE for remote hosts
```

**Curation** — the AI reviews every fetched story and keeps only what passes an editorial bar: real consequences, named sources, substance over noise. Clickbait, outrage bait, celebrity gossip, listicles, and speculation are set aside. Each category uses a quality gate: `relaxed` (default) shows the 2–4 best available stories even on a thin news day; `strict` shows only stories that fully pass, even if that means none. Gates are editable per category in the settings panel.

**Clustering** — when multiple outlets cover the same event, the stories are merged into one with a synthesized lede, so you read an event once, not six times.

**Summaries** — More detail uses substantial publisher text from the current RSS refresh when available, otherwise it fetches the article. Excerpt-only summaries are labeled and expire after an hour. Article summaries last up to seven days. A changed headline, excerpt, feed body, model or summary prompt invalidates the entry. Matching details are embedded at page build time.

**Local coverage** — Denver automatically uses Denverite and The Colorado Sun, with Google News filling gaps. Other locations use a Google News search for the configured location. Adding your own Local feeds replaces the automatic sources. Multiple feeds in one category take turns filling the candidate list. Thin Google News redirects keep a source link.

**Reading controls** — expand a source count to open individual publishers on a clustered story. Headlines only keeps linked headlines and briefs visible, and saves the preference in this browser. Opening a numbered briefing reference temporarily returns to the detailed view.

**Morning briefing** — candidates rotate across categories. The default prompt ranks up to five stories by impact alone, even if all come from World. If selection fails, the briefing is omitted until the next refresh. Numbered references open the corresponding cards when the writer returns valid story numbers. Also worth reading shows the remaining stories. All cards stay in their categories. A briefing expires when the local day, candidate inputs, model or briefing prompts change.

**Optional preloading** — set `BRIEFING_PRELOAD=2` in the server environment to prepare the first two eligible briefing articles after each refresh. The default is 0. The maximum is 5. Cache misses can incur AI charges even if nobody opens the story. Preloading runs after publication and shares work with reader clicks.

**Background context** — after expanding a full-article summary, click Background to request a primer from the optional second model. The model receives the headline and article brief. The page distinguishes an exhausted call allowance from a failed request. Point `CONTEXT_MODEL` at something with built-in web search for best results, e.g. `openrouter/perplexity/sonar`:

```bash
CONTEXT_MODEL=openrouter/perplexity/sonar
CONTEXT_API_KEY=          # only if it differs from AI_API_KEY
```

The context cap in Settings applies to all readers combined, including on-demand clicks. Each full refresh resets the allowance. Set it to zero for unlimited calls. After the cap is reached, new summaries still work without background context.

**Refresh behavior** — weather, calendar and news load concurrently. Supplementary Google News feeds fill gaps after the primary feeds are deduplicated. Unchanged curation results can be reused for up to four refresh intervals or six hours, whichever is shorter. Simultaneous clicks on one article share a request. A truncated AI response gets one retry with twice the output allowance, which may increase provider charges. Background calls skip this retry to respect their call cap. Each AI request has a two-minute deadline including the truncation retry.

**Custom prompts** — every prompt in the pipeline (summary, context, curation, briefing, selection) can be edited in the settings panel and is persisted to `data/prompts.json`. Reset to the built-in defaults from the same panel.

## Configuration Reference

Most settings are managed in the ⚙ settings panel (`data/settings.json`) and are seeded from env vars as initial defaults. These are env-only and cannot be changed from the panel:

| Variable | Description | Default |
|----------|-------------|---------|
| `HOST` | Bind address | `0.0.0.0` |
| `PORT` | Internal port the app listens on | `8080` |
| `DATA_DIR` | Where settings, caches, and task data live | `/app/data` |
| `REFRESH_INTERVAL` | Seconds between refresh cycles | `3600` |
| `LOG_LEVEL` | Python log level | `INFO` |
| `AI_MODEL` | litellm model string for summaries/curation/briefing | `claude-haiku-4-5-20251001` |
| `AI_API_KEY` | API key for the model above (empty disables AI) | — |
| `AI_API_BASE` | Custom base URL (e.g. remote Ollama) | — |
| `CONTEXT_MODEL` | Second model for per-story background | — |
| `CONTEXT_API_KEY` | Key for the context model if it differs | falls back to `AI_API_KEY` |
| `CONTEXT_MAX_PER_REFRESH` | Cap on background-context LLM calls per cycle | `10` |
| `NEWS_CURATION_ENABLED` | Enable AI curation by default | `true` |
| `NEWS_QUALITY_{CATEGORY}` | Per-category gate: `strict` or `relaxed` | `relaxed` |
| `NEWS_GNEWS_{CATEGORY}` | Include Google News supplements: `true`/`false` | `true` |
| `MAX_ARTICLE_CHARS` | Article text sent to the summarizer | `8000` |
| `MAX_BRIEFING_CANDIDATES` | Stories considered for the morning briefing | `60` |

Seeded defaults (change them in the settings panel instead of `.env`): `LATITUDE`, `LONGITUDE`, `LOCATION_NAME`, `TIMEZONE`, `USER_NAME`, `PAGE_TITLE`, `THEME` (`paper`, `daybreak`, `windowsill`, `lighthouse`, `rooftops`, `canyon`), `NEWS_FEED_*_URL`, `*_CALENDAR_URL`, `STORIES_PER_CATEGORY`, `CLUSTER_THRESHOLD`.

## Using the repository's Docker Compose files

The [home server example](#install-on-a-home-server) above is self-contained. If you're working from a checkout of this repository, both included Compose files require a local `.env` file. For a fresh checkout, run the following in a terminal on macOS or Linux.

```sh
git clone https://github.com/arlesmauck/today-page.git
cd today-page
cp .env.example .env
```

- **Run the published image** — First edit [docker-compose.yml](docker-compose.yml). Replace `/mnt/tank/apps/today-page/data` with a folder on your server that user ID `1000` can write to. Keep `:/app/data` at the end. Run `docker compose pull` and then `docker compose up -d`. Repeat these two commands to update.
- **Build from source** — Run `docker compose -f docker-compose.dev.yml up --build`. This uses [docker-compose.dev.yml](docker-compose.dev.yml) and stores data in `./data`.

Both files publish port `8787` on the host's network interfaces. Run only one setup at a time. See [common commands](COMMANDS.md) for logs and shutdown instructions and the [Docker workflow](.github/workflows/docker.yml) for image publishing.

## API Endpoints

| Endpoint | Description |
|----------|-------------|
| `GET /` | The dashboard page |
| `GET /api/weather` | Cached weather JSON |
| `GET /api/calendar` | Cached calendar JSON |
| `GET /api/news` | Cached news JSON |
| `GET /api/tasks` | Persisted task list |
| `POST /api/tasks` | Create a task |
| `PATCH /api/tasks/{id}` | Update a task's text and/or completion state |
| `DELETE /api/tasks/{id}` | Delete a task |
| `GET /api/config/settings` | Effective settings (env defaults + `settings.json`) |
| `POST /api/config/settings` | Validate and save settings |
| `DELETE /api/config/settings` | Revert to env defaults |
| `GET /api/config/prompts` | Active and default AI prompts |
| `POST /api/config/prompts` | Save custom prompts |
| `DELETE /api/config/prompts` | Reset prompts to defaults |
| `GET /api/story/summarize` | On-demand AI summary (cache-first) |
| `GET /api/health` | Health check |
| `POST /api/weather/refresh` | Manually trigger a weather refresh |

## Tech Stack

- **Python** — FastAPI, httpx, icalendar, feedparser, Jinja2, litellm, trafilatura
- **Docker** — multi-stage build, non-root user, health check, amd64 + arm64 images
- **Weather** — [Open-Meteo](https://open-meteo.com) (free, no API key)
- **Calendar** — iCalendar / RFC 5545 standard
- **News** — RSS / Atom feeds via feedparser
- **AI** — any litellm-supported model (Anthropic, OpenAI, Gemini, Ollama, OpenRouter, …)

## Local Development (no Docker)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m src.main
```

This starts the scheduler and the web server together on port 8080. AI features activate when `AI_API_KEY` is set in the environment; without it the pipeline is skipped and RSS excerpts are shown.

Run the offline checks from the repository root with Python 3.11 or newer.

```bash
python scripts/test_review.py
python -m unittest scripts.test_calendar_news scripts.test_performance scripts.test_reliability scripts.test_themes
```

---

Built by [Arles Mauck](https://github.com/arlesmauck).

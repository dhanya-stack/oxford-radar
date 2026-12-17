# Oxford Radar — Headington Social & Event Planner

A free, zero-maintenance visual planner for Oxford events tailored to **Headington (`OX3`)**:
- **AI, Robotics, Electronics & Mechanical Engineering** lectures and meetups
- **Pottery, Craft & Library Adult Socials** (Headington, Botley, Blackbird Leys, East Oxford)
- **Free Art Shows & Museums** (Modern Art Oxford, Old Fire Station, OVADA, Ashmolean, Magdalen Rd)
- **2027 Annual Milestones** (Oxfordshire Artweeks, Oxford University Open Days, Oxford Open Doors, IF Oxford)

## How Daily Auto-Refresh Works (Free on GitHub Pages)
1. Every morning at **06:30 UTC**, GitHub Actions runs `scripts/fetch_events.py`.
2. It fetches live Oxford listings (JSON-LD & HTML), merges them with recurring library/seminar schedules and 2027 milestones in `data/anchors.json`, and updates:
   - `data/events.json` (powers the visual web dashboard)
   - `data/oxford-radar.ics` (subscribable calendar feed for Google / Apple Calendar)
   - `data/feed-health.json` (live per-source status)
3. GitHub Pages automatically redeploys the updated site for free.

## Publish Free on GitHub Pages (3 Minutes)
1. Create a **public** repository on GitHub (e.g. `oxford-radar`).
2. Push this folder to the `main` branch:
   ```bash
   git init
   git add .
   git commit -m "Initial Oxford Radar setup"
   git branch -M main
   git remote add origin https://github.com/dhanya-stack/oxford-radar.git
   git push -u origin main
   ```
3. In GitHub: **Settings → Pages → Build and deployment → Source: GitHub Actions**.
   - Also check **Settings → Actions → General → Workflow permissions** is set to **Read and write permissions** so the daily refresh can commit updated `data/events.json` files.
   - Your live URL will be `https://dhanya-stack.github.io/oxford-radar/`.
   - Subscribe your phone calendar to `https://dhanya-stack.github.io/oxford-radar/data/oxford-radar.ics`!

*(Optional: you can also connect the same GitHub repo to Netlify — `netlify.toml` is already included.)*

## Local Preview & Tests
```bash
python scripts/fetch_events.py
python -m unittest discover -s tests -v
python -m http.server 8000
```
Then open `http://localhost:8000`.

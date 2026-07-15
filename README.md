# Job Hunt Agent

Local internal dashboard for running a focused job search:

- store your resume / candidate memory
- track job leads and application status
- queue follow-ups
- keep a live pipeline from sourced to interview / offer

## Run

```bash
cd "/Users/manvinderarora/Documents/New project/project/job_agent"
python3 app.py
```

Then open:

```bash
http://127.0.0.1:8890
```

If you want the UI to read the same DB as the hourly importer:

```bash
cd "/Users/manvinderarora/Documents/New project/project/job_agent"
chmod +x run_server.sh
./run_server.sh
```

## Hourly automation

Install the local LaunchAgent:

```bash
cd "/Users/manvinderarora/Documents/New project/project/job_agent"
chmod +x install_launchagent.sh run_import.sh
./install_launchagent.sh
```

This runs the importer every hour and on login/load.

## Gmail watcher

The agent can also poll Gmail for recruiter replies and update job statuses automatically.

Fastest setup:

```bash
cd "/Users/manvinderarora/Documents/New project/project/job_agent"
chmod +x configure_gmail_watcher.sh
./configure_gmail_watcher.sh
```

That stores the Gmail app password in your macOS Keychain and reinstalls the hourly LaunchAgent.

Manual environment setup also works:

```bash
export JOB_AGENT_GMAIL_EMAIL="mani.arora03@gmail.com"
export JOB_AGENT_GMAIL_APP_PASSWORD="your-16-char-app-password"
```

Then run:

```bash
python3 app.py --sync-email
```

Or use the `Check inbox` button in the UI.

## What to put in first

1. paste your resume or a strong background summary into the profile section
2. set target roles, locations, and work modes
3. start adding leads from Twitter, Telegram, Discord, LinkedIn, company sites, and referrals

## Storage

The app stores its local data in:

```bash
data/job_agent.db
```

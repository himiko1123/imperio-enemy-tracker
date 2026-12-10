# IMPERIO Enemy IGN Tracker

A separate Discord bot for tracking enemy characters and their IGN changes.

## Commands

- `/enemy add` — anyone can add an enemy profile.
- `/enemy update` — anyone can update profile details or record a new current IGN. The previous IGN remains searchable.
- `/enemy search` — search current and previous IGNs.
- `/enemy profile` — view profile and IGN history.
- `/enemy list` — list active profiles, optionally filtered by guild.
- `/enemy remove` — officers only; archives a profile without deleting its history.

All command replies are ephemeral.

## Railway deployment

Set these Railway variables:

- `DISCORD_TOKEN`: token for this separate Discord application.
- `DISCORD_GUILD_ID`: your Discord server ID.
- `ADMIN_ROLE_IDS`: comma-separated officer role IDs. Discord Administrator / Manage Server members are also authorized to archive.
- `DB_PATH`: `/data/enemy_tracker.sqlite3`

Attach a Railway Volume mounted at `/data`. Keep this service's volume separate from the War Bot volume.

## GitHub

Upload the contents of this folder to the repository root. Do not upload a real `.env` file or bot token.

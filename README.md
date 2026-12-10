# IMPERIO Enemy IGN Tracker

A lightweight Discord bot for tracking enemy IGNs, guilds, and name changes.

## Commands

- `/enemy add ign guild` — add an enemy's current IGN and guild.
- `/enemy rename old_ign new_ign [guild]` — record a new current IGN while retaining old names.
- `/enemy search query` — search current and previous IGNs (private response).
- `/enemy profile ign` — show current IGN, guild, and known IGN history (public response).
- `/enemy list` — list recorded enemies (public response).

All members can use all commands.

## Global command registration and shared database

Commands are registered globally, so `/enemy` is available in every Discord server where the bot is invited. Global command updates can take some time to appear in Discord after the first deployment.

All servers use the same SQLite database on the Railway volume. Records added or renamed in one server are visible in every other server using this bot.

## Railway variables

- `DISCORD_TOKEN`: token for this Discord bot application.
- `DB_PATH`: `/data/enemy_tracker.sqlite3`

`DISCORD_GUILD_ID` is no longer needed and can be deleted from Railway Variables. `CHANNEL_ID` and `ADMIN_ROLE_IDS` are also not used.

Attach the dedicated Railway Volume mounted at `/data`. Do not share the War Bot's volume.

## GitHub

Upload the contents of this folder to the root of your repository. Do not upload a real `.env` file or your bot token.

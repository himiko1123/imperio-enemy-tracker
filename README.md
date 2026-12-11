# IMPERIO Enemy IGN Tracker

Global Discord bot with one shared SQLite database across all servers.

## Commands

- `/enemy add igns [guild]` — everyone can add one or multiple enemies. Separate names with commas or new lines; guild is optional and applies to all new entries.
- `/enemy rename old_ign new_ign [guild]` — everyone can record a name change. The old IGN stays in history. `old_ign` uses autocomplete.
- `/enemy search query` — everyone can search (private response).
- `/enemy profile ign` — everyone can view a public profile with guild and complete IGN history. IGN uses autocomplete.
- `/enemy list` — everyone can view the public list showing oldest/original IGN and current IGN, without guild.
- `/enemy delete ign` — only members with a configured server role can permanently delete a profile and all its IGN history. Requires confirmation. IGN uses autocomplete.

## Railway variables

Keep:
- `DISCORD_TOKEN`
- `DB_PATH=/data/enemy_tracker.sqlite3`

Add:
- `ADMIN_ROLE_IDS`: comma-separated Discord role IDs authorized to use `/enemy delete`.

For multiple servers, add the authorized role ID from each server, separated by commas. Role IDs are unique, so the bot checks for an exact role ID on the member using the command.

`DISCORD_GUILD_ID` is not used because commands are registered globally. `CHANNEL_ID` is not used.

Keep the existing dedicated Railway Volume mounted at `/data`. Do not delete or recreate it.

## Important

`/enemy delete` permanently removes the selected enemy and all historical IGNs from the shared database. The command asks for confirmation first.

## GitHub

Upload the contents of this folder to the root of the repository. Never upload a real `.env` file or bot token.

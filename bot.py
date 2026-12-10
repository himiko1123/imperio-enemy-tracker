import os
import sqlite3
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands

TOKEN = os.getenv("DISCORD_TOKEN")
GUILD_ID = int(os.getenv("DISCORD_GUILD_ID", "0") or 0)
DB_PATH = os.getenv("DB_PATH", "/data/enemy_tracker.sqlite3")


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def db_connect():
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db_connect() as db:
        # The extra columns keep this compatible with the earlier tracker database.
        db.execute("""
            CREATE TABLE IF NOT EXISTS enemies (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                current_ign TEXT NOT NULL COLLATE NOCASE UNIQUE,
                guild TEXT DEFAULT '',
                class_name TEXT DEFAULT '',
                level TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                active INTEGER NOT NULL DEFAULT 1,
                created_by TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_by TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS ign_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                enemy_id INTEGER NOT NULL,
                ign TEXT NOT NULL COLLATE NOCASE UNIQUE,
                added_by TEXT NOT NULL,
                added_at TEXT NOT NULL,
                FOREIGN KEY(enemy_id) REFERENCES enemies(id)
            )
        """)
        db.commit()


def find_enemy(db, ign):
    return db.execute("""
        SELECT DISTINCT e.*
        FROM enemies e
        LEFT JOIN ign_history h ON h.enemy_id = e.id
        WHERE e.current_ign = ? COLLATE NOCASE
           OR h.ign = ? COLLATE NOCASE
        ORDER BY e.active DESC
        LIMIT 1
    """, (ign, ign)).fetchone()


def history_for(db, enemy_id):
    return db.execute(
        "SELECT ign FROM ign_history WHERE enemy_id = ? ORDER BY id ASC",
        (enemy_id,)
    ).fetchall()


enemy_group = app_commands.Group(
    name="enemy",
    description="Store enemy IGNs, guilds, and name changes"
)


@enemy_group.command(name="add", description="Add an enemy's current IGN and guild")
@app_commands.describe(ign="Enemy's current in-game name", guild="Enemy's guild")
async def enemy_add(interaction: discord.Interaction, ign: str, guild: str):
    ign = ign.strip()
    guild = guild.strip()
    if not ign or not guild:
        return await interaction.response.send_message(
            "Please provide both an IGN and a guild.", ephemeral=True
        )

    user_id = str(interaction.user.id)
    now = timestamp()

    try:
        with db_connect() as db:
            existing = find_enemy(db, ign)
            if existing:
                return await interaction.response.send_message(
                    f"`{ign}` is already recorded under **{existing['current_ign']}** "
                    f"(Guild: {existing['guild'] or 'Unknown'}).",
                    ephemeral=True
                )

            cursor = db.execute("""
                INSERT INTO enemies
                    (current_ign, guild, created_by, created_at, updated_by, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (ign, guild, user_id, now, user_id, now))
            enemy_id = cursor.lastrowid
            db.execute("""
                INSERT INTO ign_history (enemy_id, ign, added_by, added_at)
                VALUES (?, ?, ?, ?)
            """, (enemy_id, ign, user_id, now))

        await interaction.response.send_message(
            f"Added **{ign}** (Guild: **{guild}**).", ephemeral=True
        )
    except sqlite3.IntegrityError:
        await interaction.response.send_message(
            "That IGN is already recorded. Search for it first.", ephemeral=True
        )


@enemy_group.command(name="rename", description="Record an enemy's new IGN and keep the old IGN")
@app_commands.describe(
    old_ign="Current or previous IGN to find the enemy record",
    new_ign="Enemy's new current IGN",
    guild="New guild name (optional; leave blank to keep the existing guild)"
)
async def enemy_rename(
    interaction: discord.Interaction,
    old_ign: str,
    new_ign: str,
    guild: str = ""
):
    old_ign = old_ign.strip()
    new_ign = new_ign.strip()
    guild = guild.strip()

    if not old_ign or not new_ign:
        return await interaction.response.send_message(
            "Please provide both the old and new IGN.", ephemeral=True
        )

    user_id = str(interaction.user.id)
    now = timestamp()

    with db_connect() as db:
        profile = find_enemy(db, old_ign)
        if not profile:
            return await interaction.response.send_message(
                f"No enemy record found for `{old_ign}`. Add the enemy first with `/enemy add`.",
                ephemeral=True
            )

        if new_ign.casefold() != profile["current_ign"].casefold():
            conflict = find_enemy(db, new_ign)
            if conflict and conflict["id"] != profile["id"]:
                return await interaction.response.send_message(
                    f"`{new_ign}` is already linked to another enemy record.",
                    ephemeral=True
                )

            try:
                db.execute("""
                    INSERT INTO ign_history (enemy_id, ign, added_by, added_at)
                    VALUES (?, ?, ?, ?)
                """, (profile["id"], new_ign, user_id, now))
            except sqlite3.IntegrityError:
                # If the name is already in this enemy's history, it can become current again.
                history_owner = db.execute(
                    "SELECT enemy_id FROM ign_history WHERE ign = ? COLLATE NOCASE",
                    (new_ign,)
                ).fetchone()
                if not history_owner or history_owner["enemy_id"] != profile["id"]:
                    return await interaction.response.send_message(
                        f"`{new_ign}` is already used in another enemy's history.",
                        ephemeral=True
                    )

            db.execute("""
                UPDATE enemies
                SET current_ign = ?, guild = ?, updated_by = ?, updated_at = ?
                WHERE id = ?
            """, (new_ign, guild or profile["guild"], user_id, now, profile["id"]))
        else:
            db.execute("""
                UPDATE enemies
                SET guild = ?, updated_by = ?, updated_at = ?
                WHERE id = ?
            """, (guild or profile["guild"], user_id, now, profile["id"]))

        current = db.execute(
            "SELECT current_ign, guild FROM enemies WHERE id = ?",
            (profile["id"],)
        ).fetchone()

    await interaction.response.send_message(
        f"Updated enemy record.\n"
        f"Current IGN: **{current['current_ign']}**\n"
        f"Guild: **{current['guild'] or 'Unknown'}**",
        ephemeral=True
    )


@enemy_group.command(name="search", description="Search enemy records by current or previous IGN")
@app_commands.describe(query="Full or partial IGN")
async def enemy_search(interaction: discord.Interaction, query: str):
    query = query.strip()
    if not query:
        return await interaction.response.send_message(
            "Enter an IGN to search for.", ephemeral=True
        )

    pattern = f"%{query}%"
    with db_connect() as db:
        rows = db.execute("""
            SELECT DISTINCT e.id, e.current_ign, e.guild
            FROM enemies e
            LEFT JOIN ign_history h ON h.enemy_id = e.id
            WHERE e.current_ign LIKE ? COLLATE NOCASE
               OR h.ign LIKE ? COLLATE NOCASE
            ORDER BY e.current_ign
            LIMIT 20
        """, (pattern, pattern)).fetchall()

    if not rows:
        return await interaction.response.send_message(
            "No matching enemy records found.", ephemeral=True
        )

    lines = [
        f"**{row['current_ign']}** — Guild: **{row['guild'] or 'Unknown'}**"
        for row in rows
    ]
    await interaction.response.send_message("\n".join(lines), ephemeral=True)


@enemy_group.command(name="profile", description="Show an enemy's current IGN, guild, and previous names")
@app_commands.describe(ign="Current or previous IGN")
async def enemy_profile(interaction: discord.Interaction, ign: str):
    with db_connect() as db:
        profile = find_enemy(db, ign.strip())
        if not profile:
            return await interaction.response.send_message(
                f"No enemy record found for `{ign}`.", ephemeral=True
            )
        history = history_for(db, profile["id"])

    names = [row["ign"] for row in history]
    # Remove duplicate spellings while preserving the order of the recorded history.
    seen = set()
    names = [name for name in names if not (name.casefold() in seen or seen.add(name.casefold()))]

    embed = discord.Embed(
        title=profile["current_ign"],
        color=discord.Color.blurple()
    )
    embed.add_field(name="Guild", value=profile["guild"] or "Unknown", inline=False)
    embed.add_field(name="Previous / known IGNs", value=" → ".join(names) or "None", inline=False)
    await interaction.response.send_message(embed=embed, ephemeral=False)


@enemy_group.command(name="list", description="List all recorded enemies")
async def enemy_list(interaction: discord.Interaction):
    with db_connect() as db:
        rows = db.execute("""
            SELECT current_ign, guild
            FROM enemies
            ORDER BY current_ign
            LIMIT 50
        """).fetchall()

    if not rows:
        return await interaction.response.send_message(
            "No enemy records yet. Use `/enemy add` to add the first one.",
            ephemeral=True
        )

    lines = [
        f"**{row['current_ign']}** — {row['guild'] or 'Unknown guild'}"
        for row in rows
    ]
    await interaction.response.send_message("\n".join(lines), ephemeral=False)


class EnemyTrackerBot(commands.Bot):
    async def setup_hook(self):
        init_db()
        self.tree.add_command(enemy_group)
        if GUILD_ID:
            guild = discord.Object(id=GUILD_ID)
            # Copy globally registered commands into this specific guild before syncing.
            # This makes /enemy appear immediately in the configured Discord server.
            self.tree.copy_global_to(guild=guild)
            synced = await self.tree.sync(guild=guild)
            print(f"Synced {len(synced)} application command(s) to guild {GUILD_ID}")
        else:
            synced = await self.tree.sync()
            print(f"Synced {len(synced)} global application command(s)")


intents = discord.Intents.default()
bot = EnemyTrackerBot(command_prefix="!", intents=intents)


@bot.event
async def on_ready():
    print(f"Enemy IGN Tracker is online as {bot.user}")


if __name__ == "__main__":
    if not TOKEN:
        raise RuntimeError("DISCORD_TOKEN environment variable is missing")
    bot.run(TOKEN)

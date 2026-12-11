import os
import sqlite3
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands

TOKEN = os.getenv("DISCORD_TOKEN")
DB_PATH = os.getenv("DB_PATH", "/data/enemy_tracker.sqlite3")
ADMIN_ROLE_IDS = {
    int(value.strip())
    for value in os.getenv("ADMIN_ROLE_IDS", "").split(",")
    if value.strip().isdigit()
}


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def db_connect():
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db_connect() as db:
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


def has_admin_role(interaction: discord.Interaction) -> bool:
    if not isinstance(interaction.user, discord.Member):
        return False
    return any(role.id in ADMIN_ROLE_IDS for role in interaction.user.roles)


async def ign_autocomplete(
    interaction: discord.Interaction,
    current: str
) -> list[app_commands.Choice[str]]:
    query = f"%{current.strip()}%"
    with db_connect() as db:
        rows = db.execute("""
            SELECT DISTINCT h.ign, e.current_ign, e.guild
            FROM ign_history h
            JOIN enemies e ON e.id = h.enemy_id
            WHERE h.ign LIKE ? COLLATE NOCASE
               OR e.current_ign LIKE ? COLLATE NOCASE
            ORDER BY e.current_ign, h.id DESC
            LIMIT 25
        """, (query, query)).fetchall()

    choices = []
    seen = set()
    for row in rows:
        ign = row["ign"]
        key = ign.casefold()
        if key in seen:
            continue
        seen.add(key)
        suffix = f" → {row['current_ign']}" if ign.casefold() != row["current_ign"].casefold() else " (current)"
        label = f"{ign}{suffix}"
        choices.append(app_commands.Choice(name=label[:100], value=ign[:100]))
        if len(choices) >= 25:
            break
    return choices


enemy_group = app_commands.Group(
    name="enemy",
    description="Store enemy IGNs, guilds, and name changes"
)


@enemy_group.command(name="add", description="Add one or multiple enemy IGNs")
@app_commands.describe(
    igns="One or multiple IGNs, separated by commas or new lines",
    guild="Optional guild name for all entries"
)
async def enemy_add(
    interaction: discord.Interaction,
    igns: str,
    guild: str = ""
):
    # Accept comma-separated or newline-separated IGN entries.
    raw_names = igns.replace("\r", "\n").replace(",", "\n").split("\n")
    names = []
    seen_input = set()
    for item in raw_names:
        name = item.strip()
        if not name:
            continue
        key = name.casefold()
        if key not in seen_input:
            seen_input.add(key)
            names.append(name)

    if not names:
        return await interaction.response.send_message(
            "Please enter at least one IGN.", ephemeral=True
        )

    guild = guild.strip()
    user_id = str(interaction.user.id)
    now = timestamp()
    added = []
    skipped = []

    with db_connect() as db:
        for ign in names:
            existing = find_enemy(db, ign)
            if existing:
                skipped.append(f"{ign} (already linked to {existing['current_ign']})")
                continue

            try:
                cursor = db.execute("""
                    INSERT INTO enemies
                        (current_ign, guild, created_by, created_at, updated_by, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (ign, guild, user_id, now, user_id, now))
                db.execute("""
                    INSERT INTO ign_history (enemy_id, ign, added_by, added_at)
                    VALUES (?, ?, ?, ?)
                """, (cursor.lastrowid, ign, user_id, now))
                added.append(ign)
            except sqlite3.IntegrityError:
                skipped.append(f"{ign} (already exists)")

    response_lines = [f"**Added {len(added)} enemy record(s).**"]
    if added:
        response_lines.append("Added: " + ", ".join(f"`{name}`" for name in added))
    if skipped:
        response_lines.append(
            f"Skipped {len(skipped)} duplicate/existing name(s): "
            + ", ".join(f"`{item}`" for item in skipped)
        )
    if guild:
        response_lines.append(f"Guild applied to new entries: **{guild}**")

    await interaction.response.send_message("\n".join(response_lines), ephemeral=True)


@enemy_group.command(name="rename", description="Record an enemy's new IGN and keep the old IGN")
@app_commands.describe(
    old_ign="Select the current or previous IGN from suggestions",
    new_ign="Enemy's new current IGN",
    guild="New guild name (optional; leave blank to keep the existing guild)"
)
@app_commands.autocomplete(old_ign=ign_autocomplete)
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
            history_row = db.execute(
                "SELECT enemy_id FROM ign_history WHERE ign = ? COLLATE NOCASE",
                (new_ign,)
            ).fetchone()
            if history_row and history_row["enemy_id"] != profile["id"]:
                return await interaction.response.send_message(
                    f"`{new_ign}` is already used in another enemy's history.",
                    ephemeral=True
                )
            if not history_row:
                db.execute("""
                    INSERT INTO ign_history (enemy_id, ign, added_by, added_at)
                    VALUES (?, ?, ?, ?)
                """, (profile["id"], new_ign, user_id, now))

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
        f"Updated enemy record.\nCurrent IGN: **{current['current_ign']}**\n"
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
            SELECT DISTINCT e.current_ign, e.guild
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
    lines = [f"**{r['current_ign']}** — Guild: **{r['guild'] or 'Unknown'}**" for r in rows]
    await interaction.response.send_message("\n".join(lines), ephemeral=True)


@enemy_group.command(name="profile", description="Show an enemy's current IGN, guild, and previous names")
@app_commands.describe(ign="Current or previous IGN")
@app_commands.autocomplete(ign=ign_autocomplete)
async def enemy_profile(interaction: discord.Interaction, ign: str):
    with db_connect() as db:
        profile = find_enemy(db, ign.strip())
        if not profile:
            return await interaction.response.send_message(
                f"No enemy record found for `{ign}`.", ephemeral=True
            )
        history = db.execute(
            "SELECT ign FROM ign_history WHERE enemy_id = ? ORDER BY id ASC",
            (profile["id"],)
        ).fetchall()
    names = []
    seen = set()
    for row in history:
        key = row["ign"].casefold()
        if key not in seen:
            seen.add(key)
            names.append(row["ign"])
    embed = discord.Embed(title=profile["current_ign"], color=discord.Color.blurple())
    guild_name = profile["guild"]
    if not guild_name or guild_name.strip().casefold() == "none":
        guild_name = "Unknown"
    embed.add_field(name="Guild", value=guild_name, inline=False)
    embed.add_field(name="Complete IGN History", value=" → ".join(names) or "None", inline=False)
    await interaction.response.send_message(embed=embed, ephemeral=False)


@enemy_group.command(name="list", description="List all recorded enemies")
async def enemy_list(interaction: discord.Interaction):
    with db_connect() as db:
        rows = db.execute("""
            SELECT
                e.id,
                e.current_ign,
                (
                    SELECT h.ign
                    FROM ign_history h
                    WHERE h.enemy_id = e.id
                    ORDER BY h.id ASC
                    LIMIT 1
                ) AS oldest_ign
            FROM enemies e
            ORDER BY COALESCE(oldest_ign, e.current_ign) COLLATE NOCASE
            LIMIT 50
        """).fetchall()

    if not rows:
        return await interaction.response.send_message(
            "No enemy records yet. Use `/enemy add` to add the first one.",
            ephemeral=False
        )

    lines = []
    for row in rows:
        first_ign = row["oldest_ign"] or row["current_ign"]
        if first_ign.casefold() == row["current_ign"].casefold():
            name_display = f"**{row['current_ign']}**"
        else:
            name_display = f"**{row['current_ign']}** ({first_ign})"
        lines.append(name_display)

    await interaction.response.send_message("\n".join(lines), ephemeral=False)


class DeleteConfirmView(discord.ui.View):
    def __init__(self, requester_id: int, enemy_id: int, current_ign: str):
        super().__init__(timeout=60)
        self.requester_id = requester_id
        self.enemy_id = enemy_id
        self.current_ign = current_ign

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.requester_id:
            await interaction.response.send_message(
                "Only the person who started this deletion can confirm it.", ephemeral=True
            )
            return False
        if not has_admin_role(interaction):
            await interaction.response.send_message(
                "You no longer have the required admin role.", ephemeral=True
            )
            return False
        return True

    @discord.ui.button(label="Confirm delete", style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        with db_connect() as db:
            db.execute("DELETE FROM ign_history WHERE enemy_id = ?", (self.enemy_id,))
            result = db.execute("DELETE FROM enemies WHERE id = ?", (self.enemy_id,))
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(
            content=f"Deleted **{self.current_ign}** and its entire IGN history.",
            view=self
        )

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        for child in self.children:
            child.disabled = True
        await interaction.response.edit_message(
            content="Deletion cancelled.", view=self
        )


@enemy_group.command(name="delete", description="Role-restricted: permanently delete an enemy and all IGN history")
@app_commands.describe(ign="Select the current or previous IGN to delete")
@app_commands.autocomplete(ign=ign_autocomplete)
async def enemy_delete(interaction: discord.Interaction, ign: str):
    if not has_admin_role(interaction):
        return await interaction.response.send_message(
            "You don't have the required server role to delete enemy records.",
            ephemeral=True
        )
    with db_connect() as db:
        profile = find_enemy(db, ign.strip())
        if not profile:
            return await interaction.response.send_message(
                f"No enemy record found for `{ign}`.", ephemeral=True
            )
        history = db.execute(
            "SELECT ign FROM ign_history WHERE enemy_id = ? ORDER BY id ASC",
            (profile["id"],)
        ).fetchall()
    names = ", ".join(row["ign"] for row in history) or profile["current_ign"]
    view = DeleteConfirmView(interaction.user.id, profile["id"], profile["current_ign"])
    await interaction.response.send_message(
        f"**Permanently delete {profile['current_ign']}?**\n"
        f"Guild: {profile['guild'] or 'Unknown'}\n"
        f"IGN history: {names}\n\n"
        "This cannot be undone. Confirm below.",
        view=view,
        ephemeral=True
    )


class EnemyTrackerBot(commands.Bot):
    async def setup_hook(self):
        init_db()
        self.tree.add_command(enemy_group)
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

import os
import sqlite3
from datetime import datetime, timezone

import discord
from discord import app_commands
from discord.ext import commands

TOKEN = os.getenv("DISCORD_TOKEN")
GUILD_ID = int(os.getenv("DISCORD_GUILD_ID", "0") or 0)
DB_PATH = os.getenv("DB_PATH", "/data/enemy_tracker.sqlite3")
ADMIN_ROLE_IDS = {
    int(x.strip()) for x in os.getenv("ADMIN_ROLE_IDS", "").split(",")
    if x.strip().isdigit()
}

def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def connect():
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with connect() as db:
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
        # Preserve compatibility if an earlier database schema is reused.
        db.commit()

def officer(interaction: discord.Interaction) -> bool:
    member = interaction.user
    if not isinstance(member, discord.Member):
        return False
    if member.guild_permissions.administrator or member.guild_permissions.manage_guild:
        return True
    return any(role.id in ADMIN_ROLE_IDS for role in member.roles)

def get_enemy_by_any_ign(db, query):
    return db.execute("""
        SELECT e.* FROM enemies e
        LEFT JOIN ign_history h ON h.enemy_id=e.id
        WHERE e.current_ign=? COLLATE NOCASE OR h.ign=? COLLATE NOCASE
        ORDER BY e.active DESC LIMIT 1
    """, (query, query)).fetchone()

class EnemyGroup(app_commands.Group):
    def __init__(self):
        super().__init__(name="enemy", description="Track enemy characters and IGN changes")

enemy = EnemyGroup()

@enemy.command(name="add", description="Add an enemy profile")
@app_commands.describe(ign="Current in-game name", guild="Guild name", class_name="Character class", level="Character level", notes="Additional notes")
async def enemy_add(interaction: discord.Interaction, ign: str, guild: str = "", class_name: str = "", level: str = "", notes: str = ""):
    ign = ign.strip()
    if not ign:
        return await interaction.response.send_message("IGN cannot be empty.", ephemeral=True)
    timestamp = now()
    user_id = str(interaction.user.id)
    try:
        with connect() as db:
            existing = get_enemy_by_any_ign(db, ign)
            if existing:
                return await interaction.response.send_message(
                    f"`{ign}` is already linked to profile **{existing['current_ign']}**. Use `/enemy update` if this is the same enemy.",
                    ephemeral=True
                )
            cur = db.execute("""
                INSERT INTO enemies (current_ign,guild,class_name,level,notes,created_by,created_at,updated_by,updated_at)
                VALUES (?,?,?,?,?,?,?,?,?)
            """, (ign, guild, class_name, level, notes, user_id, timestamp, user_id, timestamp))
            enemy_id = cur.lastrowid
            db.execute("INSERT INTO ign_history (enemy_id,ign,added_by,added_at) VALUES (?,?,?,?)",
                       (enemy_id, ign, user_id, timestamp))
        await interaction.response.send_message(f"Added enemy profile for **{ign}**.", ephemeral=True)
    except sqlite3.IntegrityError:
        await interaction.response.send_message("That IGN is already recorded. Search for it before adding another profile.", ephemeral=True)

@enemy.command(name="update", description="Update an enemy profile or record an IGN change")
@app_commands.describe(old_ign="Current or previous IGN used to find the profile", new_ign="New current IGN (leave blank if unchanged)", guild="Updated guild", class_name="Updated class", level="Updated level", notes="Updated notes")
async def enemy_update(interaction: discord.Interaction, old_ign: str, new_ign: str = "", guild: str = "", class_name: str = "", level: str = "", notes: str = ""):
    old_ign = old_ign.strip()
    new_ign = new_ign.strip()
    user_id = str(interaction.user.id)
    timestamp = now()
    with connect() as db:
        profile = get_enemy_by_any_ign(db, old_ign)
        if not profile:
            return await interaction.response.send_message(f"No profile found for `{old_ign}`.", ephemeral=True)
        if new_ign and new_ign.casefold() != profile["current_ign"].casefold():
            conflict = get_enemy_by_any_ign(db, new_ign)
            if conflict and conflict["id"] != profile["id"]:
                return await interaction.response.send_message(f"`{new_ign}` is already linked to another profile.", ephemeral=True)
            try:
                db.execute("INSERT INTO ign_history (enemy_id,ign,added_by,added_at) VALUES (?,?,?,?)",
                           (profile["id"], new_ign, user_id, timestamp))
                db.execute("UPDATE enemies SET current_ign=? WHERE id=?", (new_ign, profile["id"]))
            except sqlite3.IntegrityError:
                return await interaction.response.send_message(f"`{new_ign}` is already in IGN history.", ephemeral=True)
        db.execute("""
            UPDATE enemies SET guild=?, class_name=?, level=?, notes=?, updated_by=?, updated_at=?
            WHERE id=?
        """, (guild or profile["guild"], class_name or profile["class_name"],
              level or profile["level"], notes or profile["notes"], user_id, timestamp, profile["id"]))
        final = db.execute("SELECT current_ign FROM enemies WHERE id=?", (profile["id"],)).fetchone()["current_ign"]
    await interaction.response.send_message(f"Updated profile: **{final}**.", ephemeral=True)

@enemy.command(name="search", description="Search current and previous enemy IGNs")
@app_commands.describe(query="Full or partial IGN")
async def enemy_search(interaction: discord.Interaction, query: str):
    term = f"%{query.strip()}%"
    with connect() as db:
        rows = db.execute("""
            SELECT DISTINCT e.id,e.current_ign,e.guild,e.class_name,e.level,e.active
            FROM enemies e LEFT JOIN ign_history h ON h.enemy_id=e.id
            WHERE e.current_ign LIKE ? COLLATE NOCASE OR h.ign LIKE ? COLLATE NOCASE
            ORDER BY e.active DESC,e.current_ign LIMIT 15
        """, (term, term)).fetchall()
    if not rows:
        return await interaction.response.send_message("No matching enemy profiles found.", ephemeral=True)
    lines = []
    for row in rows:
        status = "" if row["active"] else " (archived)"
        detail = " | ".join(x for x in [row["guild"], row["class_name"], f"Lv. {row['level']}" if row["level"] else ""] if x)
        lines.append(f"**{row['current_ign']}**{status}" + (f"\n{detail}" if detail else ""))
    await interaction.response.send_message("\n\n".join(lines), ephemeral=True)

@enemy.command(name="profile", description="View an enemy profile and all known previous IGNs")
@app_commands.describe(ign="Current or previous IGN")
async def enemy_profile(interaction: discord.Interaction, ign: str):
    with connect() as db:
        profile = get_enemy_by_any_ign(db, ign.strip())
        if not profile:
            return await interaction.response.send_message(f"No profile found for `{ign}`.", ephemeral=True)
        history = db.execute("SELECT ign FROM ign_history WHERE enemy_id=? ORDER BY id DESC", (profile["id"],)).fetchall()
    embed = discord.Embed(title=profile["current_ign"], color=discord.Color.blurple())
    embed.add_field(name="Guild", value=profile["guild"] or "—", inline=True)
    embed.add_field(name="Class", value=profile["class_name"] or "—", inline=True)
    embed.add_field(name="Level", value=profile["level"] or "—", inline=True)
    embed.add_field(name="Notes", value=profile["notes"] or "—", inline=False)
    embed.add_field(name="IGN history", value=", ".join(r["ign"] for r in history) or "—", inline=False)
    embed.set_footer(text="Archived profile" if not profile["active"] else "Active profile")
    await interaction.response.send_message(embed=embed, ephemeral=True)

@enemy.command(name="list", description="List tracked enemy profiles")
@app_commands.describe(guild="Optional guild filter")
async def enemy_list(interaction: discord.Interaction, guild: str = ""):
    with connect() as db:
        if guild:
            rows = db.execute("SELECT current_ign,guild,class_name,level FROM enemies WHERE active=1 AND guild LIKE ? COLLATE NOCASE ORDER BY current_ign LIMIT 30", (f"%{guild}%",)).fetchall()
        else:
            rows = db.execute("SELECT current_ign,guild,class_name,level FROM enemies WHERE active=1 ORDER BY current_ign LIMIT 30").fetchall()
    if not rows:
        return await interaction.response.send_message("No active enemy profiles found.", ephemeral=True)
    lines = [f"**{r['current_ign']}**" + (f" — {r['guild']}" if r["guild"] else "") +
             (f" | {r['class_name']}" if r["class_name"] else "") +
             (f" | Lv. {r['level']}" if r["level"] else "") for r in rows]
    await interaction.response.send_message("\n".join(lines), ephemeral=True)

@enemy.command(name="remove", description="Officer-only: archive an enemy profile")
@app_commands.describe(ign="Current or previous IGN to archive")
async def enemy_remove(interaction: discord.Interaction, ign: str):
    if not officer(interaction):
        return await interaction.response.send_message("Only officers can archive enemy profiles.", ephemeral=True)
    with connect() as db:
        profile = get_enemy_by_any_ign(db, ign.strip())
        if not profile:
            return await interaction.response.send_message(f"No profile found for `{ign}`.", ephemeral=True)
        db.execute("UPDATE enemies SET active=0,updated_by=?,updated_at=? WHERE id=?",
                   (str(interaction.user.id), now(), profile["id"]))
    await interaction.response.send_message(f"Archived **{profile['current_ign']}**. IGN history has been retained.", ephemeral=True)

class EnemyTracker(commands.Bot):
    async def setup_hook(self):
        init_db()
        self.tree.add_command(enemy)
        if GUILD_ID:
            guild = discord.Object(id=GUILD_ID)
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
        else:
            await self.tree.sync()

intents = discord.Intents.default()
bot = EnemyTracker(command_prefix="!", intents=intents)

@bot.event
async def on_ready():
    print(f"Enemy IGN Tracker online as {bot.user}")

if __name__ == "__main__":
    if not TOKEN:
        raise RuntimeError("DISCORD_TOKEN environment variable is missing")
    bot.run(TOKEN)

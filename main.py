import os
import random
import asyncio
import aiosqlite
import discord
from discord.ext import commands
from datetime import datetime
from flask import Flask
from threading import Thread

# ------------ הגדרות בסיסיות ------------
TOKEN = os.getenv("DISCORD_TOKEN")
PREFIX = "!"
DB_PATH = "xp.db"
MIN_XP = 5
MAX_XP = 15
COOLDOWN_SECONDS = 60

intents = discord.Intents.default()
intents.message_content = True
intents.messages = True
intents.guilds = True
intents.members = True

bot = commands.Bot(command_prefix=PREFIX, intents=intents, help_command=None)
last_xp_time = {}

# ------------ Flask (לשמירה על חיבור 24/7) ------------
app = Flask(__name__)

@app.route('/')
def home():
    return "✅ XP Bot is running on Koyeb!"

def run_flask():
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)

# ------------ פונקציות בסיס נתונים ------------
async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                guild_id INTEGER,
                user_id INTEGER,
                xp INTEGER DEFAULT 0,
                PRIMARY KEY (guild_id, user_id)
            )
        """)
        await db.commit()

def get_level_from_xp(xp: int) -> int:
    return xp // 100

async def add_xp(guild_id: int, user_id: int, amount: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO users (guild_id, user_id, xp) VALUES (?, ?, 0)",
            (guild_id, user_id)
        )
        await db.execute(
            "UPDATE users SET xp = xp + ? WHERE guild_id = ? AND user_id = ?",
            (amount, guild_id, user_id)
        )
        await db.commit()
        async with db.execute(
            "SELECT xp FROM users WHERE guild_id = ? AND user_id = ?",
            (guild_id, user_id)
        ) as cursor:
            row = await cursor.fetchone()
            xp = row[0] if row else 0
            return xp, get_level_from_xp(xp)

async def get_xp(guild_id: int, user_id: int) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT xp FROM users WHERE guild_id = ? AND user_id = ?",
            (guild_id, user_id)
        ) as cursor:
            row = await cursor.fetchone()
            return row[0] if row else 0

async def top_xp(guild_id: int, limit: int = 10):
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT user_id, xp FROM users WHERE guild_id = ? ORDER BY xp DESC LIMIT ?",
            (guild_id, limit)
        ) as cursor:
            return await cursor.fetchall()

# ------------ אירועי דיסקורד ------------
@bot.event
async def on_ready():
    await init_db()
    print(f"✅ Bot ready: {bot.user} (id: {bot.user.id})")
    for g in bot.guilds:
        last_xp_time[g.id] = {}

@bot.event
async def on_guild_join(guild):
    last_xp_time[guild.id] = {}

@bot.event
async def on_message(message):
    if message.author.bot:
        return

    guild = message.guild
    if guild is None:
        await bot.process_commands(message)
        return

    user_times = last_xp_time.setdefault(guild.id, {})
    now = datetime.utcnow()
    last_time = user_times.get(message.author.id)
    if last_time is None or (now - last_time).total_seconds() >= COOLDOWN_SECONDS:
        xp_gain = random.randint(MIN_XP, MAX_XP)
        new_xp, new_level = await add_xp(guild.id, message.author.id, xp_gain)
        user_times[message.author.id] = now
        old_level = get_level_from_xp(new_xp - xp_gain)
        if new_level > old_level:
            try:
                await message.channel.send(
                    f"🎉 {message.author.mention} עלית לרמה {new_level}! (XP: {new_xp})"
                )
            except:
                pass

    await bot.process_commands(message)

# ------------ פקודות ------------
@bot.command(name="xp")
async def cmd_xp(ctx, member: discord.Member = None):
    member = member or ctx.author
    xp = await get_xp(ctx.guild.id, member.id)
    level = get_level_from_xp(xp)
    await ctx.send(f"{member.mention} יש לך {xp} XP — רמה {level}")

@bot.command(name="leaderboard", aliases=["lb", "top"])
async def cmd_leaderboard(ctx, top: int = 10):
    rows = await top_xp(ctx.guild.id, limit=top)
    if not rows:
        await ctx.send("אין נתונים עדיין.")
        return
    msg = ["🏆 **טבלת ה־XP**"]
    for i, (user_id, xp) in enumerate(rows, start=1):
        member = ctx.guild.get_member(user_id)
        name = member.display_name if member else f"User {user_id}"
        msg.append(f"{i}. **{name}** — {xp} XP (רמה {get_level_from_xp(xp)})")
    await ctx.send("\n".join(msg))

def is_admin():
    async def predicate(ctx):
        return ctx.author.guild_permissions.manage_guild or ctx.author.guild_permissions.administrator
    return commands.check(predicate)

@bot.command(name="setcooldown")
@is_admin()
async def cmd_set_cooldown(ctx, seconds: int):
    global COOLDOWN_SECONDS
    if seconds < 0 or seconds > 3600:
        await ctx.send("ערך לא תקין. בחר בין 0 ל־3600 שניות.")
        return
    COOLDOWN_SECONDS = seconds
    await ctx.send(f"✅ cooldown הוגדר ל־{seconds} שניות.")

@bot.command(name="givexp")
@is_admin()
async def cmd_givexp(ctx, member: discord.Member, amount: int):
    if amount == 0:
        await ctx.send("הכמות חייבת להיות שונה מ־0.")
        return
    new_xp, new_level = await add_xp(ctx.guild.id, member.id, amount)
    await ctx.send(f"✅ נתנו {amount} XP ל־{member.mention}. סה\"כ עכשיו: {new_xp} XP (רמה {new_level})")

@bot.command(name="help")
async def cmd_help(ctx):
    txt = f"""
**XP Bot - פקודות**
{PREFIX}xp [@member] — הצג XP ורמה.
{PREFIX}leaderboard [n] — טבלת מובילים.
{PREFIX}givexp @user <amount> — (מנהלים) מתן XP.
{PREFIX}setcooldown <seconds> — (מנהלים) שינוי cooldown.
"""
    await ctx.send(txt)

# ------------ הפעלה ------------
def run_discord():
    if not TOKEN:
        print("❌ ERROR: אין טוקן (DISCORD_TOKEN) בסביבה.")
        return
    asyncio.run(bot.start(TOKEN))

if __name__ == "__main__":
    Thread(target=run_flask).start()
    run_discord()

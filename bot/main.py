import asyncio
import os
import discord
from discord.ext import commands
from dotenv import load_dotenv

load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")

COGS = [
    "commands.cogs.runway",
    "commands.cogs.schedule",
    "commands.cogs.jetphotos",
]

class AviationBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self):
        for cog in COGS:
            try:
                await self.load_extension(cog)
                print(f"Loaded: {cog}")
            except Exception as e:
                print(f"Failed to load {cog}: {e}")

        synced = await self.tree.sync()
        print(f"Synced {len(synced)} slash commands.")

    async def on_ready(self):
        print(f"{self.user} online dan siap dipakai!")


async def main():
    if not TOKEN:
        raise ValueError("DISCORD_TOKEN belum ditemukan di file .env!")
    bot = AviationBot()
    async with bot:
        await bot.start(TOKEN)


if __name__ == "__main__":
    asyncio.run(main())
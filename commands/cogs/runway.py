import asyncio
from datetime import datetime, timezone
from pathlib import Path
import discord
from discord import app_commands
from discord.ext import commands
import joblib
import numpy as np
import pandas as pd
import requests

BASE_DIR = Path(__file__).resolve().parent.parent.parent
MODEL_PATH = BASE_DIR / "models" / "runway_predict_wadd.pkl"
FEATURE_COLUMNS = ["wdir_clean", "wspd_clean", "wgst_clean", "headwind_09", "headwind_27"]


def _fetch_and_predict_wadd(model):
    url = "https://aviationweather.gov/api/data/metar?ids=WADD&format=json"
    headers = {"User-Agent": "AviationDiscordBot/1.0"}
    res = requests.get(url, headers=headers, timeout=10)
    res.raise_for_status()
    data = res.json()

    if not data:
        raise ValueError("Data METAR WADD sedang kosong dari server.")

    metar = data[0]
    raw_wdir = metar.get("wdir")
    is_vrb = raw_wdir == "VRB"
    wdir = 0.0 if raw_wdir in ["VRB", None] else float(raw_wdir)
    wspd = float(metar.get("wspd") or 0.0)
    wgst = float(metar.get("wgst") or wspd)

    # Komponen vektor angin untuk Runway 09 (090°) & Runway 27 (270°)[cite: 1]
    hw_09 = round(wspd * np.cos(np.radians(wdir - 90)), 2)
    hw_27 = round(wspd * np.cos(np.radians(wdir - 270)), 2)
    cw = round(abs(wspd * np.sin(np.radians(wdir - 90))), 2)

    input_df = pd.DataFrame([[wdir, wspd, wgst, hw_09, hw_27]], columns=FEATURE_COLUMNS)
    pred_code = int(model.predict(input_df)[0])
    confidence = round(float(np.max(model.predict_proba(input_df))) * 100, 1)

    obs_ts = metar.get("obsTime")
    obs_utc = (
        datetime.fromtimestamp(obs_ts, tz=timezone.utc).strftime("%d %b %Y %H:%M UTC")
        if obs_ts else "-"
    )

    return {
        "raw_metar": metar.get("rawOb", "-"),
        "obs_utc": obs_utc,
        "temp": metar.get("temp", "-"),
        "dewp": metar.get("dewp", "-"),
        "qnh": metar.get("altim", "-"),
        "wdir": "VRB" if is_vrb else f"{int(wdir)}°",
        "wspd": int(wspd),
        "wgst": int(wgst),
        "hw_09": hw_09,
        "hw_27": hw_27,
        "cw": cw,
        "pred_code": pred_code,
        "confidence": confidence,
    }


class RunwayCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.model = joblib.load(MODEL_PATH)

    @app_commands.command(name="runway", description="Prediksi runway aktif Bandara Ngurah Rai (WADD) dari live METAR")
    async def predict_runway(self, interaction: discord.Interaction):
        await interaction.response.defer()
        try:
            result = await asyncio.to_thread(_fetch_and_predict_wadd, self.model)

            is_rwy27 = result["pred_code"] == 1
            rwy_label = "Runway 27" if is_rwy27 else "Runway 09"
            embed_color = discord.Color.orange() if is_rwy27 else discord.Color.blue()

            embed = discord.Embed(
                title="Prediksi Runway hari ini di WADD (Denpasar)",
                description=f"**`{result['raw_metar']}`**",
                color=embed_color,
            )
            embed.add_field(
                name="Prediksi ML",
                value=f"**{rwy_label}**\nConfidence: `{result['confidence']}%`",
                inline=False,
            )
            embed.add_field(
                name="Angin Permukaan",
                value=f"Arah: `{result['wdir']}`\nKecepatan: `{result['wspd']} kt` (Gust: `{result['wgst']} kt`)",
                inline=True,
            )
            embed.add_field(
                name="Komponen Angin",
                value=f"HW 09: `{result['hw_09']} kt`\nHW 27: `{result['hw_27']} kt`\nCrosswind: `{result['cw']} kt`",
                inline=True,
            )
            embed.add_field(
                name="Cuaca & Tekanan",
                value=f"Suhu/Dew: `{result['temp']}°C / {result['dewp']}°C`\nQNH: `{result['qnh']} hPa`",
                inline=True,
            )
            embed.set_footer(text=f"Observasi METAR: {result['obs_utc']} • Sumber: AviationWeather.gov")

            await interaction.followup.send(embed=embed)
        except Exception as e:
            await interaction.followup.send(f"❌ Gagal memproses prediksi runway WADD: `{e}`")


async def setup(bot: commands.Bot):
    await bot.add_cog(RunwayCog(bot))
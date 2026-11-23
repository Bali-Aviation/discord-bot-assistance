import asyncio
import os
import time
import discord
from discord import app_commands
from discord.ext import commands
import requests

_schedule_cache = {}
CACHE_TTL = 600  # Cache selama 10 menit agar kuota API hemat


def _fetch_schedule(icao_code: str, flight_type: str, api_key: str):
    cache_key = f"{icao_code}_{flight_type}"
    now = time.time()

    if cache_key in _schedule_cache:
        cached_time, cached_data = _schedule_cache[cache_key]
        if now - cached_time < CACHE_TTL:
            return cached_data

    param_key = "arr_icao" if flight_type == "arrivals" else "dep_icao"
    url = f"https://airlabs.co/api/v9/schedules?{param_key}={icao_code}&api_key={api_key}"

    res = requests.get(url, timeout=12)
    res.raise_for_status()
    payload = res.json()

    if "error" in payload:
        raise ValueError(payload["error"].get("message", "Error dari AirLabs API"))

    raw_flights = payload.get("response", [])
    time_field = "arr_time" if flight_type == "arrivals" else "dep_time"
    route_field = "dep_iata" if flight_type == "arrivals" else "arr_iata"

    # 1. Filter codeshare bawaan AirLabs (hanya ambil operating flight dimana cs_flight_iata kosong)
    operating_flights = [f for f in raw_flights if not f.get("cs_flight_iata")]

    # Urutkan penerbangan berdasarkan waktu jadwal terdekat
    operating_flights.sort(key=lambda x: x.get(time_field) or "9999-99-99 99:99")

    # 2. Pengaman ekstra: cegah duplikat jika ada codeshare pada rute & jam yang persis sama
    unique_flights = []
    seen_slots = set()
    for f in operating_flights:
        slot_key = (f.get(route_field), f.get(time_field))
        if slot_key not in seen_slots:
            seen_slots.add(slot_key)
            unique_flights.append(f)

    _schedule_cache[cache_key] = (now, unique_flights)
    return unique_flights


class ScheduleCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(
        name="schedule",
        description="Cek jadwal kedatangan & keberangkatan Bandara Ngurah Rai (WADD) atau bandara lain",
    )
    @app_commands.describe(
        tipe="Pilih Arrivals (Kedatangan) atau Departures (Keberangkatan)",
        icao="Kode ICAO bandara (default: WADD / Ngurah Rai)",
    )
    @app_commands.choices(
        tipe=[
            app_commands.Choice(name="Arrivals (Kedatangan)", value="arrivals"),
            app_commands.Choice(name="Departures (Keberangkatan)", value="departures"),
        ]
    )
    async def airport_schedule(
        self,
        interaction: discord.Interaction,
        tipe: str = "arrivals",
        icao: str = "WADD",
    ):
        await interaction.response.defer()
        clean_icao = icao.strip().upper()
        api_key = os.getenv("AIRLABS_API_KEY")

        if not api_key:
            await interaction.followup.send("⚠️ `AIRLABS_API_KEY` belum ditemukan di file `.env`.")
            return

        try:
            flights = await asyncio.to_thread(_fetch_schedule, clean_icao, tipe, api_key)
            if not flights:
                await interaction.followup.send(f"📭 Tidak ada jadwal `{tipe}` untuk **{clean_icao}** saat ini.")
                return

            lines = []
            for f in flights[:12]:
                fn = f.get("flight_iata") or f.get("flight_icao") or "N/A"
                route_iata = f.get("dep_iata") if tipe == "arrivals" else f.get("arr_iata")
                raw_time = (f.get("arr_time") if tipe == "arrivals" else f.get("dep_time")) or "-"
                time_short = raw_time.split(" ")[-1] if " " in raw_time else raw_time

                status = (f.get("status") or "scheduled").upper()
                delayed = f.get("delayed")
                delay_txt = f" (+{delayed}m)" if delayed else ""
                terminal = f.get("arr_terminal") if tipe == "arrivals" else f.get("dep_terminal")
                term_txt = f" | T-{terminal}" if terminal else ""

                dir_label = f"Dari `{route_iata or '?'}`" if tipe == "arrivals" else f"Ke `{route_iata or '?'}`"
                lines.append(
                    f"• **`{time_short}`** | **`{fn:<7}`** | {dir_label} | `{status}{delay_txt}`{term_txt}"
                )

            title = (
                f"🛬 Jadwal Kedatangan (Arrivals) — {clean_icao}"
                if tipe == "arrivals"
                else f"🛫 Jadwal Keberangkatan (Departures) — {clean_icao}"
            )
            embed = discord.Embed(
                title=title,
                description="\n".join(lines),
                color=discord.Color.purple(),
            )
            embed.set_footer(text=f"Total ditemukan: {len(flights)} penerbangan • Waktu Lokal Bandara • Sumber: AirLabs")
            await interaction.followup.send(embed=embed)

        except Exception as e:
            await interaction.followup.send(f"❌ Gagal mengambil jadwal penerbangan: `{e}`")


async def setup(bot: commands.Bot):
    await bot.add_cog(ScheduleCog(bot))
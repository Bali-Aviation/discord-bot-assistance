import asyncio
import math
import discord
from discord import app_commands
from discord.ext import commands
from FlightRadar24 import FlightRadar24API

WADD_LAT = -8.7482
WADD_LON = 115.1672

IATA_TO_ICAO = {
    "GA": "GIA",
    "JT": "LNI",
    "ID": "BTK",
    "QG": "CTV",
    "QZ": "AWQ",
    "IW": "WON",
    "IU": "SJV",
    "SQ": "SIA",
    "OD": "MXD",
    "QF": "QFA",
    "JQ": "JST",
    "VA": "VOZ",
    "EK": "UAE",
    "QR": "QTR",
}


def _normalize_callsign(raw: str) -> str:
    cs = raw.strip().upper()
    if len(cs) >= 3 and cs[:2] in IATA_TO_ICAO and cs[2].isdigit():
        return IATA_TO_ICAO[cs[:2]] + cs[2:]
    return cs


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
    )
    return round(r * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a)), 1)


def _search_fr24_flight(query: str):
    fr = FlightRadar24API()
    # Cari pesawat aktif di area luas Asia Tenggara & Australia (menjangkau seluruh Indonesia)
    # Format bounds: "north,south,west,east"
    flights = fr.get_flights(bounds="10.0,-20.0,95.0,142.0")
    for f in flights:
        cs = (f.callsign or "").strip().upper()
        fn = (f.number or "").strip().upper()
        reg = (f.registration or "").strip().upper()
        if query in (cs, fn, reg):
            return f
    return None


def _get_fr24_wadd_traffic():
    fr = FlightRadar24API()
    # Bounding box sekitar Bali & Selat Lombok (~70 km dari WADD)
    flights = fr.get_flights(bounds="-8.10,-9.40,114.50,115.85")
    results = []
    for f in flights:
        dist = _haversine_km(WADD_LAT, WADD_LON, f.latitude, f.longitude)
        results.append((dist, f))
    results.sort(key=lambda x: x[0])
    return results


class FlightCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="flight", description="Lacak posisi live pesawat via FlightRadar24")
    @app_commands.describe(callsign="Bisa pakai Callsign (SIA935, MXD178), No. Penerbangan (SQ935), atau Registrasi (PK-GIA)")
    async def flight_tracker(self, interaction: discord.Interaction, callsign: str):
        await interaction.response.defer()
        clean_cs = _normalize_callsign(callsign)

        try:
            flight = await asyncio.to_thread(_search_fr24_flight, clean_cs)
            if not flight:
                await interaction.followup.send(f"Penerbangan **`{clean_cs}`** tidak ditemukan aktif di radar saat ini.")
                return

            alt_str = "On Ground (Di Darat)" if flight.on_ground else f"{flight.altitude:,} ft"
            dist_km = _haversine_km(WADD_LAT, WADD_LON, flight.latitude, flight.longitude)
            route_str = f"`{flight.origin_airport_iata or '?'}` → `{flight.destination_airport_iata or '?'}`"

            embed = discord.Embed(
                title=f"✈️ Live Flight: {flight.callsign or clean_cs} ({flight.number or '-'})",
                description=f"Rute: {route_str} • Tipe: **`{flight.aircraft_code or '?'}`** • Reg: **`{flight.registration or '-'}`**",
                color=discord.Color.green(),
            )
            embed.add_field(name="Altitude", value=alt_str, inline=True)
            embed.add_field(name="Ground Speed", value=f"{flight.ground_speed} kt", inline=True)
            embed.add_field(name="Heading", value=f"{flight.heading}°", inline=True)
            embed.add_field(name="Jarak ke WADD", value=f"{dist_km} km dari Ngurah Rai", inline=False)
            embed.set_footer(text="Sumber: FlightRadar24 Live Feed")

            await interaction.followup.send(embed=embed)
        except Exception as e:
            await interaction.followup.send(f"Gagal mengambil data FlightRadar24: `{e}`")

    @app_commands.command(name="traffic", description="Pantau daftar pesawat di sekitar WADD (Bali) via FlightRadar24")
    async def wadd_traffic(self, interaction: discord.Interaction):
        await interaction.response.defer()
        try:
            traffic = await asyncio.to_thread(_get_fr24_wadd_traffic)
            if not traffic:
                await interaction.followup.send("Tidak ada trafik pesawat terdeteksi di sekitar WADD saat ini.")
                return

            lines = []
            for dist, f in traffic[:12]:
                cs = (f.callsign or f.number or f.registration or "N/A").strip()
                ac_type = f.aircraft_code or "?"
                route = f"{f.origin_airport_iata or '?'}→{f.destination_airport_iata or '?'}"
                alt_txt = "GND" if f.on_ground else f"{f.altitude}ft"
                lines.append(f"• **`{cs:<8}`** | `{ac_type:<4}` | `{route:<9}` | `{alt_txt:<7}` | `{dist} km`")

            embed = discord.Embed(
                title="📡 Trafik Udara Sekitar WADD (Bali)",
                description="\n".join(lines),
                color=discord.Color.teal(),
            )
            embed.set_footer(text=f"Total terdeteksi: {len(traffic)} pesawat • Sumber: FlightRadar24")
            await interaction.followup.send(embed=embed)
        except Exception as e:
            await interaction.followup.send(f"Gagal mengambil data trafik WADD: `{e}`")


async def setup(bot: commands.Bot):
    await bot.add_cog(FlightCog(bot))
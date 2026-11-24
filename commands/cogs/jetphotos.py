import asyncio
import random
import re
from datetime import datetime
from urllib.parse import quote_plus
import discord
from discord import app_commands
from discord.ext import commands
from bs4 import BeautifulSoup

try:
    from curl_cffi import requests as cffi_requests
    HAS_CFFI = True
except ImportError:
    import requests as std_requests
    HAS_CFFI = False

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}

_airport_url_cache = {
    "WADD": "https://www.jetphotos.com/airport/Denpasar+Bali+Ngurah+Rai+-+WADD",
}

_user_id_cache: dict[str, str] = {}


def _http_get(url: str) -> str:
    if HAS_CFFI:
        res = cffi_requests.get(url, impersonate="chrome", timeout=15)
    else:
        res = std_requests.get(url, headers=HEADERS, timeout=15)
    res.raise_for_status()
    return res.text


def _parse_photo_detail(photo_url: str) -> dict:
    html = _http_get(photo_url)
    soup = BeautifulSoup(html, "html.parser")

    og_img = soup.find("meta", property="og:image")
    og_title = soup.find("meta", property="og:title")
    og_desc = soup.find("meta", property="og:description")

    image_url = og_img["content"] if og_img and og_img.get("content") else None
    raw_title = og_title["content"] if og_title and og_title.get("content") else "JetPhotos"
    clean_title = raw_title.replace("| JetPhotos", "").strip()
    description = og_desc["content"].strip() if og_desc and og_desc.get("content") else ""

    photog_link = soup.find("a", href=re.compile(r"^/photographer/(?:[^/]+/)?\d+"))
    if photog_link:
        photographer = photog_link.get_text(strip=True)
    else:
        page_text = soup.get_text(" ", strip=True)
        photog_match = re.search(r"Photo by\s+([A-Za-z0-9 ._-]+?)(?:\s+Uploaded|\s+Accepted|\s+\|)", page_text)
        photographer = photog_match.group(1).strip() if photog_match else "JetPhotos Contributor"

    page_text = soup.get_text(" ", strip=True)
    uploaded_match = re.search(r"Uploaded:\s*([A-Za-z]+\s+\d{1,2},\s+\d{4})", page_text)
    accepted_match = re.search(r"Accepted:\s*([A-Za-z]+\s+\d{1,2},\s+\d{4})", page_text)

    return {
        "title": clean_title,
        "url": photo_url,
        "image_url": image_url,
        "description": description,
        "photographer": photographer,
        "uploaded": uploaded_match.group(1) if uploaded_match else None,
        "accepted": accepted_match.group(1) if accepted_match else None,
    }


def _resolve_airport_url(icao: str) -> str:
    if icao in _airport_url_cache:
        return _airport_url_cache[icao]

    probe_url = f"https://www.jetphotos.com/photo/keyword/{icao}"
    soup = BeautifulSoup(_http_get(probe_url), "html.parser")

    pattern = re.compile(rf"^/airport/.+-\+{re.escape(icao)}$", re.IGNORECASE)
    airport_link = soup.find("a", href=pattern)

    if airport_link and airport_link.get("href"):
        resolved = f"https://www.jetphotos.com{airport_link['href']}"
        _airport_url_cache[icao] = resolved
        return resolved

    fallback = f"https://www.jetphotos.com/showphotos.php?keywords={icao}&keywords-type=location&keywords-contain=0"
    _airport_url_cache[icao] = fallback
    return fallback


def _resolve_photographer_id(query: str) -> str | None:
    clean = query.strip()
    if clean.isdigit():
        return clean

    key = clean.lower()
    if key in _user_id_cache:
        return _user_id_cache[key]

    # Cek pencarian keyword umum maupun khusus nama fotografer
    probe_urls = [
        f"https://www.jetphotos.com/photo/keyword/{quote_plus(clean)}",
        f"https://www.jetphotos.com/showphotos.php?keywords={quote_plus(clean)}&keywords-type=photographer",
    ]

    token_pattern = re.compile(rf"\b{re.escape(key)}\b")
    word_match_id = None

    for url in probe_urls:
        try:
            soup = BeautifulSoup(_http_get(url), "html.parser")
        except Exception:
            continue

        for a in soup.find_all("a", href=re.compile(r"^/photographer/(?:[^/]+/)?(\d+)")):
            href = a.get("href", "")
            match = re.search(r"^/photographer/(?:([^/]+)/)?(\d+)", href)
            if not match:
                continue

            uid = match.group(2)
            display_name = a.get_text(" ", strip=True).lower()
            if not display_name:
                continue

            # 1. Cocok 100% persis (contoh: "flora" == "flora")
            if display_name == key:
                _user_id_cache[key] = uid
                return uid

            # 2. Cocok per kata utuh pada nama fotografer (contoh: "flora" ada di "flora wijaya")
            if token_pattern.search(display_name) and not word_match_id:
                word_match_id = uid

        if word_match_id:
            _user_id_cache[key] = word_match_id
            return word_match_id

    return None


def _fetch_random_by_airport(icao: str):
    base_url = _resolve_airport_url(icao)
    sep = "&" if "?" in base_url else "?"
    random_page = random.randint(1, 5)

    soup = BeautifulSoup(_http_get(f"{base_url}{sep}page={random_page}"), "html.parser")
    photo_paths = list(dict.fromkeys(
        a["href"].split("?")[0] for a in soup.find_all("a", href=re.compile(r"^/photo/\d+"))
    ))

    if not photo_paths and random_page > 1:
        soup = BeautifulSoup(_http_get(f"{base_url}{sep}page=1"), "html.parser")
        photo_paths = list(dict.fromkeys(
            a["href"].split("?")[0] for a in soup.find_all("a", href=re.compile(r"^/photo/\d+"))
        ))

    if not photo_paths:
        return None

    chosen_url = f"https://www.jetphotos.com{random.choice(photo_paths)}"
    return _parse_photo_detail(chosen_url)


def _fetch_by_username(query: str, mode: str = "random"):
    user_id = _resolve_photographer_id(query)
    if not user_id:
        return None

    profile_url = f"https://www.jetphotos.com/photographer/{user_id}"
    soup = BeautifulSoup(_http_get(profile_url), "html.parser")

    photo_paths = list(dict.fromkeys(
        a["href"].split("?")[0] for a in soup.find_all("a", href=re.compile(r"^/photo/\d+"))
    ))
    if not photo_paths:
        return None

    chosen_path = photo_paths[0] if mode == "latest" else random.choice(photo_paths)
    detail = _parse_photo_detail(f"https://www.jetphotos.com{chosen_path}")
    detail["gallery_url"] = profile_url
    detail["user_id"] = user_id
    return detail


def _fetch_queue_stats():
    soup = BeautifulSoup(_http_get("https://www.jetphotos.com/"), "html.parser")
    photo_paths = list(dict.fromkeys(
        a["href"].split("?")[0] for a in soup.find_all("a", href=re.compile(r"^/photo/\d+"))
    ))[:5]

    wait_days = []
    latest_photo = None

    for idx, path in enumerate(photo_paths):
        detail = _parse_photo_detail(f"https://www.jetphotos.com{path}")
        if detail["uploaded"] and detail["accepted"]:
            dt_up = datetime.strptime(detail["uploaded"], "%b %d, %Y")
            dt_acc = datetime.strptime(detail["accepted"], "%b %d, %Y")
            diff = (dt_acc - dt_up).days
            if diff >= 0:
                wait_days.append(diff)
            if idx == 0:
                latest_photo = detail

    avg_days = round(sum(wait_days) / len(wait_days), 1) if wait_days else None
    return {
        "avg_wait_days": avg_days,
        "sample_size": len(wait_days),
        "latest_photo": latest_photo,
    }


class JetPhotosCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(
        name="jetphotos",
        description="Tampilkan foto pesawat acak dari JetPhotos berdasarkan kode ICAO bandara",
    )
    @app_commands.describe(icao="Kode ICAO bandara (default: WADD / Ngurah Rai)")
    async def random_jetphotos(self, interaction: discord.Interaction, icao: str = "WADD"):
        await interaction.response.defer()
        clean_icao = icao.strip().upper()

        try:
            photo = await asyncio.to_thread(_fetch_random_by_airport, clean_icao)
            if not photo or not photo["image_url"]:
                await interaction.followup.send(f"Tidak ditemukan foto untuk bandara **`{clean_icao}`** di JetPhotos.")
                return

            embed = discord.Embed(
                title=f"📸 {photo['title']}",
                url=photo["url"],
                description=photo["description"] or f"Spotting shot di **{clean_icao}**",
                color=discord.Color.blue(),
            )
            embed.set_image(url=photo["image_url"])
            embed.set_footer(text=f"📷 {photo['photographer']} • Bandara: {clean_icao}")
            await interaction.followup.send(embed=embed)
        except Exception as e:
            await interaction.followup.send(f"Gagal mengambil foto dari JetPhotos: `{e}`")

    @app_commands.command(
        name="jpuser",
        description="Cari foto fotografer JetPhotos (bisa pakai ID atau Nama)",
    )
    @app_commands.describe(
        username="Angka User ID JetPhotos (contoh: 123456) atau Nama fotografer",
        pilihan="Tampilkan foto terbaru atau acak dari galeri fotografer",
    )
    @app_commands.choices(
        pilihan=[
            app_commands.Choice(name="Random (Acak dari galeri)", value="random"),
            app_commands.Choice(name="Latest (Upload paling baru)", value="latest"),
        ]
    )
    async def search_jp_user(
        self,
        interaction: discord.Interaction,
        username: str,
        pilihan: str = "random",
    ):
        await interaction.response.defer()
        clean_user = username.strip()

        try:
            photo = await asyncio.to_thread(_fetch_by_username, clean_user, pilihan)
            if not photo or not photo["image_url"]:
                await interaction.followup.send(
                    f"Tidak ditemukan galeri untuk **`{clean_user}`** di JetPhotos. Coba masukkan angka **User ID**-nya langsung."
                )
                return

            embed = discord.Embed(
                title=f"📸 {photo['title']}",
                url=photo["url"],
                color=discord.Color.blurple(),
            )
            embed.set_image(url=photo["image_url"])
            embed.set_footer(text=f"Mode: {pilihan.capitalize()} • jetphotos.com/photographer/{photo['user_id']}")
            await interaction.followup.send(embed=embed)
        except Exception as e:
            await interaction.followup.send(f"Gagal mencari fotografer JetPhotos: `{e}`")

async def setup(bot: commands.Bot):
    await bot.add_cog(JetPhotosCog(bot))
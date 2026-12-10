import os
import requests
from datetime import datetime, timezone, timedelta

WEBHOOK_PRAKIRAAN = os.environ.get("WEBHOOK_PRAKIRAAN")

TITIK_PANTAU_KALSEL = [
    {"nama": "Banjarbaru & Martapura (Kab. Banjar)", "lat": -3.44, "lon": 114.83},
    {"nama": "Kawasan Gambut (Barito Kuala & Gambut)", "lat": -3.28, "lon": 114.65},
    {"nama": "Pelaihari & Sekitarnya (Tanah Laut)", "lat": -3.80, "lon": 114.78},
    {"nama": "Kandangan & Lahan Rawa (Hulu Sungai Selatan)", "lat": -2.78, "lon": 115.26},
    {"nama": "Tanjung & Wilayah Utara (Tabalong)", "lat": -2.18, "lon": 115.39},
]

def ambil_cuaca_open_meteo(lat, lon):
    url = (
        f"https://api.open-meteo.com/v1/forecast?"
        f"latitude={lat}&longitude={lon}"
        f"&daily=temperature_2m_max,relative_humidity_2m_min,wind_speed_10m_max,precipitation_sum"
        f"&timezone=Asia%2FMakassar&forecast_days=1"
    )
    response = requests.get(url, timeout=15)
    response.raise_for_status()
    data = response.json()["daily"]
    
    return {
        "suhu_max": data["temperature_2m_max"][0],
        "kelembapan_min": data["relative_humidity_2m_min"][0],
        "angin_max": data["wind_speed_10m_max"][0],
        "hujan_harian": data["precipitation_sum"][0]
    }

def hitung_indeks_risiko(suhu, kelembapan, angin, hujan):
    skor_suhu = max(0, min(30, (suhu - 27) * 4))
    skor_rh = max(0, min(35, (75 - kelembapan) * 1.1))
    skor_angin = max(0, min(20, angin * 0.8))
    
    if hujan == 0:
        skor_hujan = 15
    elif hujan < 2.0:
        skor_hujan = 8
    elif hujan < 5.0:
        skor_hujan = 3
    else:
        skor_hujan = 0

    total_skor = round(skor_suhu + skor_rh + skor_angin + skor_hujan, 1)

    if total_skor >= 75:
        return total_skor, "EKSTREM", "🔴", 15158332
    elif total_skor >= 55:
        return total_skor, "TINGGI", "🟠", 15105570
    elif total_skor >= 35:
        return total_skor, "SEDANG", "🟡", 16776960
    else:
        return total_skor, "RENDAH", "🟢", 3066993

def kirim_laporan_harian():
    if not WEBHOOK_PRAKIRAAN:
        print("Error: Secret WEBHOOK_PRAKIRAAN belum diatur.")
        return

    wita = timezone(timedelta(hours=8))
    tanggal_hari_ini = datetime.now(wita).strftime("%d %B %Y")

    fields_discord = []
    skor_tertinggi = 0
    warna_embed = 3066993
    status_umum = "RENDAH"

    for titik in TITIK_PANTAU_KALSEL:
        cuaca = ambil_cuaca_open_meteo(titik["lat"], titik["lon"])
        skor, kategori, ikon, warna = hitung_indeks_risiko(
            cuaca["suhu_max"],
            cuaca["kelembapan_min"],
            cuaca["angin_max"],
            cuaca["hujan_harian"]
        )

        if skor > skor_tertinggi:
            skor_tertinggi = skor
            warna_embed = warna
            status_umum = kategori

        nilai_field = (
            f"{ikon} **Status: {kategori}** (Skor: `{skor}/100`)\n"
            f"🌡️ Suhu Maks: `{cuaca['suhu_max']}°C` | 💧 RH Min: `{cuaca['kelembapan_min']}%`\n"
            f"💨 Angin Maks: `{cuaca['angin_max']} km/j` | 🌧️ Hujan: `{cuaca['hujan_harian']} mm`"
        )
        fields_discord.append({
            "name": f"📍 {titik['nama']}",
            "value": nilai_field,
            "inline": False
        })

    if status_umum == "EKSTREM":
        rekomendasi = "🚨 **SIAGA PENUH:** Hentikan aktivitas pembakaran/pembersihan lahan, intensifkan patroli darat & pembasahan lahan gambut."
    elif status_umum == "TINGGI":
        rekomendasi = "⚠️ **WASPADA TINGGI:** Tingkatkan pemantauan menara api, patroli rutin area rawan gambut & bekas tambang."
    elif status_umum == "SEDANG":
        rekomendasi = "🔎 **PANTAU BERKALA:** Lakukan pemantauan titik panas satelit berkala dan siagakan regu patroli."
    else:
        rekomendasi = "✅ **KONDUSIF:** Kondisi cuaca relatif lembap, tetap lakukan pemantauan rutin."

    payload = {
        "username": "EWS Karhutla Kalsel",
        "embeds": [
            {
                "title": f"🌤️ Prakiraan Risiko Kebakaran Harian — Kalimantan Selatan",
                "description": f"**Tanggal:** {tanggal_hari_ini}\n**Tingkat Kewaspadaan Tertinggi Wilayah:** **{status_umum}**\n\n{rekomendasi}",
                "color": warna_embed,
                "fields": fields_discord,
                "footer": {
                    "text": "Sumber Data: Open-Meteo Meteorological Model • Modul Prakiraan Harian"
                }
            }
        ]
    }

    res = requests.post(WEBHOOK_PRAKIRAAN, json=payload, timeout=15)
    if res.status_code in [200, 204]:
        print("Laporan prakiraan harian berhasil dikirim ke Discord.")
    else:
        print(f"Gagal mengirim ke Discord: {res.status_code} - {res.text}")

if __name__ == "__main__":
    kirim_laporan_harian()

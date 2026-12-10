import os
import json
import requests
from datetime import datetime, timezone, timedelta

WEBHOOK_ISPU = os.environ.get("WEBHOOK_ISPU")
FILE_STATUS_ISPU = "status_ispu.json"

TITIK_PANTAU_UDARA = [
    {"nama": "Kota Banjarmasin", "lat": -3.3194, "lon": 114.5908},
    {"nama": "Kota Banjarbaru (Sekitar Bandara)", "lat": -3.4425, "lon": 114.7625},
    {"nama": "Martapura (Kab. Banjar)", "lat": -3.4106, "lon": 114.8475},
    {"nama": "Pelaihari (Kab. Tanah Laut)", "lat": -3.7989, "lon": 114.7736},
    {"nama": "Kandangan (Kab. Hulu Sungai Selatan)", "lat": -2.7833, "lon": 115.2667}
]

def muat_status_terakhir():
    if os.path.exists(FILE_STATUS_ISPU):
        try:
            with open(FILE_STATUS_ISPU, "r") as f:
                return json.load(f)
        except Exception:
            pass
    return {"jam_terakhir_lapor": -1, "status_darurat_aktif": False}

def simpan_status_terakhir(data):
    with open(FILE_STATUS_ISPU, "w") as f:
        json.dump(data, f, indent=2)

def klasifikasi_pm25(pm25):
    # Klasifikasi mengacu pada rentang konsentrasi PM2.5 (ug/m3) ISPU KLHK
    if pm25 <= 15.5:
        return "🟢 BAIK", 3066993, 1
    elif pm25 <= 55.4:
        return "🔵 SEDANG", 3447003, 2
    elif pm25 <= 150.4:
        return "🟡 TIDAK SEHAT", 15105570, 3
    elif pm25 <= 250.4:
        return "🔴 SANGAT TIDAK SEHAT", 15158332, 4
    else:
        return "⚫ BERBAHAYA", 10038562, 5

def jalankan_pemantauan_udara():
    if not WEBHOOK_ISPU:
        print("Error: WEBHOOK_ISPU belum diatur di GitHub Secrets.")
        return

    dt_wita = datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=8)))
    jam_sekarang = dt_wita.hour
    waktu_str = dt_wita.strftime("%d %b %Y, %H:%M WITA")

    status_lama = muat_status_terakhir()
    hasil_pantau = []
    level_tertinggi = 1
    warna_embed = 3066993
    kota_terburuk = ""
    pm25_tertinggi = -1.0

    for lokasi in TITIK_PANTAU_UDARA:
        url = (
            f"https://air-quality-api.open-meteo.com/v1/air-quality?"
            f"latitude={lokasi['lat']}&longitude={lokasi['lon']}&"
            f"current=pm2_5,pm10,carbon_monoxide"
        )
        try:
            res = requests.get(url, timeout=15).json()
            curr = res["current"]
            pm25 = float(curr.get("pm2_5", 0))
            pm10 = float(curr.get("pm10", 0))
            co = float(curr.get("carbon_monoxide", 0))

            label, warna, level = klasifikasi_pm25(pm25)
            if level > level_tertinggi:
                level_tertinggi = level
                warna_embed = warna
            if pm25 > pm25_tertinggi:
                pm25_tertinggi = pm25
                kota_terburuk = lokasi["nama"]

            hasil_pantau.append({
                "nama": lokasi["nama"],
                "pm25": pm25,
                "pm10": pm10,
                "co": co,
                "label": label,
                "level": level
            })
        except Exception as e:
            print(f"Gagal mengambil data udara {lokasi['nama']}: {e}")

    if not hasil_pantau:
        print("Gagal mendapatkan seluruh data kualitas udara.")
        return

    ada_lonjakan_tidak_sehat = level_tertinggi >= 3
    jadwal_rutin_3_jam = (jam_sekarang in [7, 10, 13, 16, 19, 22]) and (status_lama.get("jam_terakhir_lapor") != jam_sekarang)
    pemicu_darurat_baru = ada_lonjakan_tidak_sehat and not status_lama.get("status_darurat_aktif", False)

    # Hanya kirim laporan jika masuk jadwal rutin 3 jam ATAU terjadi lonjakan mendadak ke level Tidak Sehat
    if not (jadwal_rutin_3_jam or pemicu_darurat_baru):
        print(f"Aman: Kualitas udara terkendali (Maks PM2.5: {pm25_tertinggi} ug/m3). Menunggu jadwal laporan berikutnya.")
        if not ada_lonjakan_tidak_sehat and status_lama.get("status_darurat_aktif", False):
            status_lama["status_darurat_aktif"] = False
            simpan_status_terakhir(status_lama)
        return

    fields = []
    for item in hasil_pantau:
        fields.append({
            "name": f"🏙️ {item['nama']} — {item['label']}",
            "value": f"PM2.5: `{item['pm25']:.1f} µg/m³` | PM10: `{item['pm10']:.1f} µg/m³` | CO: `{item['co']:.0f} µg/m³`",
            "inline": False
        })

    if ada_lonjakan_tidak_sehat:
        judul = f"⚠️ PERINGATAN KUALITAS UDARA MENURUN — {kota_terburuk.upper()}"
        konten_pesan = f"@everyone 🌫️ **PERINGATAN KABUT ASAP:** Konsentrasi PM2.5 di **{kota_terburuk}** mencapai `{pm25_tertinggi:.1f} µg/m³`!"
        saran = "Gunakan masker N95/KN95 saat beraktivitas di luar ruangan dan kurangi aktivitas fisik berat."
    else:
        judul = "🍃 PEMANTAUAN KUALITAS UDARA PERKOTAAN KALSEL"
        konten_pesan = ""
        saran = "Kualitas udara di wilayah perkotaan utama Kalimantan Selatan terpantau aman."

    fields.append({"name": "🩺 Rekomendasi Kesehatan", "value": saran, "inline": False})

    embed = {
        "title": judul,
        "description": f"Pembaruan parameter pencemar udara permukaan per **{waktu_str}**",
        "color": warna_embed,
        "fields": fields,
        "footer": {"text": "Sumber: Open-Meteo Atmospheric Composition (CAMS) • EWS Karhutla Kalsel"}
    }

    payload = {
        "username": "PANTAU UDARA KALSEL",
        "content": konten_pesan,
        "embeds": [embed]
    }

    res_discord = requests.post(WEBHOOK_ISPU, json=payload, timeout=15)
    if res_discord.status_code in [200, 204]:
        print("Laporan kualitas udara berhasil dikirim ke Discord.")
        simpan_status_terakhir({
            "jam_terakhir_lapor": jam_sekarang,
            "status_darurat_aktif": ada_lonjakan_tidak_sehat
        })
    else:
        print(f"Gagal mengirim laporan udara: {res_discord.text}")

if __name__ == "__main__":
    jalankan_pemantauan_udara()

import os
import json
import math
import requests
from datetime import datetime, timezone, timedelta

FILE_RIWAYAT = "riwayat_hotspot.json"
FILE_OUTPUT_ASAP = "sebaran_asap.json"

TITIK_PERKOTAAN = [
    {"nama": "Kota Banjarmasin", "lat": -3.3194, "lon": 114.5908},
    {"nama": "Kota Banjarbaru", "lat": -3.4425, "lon": 114.7625},
    {"nama": "Martapura (Kab. Banjar)", "lat": -3.4106, "lon": 114.8475},
    {"nama": "Pelaihari (Kab. Tanah Laut)", "lat": -3.7989, "lon": 114.7736},
    {"nama": "Kandangan (Kab. Hulu Sungai Selatan)", "lat": -2.7833, "lon": 115.2667}
]

def ambil_angin_saat_ini(lat, lon):
    url = (
        "https://api.open-meteo.com/v1/forecast?"
        f"latitude={lat}&longitude={lon}&current=wind_speed_10m,wind_direction_10m"
    )
    for _ in range(2):
        try:
            res = requests.get(url, timeout=15).json()
            current = res.get("current", {})
            kecepatan = current.get("wind_speed_10m")
            arah_datang = current.get("wind_direction_10m")
            if kecepatan is not None and arah_datang is not None:
                return float(kecepatan), float(arah_datang)
        except Exception:
            continue
    return None, None

def arah_kompas(derajat):
    indeks = round(derajat / 45.0) % 8
    nama_arah = [
        "Utara", "Timur Laut", "Timur", "Tenggara",
        "Selatan", "Barat Daya", "Barat", "Barat Laut"
    ]
    return nama_arah[indeks]

def geser_koordinat(lat, lon, jarak_km, bearing_deg):
    R = 6371.0
    lat1 = math.radians(lat)
    lon1 = math.radians(lon)
    brng = math.radians(bearing_deg)
    d_r = jarak_km / R

    lat2 = math.asin(
        math.sin(lat1) * math.cos(d_r) +
        math.cos(lat1) * math.sin(d_r) * math.cos(brng)
    )
    lon2 = lon1 + math.atan2(
        math.sin(brng) * math.sin(d_r) * math.cos(lat1),
        math.cos(d_r) - math.sin(lat1) * math.sin(lat2)
    )
    return [round(math.degrees(lat2), 5), round(math.degrees(lon2), 5)]

def hitung_jarak_km(lat1, lon1, lat2, lon2):
    R = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.atan2(math.sqrt(a), math.sqrt(1 - a))

def hitung_bearing(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360) % 360

def buat_poligon_kerucut_asap(lat, lon, arah_tiup_deg, jarak_km, sudut_sebar=22.0):
    titik_poligon = [[lat, lon]]
    langkah = 7
    for i in range(langkah + 1):
        sudut = (arah_tiup_deg - sudut_sebar) + (2 * sudut_sebar * i / langkah)
        titik_poligon.append(geser_koordinat(lat, lon, jarak_km, sudut % 360))
    titik_poligon.append([lat, lon])
    return titik_poligon

def jalankan_pemodelan_asap():
    dt_wita = datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=8)))
    daftar_plume = []

    if os.path.exists(FILE_RIWAYAT):
        try:
            with open(FILE_RIWAYAT, "r") as f:
                raw_data = json.load(f)
        except Exception:
            raw_data = []
    else:
        raw_data = []

    hotspot_valid = [item for item in raw_data if isinstance(item, dict)] if isinstance(raw_data, list) else []

    # Ambil maksimal 30 titik terbaru agar kuota API tetap cepat
    for item in hotspot_valid[-30:]:
        lat = item.get("latitude")
        lon = item.get("longitude")
        if lat is None or lon is None:
            continue

        kecepatan_kmh, arah_datang = ambil_angin_saat_ini(lat, lon)
        if kecepatan_kmh is None:
            continue

        # Arah tiupan asap berlawanan 180 derajat dari arah datangnya angin
        arah_tiup = (arah_datang + 180.0) % 360.0
        frp = float(item.get("frp", 5.0) or 5.0)

        # Estimasi jangkauan plume (10 km - 35 km) berdasarkan kecepatan angin & intensitas api (FRP)
        jarak_jangkauan = round(max(10.0, min(35.0, (kecepatan_kmh * 1.1) + (frp * 0.15))), 1)
        poligon = buat_poligon_kerucut_asap(lat, lon, arah_tiup, jarak_jangkauan)

        # Cek kota yang berada di jalur sebaran asap (selisih sudut <= 25 derajat & dalam radius jangkauan)
        kota_terdampak = []
        for kota in TITIK_PERKOTAAN:
            jarak_kota = hitung_jarak_km(lat, lon, kota["lat"], kota["lon"])
            if jarak_kota <= jarak_jangkauan * 1.15:
                bearing_kota = hitung_bearing(lat, lon, kota["lat"], kota["lon"])
                selisih_sudut = abs((bearing_kota - arah_tiup + 180) % 360 - 180)
                if selisih_sudut <= 25.0:
                    kota_terdampak.append(f"{kota['nama']} (~{jarak_kota:.1f} km)")

        daftar_plume.append({
            "kabupaten": item.get("kabupaten", "Kalimantan Selatan"),
            "latitude": lat,
            "longitude": lon,
            "kecepatan_angin_kmh": kecepatan_kmh,
            "arah_tiup_derajat": round(arah_tiup, 1),
            "arah_kompas": arah_kompas(arah_tiup),
            "jangkauan_km": jarak_jangkauan,
            "kota_terdampak": kota_terdampak,
            "poligon": poligon
        })

    hasil = {
        "waktu_analisis": dt_wita.strftime("%d %b %Y, %H:%M WITA"),
        "jumlah_plume": len(daftar_plume),
        "data_plume": daftar_plume
    }

    with open(FILE_OUTPUT_ASAP, "w") as f:
        json.dump(hasil, f, indent=2)

    print(f"Pemodelan sebaran asap selesai: {len(daftar_plume)} trajektori dihitung.")

if __name__ == "__main__":
    jalankan_pemodelan_asap()

import os
import json
import math
import requests
import pandas as pd
import geopandas as gpd
from shapely.geometry import Point
from io import StringIO
from datetime import datetime, timezone, timedelta
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import contextily as ctx

NASA_MAP_KEY = os.environ.get("NASA_MAP_KEY")
WEBHOOK_ALARM = os.environ.get("WEBHOOK_ALARM")

AREA_KALSEL = "114.30,-4.20,116.65,-1.30"
FILE_RIWAYAT = "riwayat_hotspot.json"
FILE_GEOJSON = "batas_wilayah.geojson"

DAFTAR_SATELIT = [
    {"kode": "VIIRS_SNPP_NRT", "nama": "VIIRS (Suomi NPP)", "tipe": "viirs"},
    {"kode": "VIIRS_NOAA20_NRT", "nama": "VIIRS (NOAA-20)", "tipe": "viirs"},
    {"kode": "VIIRS_NOAA21_NRT", "nama": "VIIRS (NOAA-21)", "tipe": "viirs"},
    {"kode": "MODIS_NRT", "nama": "MODIS (Terra/Aqua)", "tipe": "modis"}
]

def muat_riwayat():
    if os.path.exists(FILE_RIWAYAT):
        with open(FILE_RIWAYAT, "r") as f:
            return json.load(f)
    return []

def simpan_riwayat(riwayat):
    with open(FILE_RIWAYAT, "w") as f:
        json.dump(riwayat[-500:], f, indent=2)

def konversi_arah_angin(derajat):
    arah = ["Utara", "Timur Laut", "Timur", "Tenggara", "Selatan", "Barat Daya", "Barat", "Barat Laut"]
    indeks = round(derajat / 45) % 8
    return arah[indeks]

def ambil_angin_lokal(lat, lon):
    try:
        url = f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}&current=wind_speed_10m,wind_direction_10m"
        res = requests.get(url, timeout=10).json()
        kecepatan = res["current"]["wind_speed_10m"]
        derajat = res["current"]["wind_direction_10m"]
        derajat_rambatan = (derajat + 180) % 360
        arah_rambatan = konversi_arah_angin(derajat_rambatan)
        return kecepatan, derajat, arah_rambatan
    except Exception:
        return 0, 0, "Tidak terdeteksi"

def deteksi_kabupaten(lat, lon, gdf_wilayah):
    if gdf_wilayah is None:
        return "Kalimantan Selatan"
    
    titik = Point(lon, lat)
    hasil = gdf_wilayah[gdf_wilayah.contains(titik)]
    
    if not hasil.empty:
        kandidat_kolom = ["WADMKK", "NAMOBJ", "KAB_KOTA", "NAME_2", "Kabupaten", "NAME"]
        for kol in kandidat_kolom:
            if kol in hasil.columns:
                return str(hasil.iloc[0][kol])
    return "Kalimantan Selatan (Area Perbatasan)"

def buat_peta_mini(lat, lon, nama_wilayah, derajat_angin, output_path="peta_alarm.png"):
    gdf_titik = gpd.GeoDataFrame(geometry=[Point(lon, lat)], crs="EPSG:4326").to_crs(epsg=3857)
    x, y = gdf_titik.geometry.x[0], gdf_titik.geometry.y[0]

    fig, ax = plt.subplots(figsize=(7, 5), dpi=150)
    
    buffer_m = 5000
    ax.set_xlim(x - buffer_m, x + buffer_m)
    ax.set_ylim(y - buffer_m, y + buffer_m)

    try:
        ctx.add_basemap(ax, source=ctx.providers.Esri.WorldImagery, zoom=13)
    except Exception:
        ctx.add_basemap(ax, source=ctx.providers.OpenStreetMap.Mapnik, zoom=13)

    if os.path.exists(FILE_GEOJSON):
        try:
            gdf_batas = gpd.read_file(FILE_GEOJSON).to_crs(epsg=3857)
            gdf_batas.boundary.plot(ax=ax, color="#FFD700", linewidth=1.5, linestyle="--")
        except Exception:
            pass

    ax.scatter(x, y, color="red", edgecolor="white", linewidth=2, s=180, zorder=5)
    ax.scatter(x, y, color="orange", alpha=0.35, s=900, zorder=4)

    rad = math.radians((derajat_angin + 180) % 360)
    dx = math.sin(rad) * 1800
    dy = math.cos(rad) * 1800
    ax.annotate("", xy=(x + dx, y + dy), xytext=(x, y),
                arrowprops=dict(facecolor="cyan", edgecolor="black", width=2.5, headwidth=9), zorder=6)

    ax.set_title(f"LOKASI TITIK PANAS: {nama_wilayah.upper()}\nKoordinat: {lat:.4f}, {lon:.4f} | Panah Biru: Arah Rambatan Angin",
                 fontsize=9.5, fontweight="bold", pad=10)
    ax.set_axis_off()
    
    plt.tight_layout()
    plt.savefig(output_path, bbox_inches="tight")
    plt.close(fig)

def jalankan_pemantauan():
    if not NASA_MAP_KEY or not WEBHOOK_ALARM:
        print("Error: NASA_MAP_KEY atau WEBHOOK_ALARM belum diatur di GitHub Secrets.")
        return

    kumpulan_df = []

    for sat in DAFTAR_SATELIT:
        url_nasa = f"https://firms.modaps.eosdis.nasa.gov/api/area/csv/{NASA_MAP_KEY}/{sat['kode']}/{AREA_KALSEL}/1"
        try:
            res = requests.get(url_nasa, timeout=20)
            if res.status_code == 200 and res.text.strip():
                df_sat = pd.read_csv(StringIO(res.text))
                if not df_sat.empty:
                    df_sat["sumber_satelit"] = sat["nama"]
                    df_sat["tipe_sensor"] = sat["tipe"]
                    kumpulan_df.append(df_sat)
            else:
                print(f"Peringatan pada {sat['nama']}: HTTP {res.status_code}")
        except Exception as e:
            print(f"Gagal mengakses {sat['nama']}: {e}")

    if not kumpulan_df:
        print("Aman: Tidak ada titik panas dari keempat satelit di Kalimantan Selatan dalam 24 jam terakhir.")
        return

    df = pd.concat(kumpulan_df, ignore_index=True)

    # Filter tingkat kepercayaan: VIIRS ('n' atau 'h') dan MODIS (confidence >= 60%)
    def validasi_kepercayaan(row):
        conf = str(row["confidence"]).strip().lower()
        if row["tipe_sensor"] == "viirs":
            return conf in ["n", "h"]
        else:
            try:
                return float(conf) >= 60.0
            except ValueError:
                return False

    df_valid = df[df.apply(validasi_kepercayaan, axis=1)].copy()
    if df_valid.empty:
        print("Tidak ada titik panas dengan tingkat kepercayaan sedang/tinggi.")
        return

    riwayat = muat_riwayat()
    gdf_wilayah = gpd.read_file(FILE_GEOJSON) if os.path.exists(FILE_GEOJSON) else None
    ada_data_baru = False

    for _, row in df_valid.iterrows():
        lat = round(float(row["latitude"]), 5)
        lon = round(float(row["longitude"]), 5)
        tgl = str(row["acq_date"])
        jam = str(row["acq_time"]).zfill(4)
        satelit_nama = row["sumber_satelit"]
        
        id_hotspot = f"{lat}_{lon}_{tgl}_{jam}_{row['tipe_sensor']}"
        if id_hotspot in riwayat:
            continue

        ada_data_baru = True
        riwayat.append(id_hotspot)

        dt_utc = datetime.strptime(f"{tgl} {jam}", "%Y-%m-%d %H%M").replace(tzinfo=timezone.utc)
        dt_wita = dt_utc.astimezone(timezone(timedelta(hours=8)))
        waktu_wita_str = dt_wita.strftime("%d %b %Y, %H:%M WITA")

        conf_raw = str(row["confidence"]).strip().lower()
        if row["tipe_sensor"] == "viirs":
            conf_label = "🔴 TINGGI (High)" if conf_raw == "h" else "🟠 SEDANG (Nominal)"
        else:
            nilai_conf = float(conf_raw)
            conf_label = f"🔴 TINGGI ({nilai_conf:.0f}%)" if nilai_conf >= 80 else f"🟠 SEDANG ({nilai_conf:.0f}%)"

        frp = row["frp"]
        nama_wilayah = deteksi_kabupaten(lat, lon, gdf_wilayah)
        kec_angin, derajat_angin, arah_rambatan = ambil_angin_lokal(lat, lon)
        gmaps_url = f"https://www.google.com/maps?q={lat},{lon}"

        file_peta = "peta_alarm.png"
        buat_peta_mini(lat, lon, nama_wilayah, derajat_angin, file_peta)

        embed = {
            "title": f"🔥 DETEKSI TITIK PANAS BARU — {nama_wilayah.upper()}",
            "color": 15158332,
            "fields": [
                {"name": "📍 Wilayah Administrasi", "value": f"**{nama_wilayah}**", "inline": True},
                {"name": "🛰️ Satelit & Sensor", "value": f"`{satelit_nama}`", "inline": True},
                {"name": "🎯 Tingkat Kepercayaan", "value": conf_label, "inline": True},
                {"name": "💥 Energi Api (FRP)", "value": f"`{frp} MW`", "inline": True},
                {"name": "🌐 Koordinat (Lat, Lon)", "value": f"`{lat}, {lon}`", "inline": True},
                {"name": "🕒 Waktu Pantau Satelit", "value": waktu_wita_str, "inline": True},
                {"name": "💨 Angin & Arah Rambatan", "value": f"`{kec_angin} km/j` menuju **{arah_rambatan}**", "inline": False},
                {"name": "🗺️ Navigasi Lapangan", "value": f"[Buka Titik Lokasi di Google Maps]({gmaps_url})", "inline": False}
            ],
            "image": {"url": f"attachment://{file_peta}"},
            "footer": {"text": "Sumber: NASA FIRMS (Multi-Satelit) & Open-Meteo • EWS Karhutla Kalsel"}
        }

        payload = {
            "username": "ALARM KARHUTLA KALSEL",
            "content": f"@everyone 🚨 **PERINGATAN DINI TITIK PANAS TERDETEKSI DI {nama_wilayah.upper()}!**",
            "embeds": [embed]
        }

        with open(file_peta, "rb") as img:
            response_discord = requests.post(
                WEBHOOK_ALARM,
                data={"payload_json": json.dumps(payload)},
                files={"file": (file_peta, img, "image/png")},
                timeout=20
            )

        if response_discord.status_code in [200, 204]:
            print(f"Alarm terkirim untuk titik {lat}, {lon} ({satelit_nama})")
        else:
            print(f"Gagal mengirim alarm: {response_discord.text}")

    if ada_data_baru:
        simpan_riwayat(riwayat)
    else:
        print("Tidak ada titik panas baru sejak pengecekan terakhir.")

if __name__ == "__main__":
    jalankan_pemantauan()

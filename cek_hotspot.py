import os
import json
import math
import requests
import numpy as np
import pandas as pd
import geopandas as gpd
from shapely.geometry import Point
from sklearn.cluster import DBSCAN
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

# Jalur file spasial opsional di folder data_spasial/
FILE_KABUPATEN = "data_spasial/batas_kabupaten.geojson"
FILE_GAMBUT = "data_spasial/batas_gambut.geojson"
FILE_KAWASAN = "data_spasial/kawasan_hutan.geojson"

DAFTAR_SATELIT = [
    {"kode": "VIIRS_SNPP_NRT", "nama": "VIIRS (Suomi NPP)", "tipe": "viirs"},
    {"kode": "VIIRS_NOAA20_NRT", "nama": "VIIRS (NOAA-20)", "tipe": "viirs"},
    {"kode": "VIIRS_NOAA21_NRT", "nama": "VIIRS (NOAA-21)", "tipe": "viirs"},
    {"kode": "MODIS_NRT", "nama": "MODIS (Terra/Aqua)", "tipe": "modis"}
]

def muat_riwayat():
    if os.path.exists(FILE_RIWAYAT):
        with open(FILE_RIWAYAT, "r") as f:
            try:
                data = json.load(f)
                return data if isinstance(data, list) else []
            except Exception:
                return []
    return []

def simpan_riwayat(riwayat):
    with open(FILE_RIWAYAT, "w") as f:
        json.dump(riwayat[-1000:], f, indent=2)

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

def muat_layer_spasial(path_file):
    if os.path.exists(path_file):
        try:
            gdf = gpd.read_file(path_file)
            if gdf.crs != "EPSG:4326":
                gdf = gdf.to_crs("EPSG:4326")
            return gdf
        except Exception as e:
            print(f"Gagal memuat {path_file}: {e}")
    return None

def cek_overlay_spasial(lat, lon, gdf_kab, gdf_gambut, gdf_kawasan):
    titik = Point(lon, lat)
    
    # 1. Cek Kabupaten/Kota
    nama_kab = "Kalimantan Selatan"
    if gdf_kab is not None:
        hasil_kab = gdf_kab[gdf_kab.contains(titik)]
        if not hasil_kab.empty:
            for kol in ["WADMKK", "NAMOBJ", "KAB_KOTA", "NAME_2", "Kabupaten", "NAME"]:
                if kol in hasil_kab.columns:
                    nama_kab = str(hasil_kab.iloc[0][kol])
                    break

    # 2. Cek Lahan Gambut (KHG)
    status_gambut = "Tanah Mineral / Non-Gambut"
    is_gambut = False
    if gdf_gambut is not None:
        hasil_gambut = gdf_gambut[gdf_gambut.contains(titik)]
        if not hasil_gambut.empty:
            is_gambut = True
            nama_khg = ""
            for kol in ["NAMA_KHG", "NAMOBJ", "KHG", "NAME"]:
                if kol in hasil_gambut.columns:
                    nama_khg = f" ({hasil_gambut.iloc[0][kol]})"
                    break
            status_gambut = f"⚠️ LAHAN GAMBUT{nama_khg}"

    # 3. Cek Fungsi Kawasan Hutan
    status_kawasan = "Tidak terdefinisi (Unggah kawasan_hutan.geojson)"
    if gdf_kawasan is not None:
        hasil_kaw = gdf_kawasan[gdf_kawasan.contains(titik)]
        if not hasil_kaw.empty:
            for kol in ["FUNGSI", "KAWASAN", "NAMOBJ", "REMARK", "NAME"]:
                if kol in hasil_kaw.columns:
                    status_kawasan = str(hasil_kaw.iloc[0][kol])
                    break
        else:
            status_kawasan = "Areal Penggunaan Lain (APL)"

    return nama_kab, is_gambut, status_gambut, status_kawasan

def buat_peta_klaster(df_klaster, nama_wilayah, derajat_angin, gdf_kab, gdf_gambut, output_path="peta_alarm.png"):
    gdf_pts = gpd.GeoDataFrame(
        df_klaster,
        geometry=gpd.points_from_xy(df_klaster["longitude"], df_klaster["latitude"]),
        crs="EPSG:4326"
    ).to_crs(epsg=3857)

    cx = gdf_pts.geometry.x.mean()
    cy = gdf_pts.geometry.y.mean()

    # Sesuaikan zoom otomatis berdasarkan sebaran klaster (minimal 5 km)
    bentang_x = (gdf_pts.geometry.x.max() - gdf_pts.geometry.x.min()) / 2
    bentang_y = (gdf_pts.geometry.y.max() - gdf_pts.geometry.y.min()) / 2
    buffer_m = max(5000, bentang_x + 3000, bentang_y + 3000)

    fig, ax = plt.subplots(figsize=(7, 5), dpi=150)
    ax.set_xlim(cx - buffer_m, cx + buffer_m)
    ax.set_ylim(cy - buffer_m, cy + buffer_m)

    try:
        ctx.add_basemap(ax, source=ctx.providers.Esri.WorldImagery, zoom=13)
    except Exception:
        ctx.add_basemap(ax, source=ctx.providers.OpenStreetMap.Mapnik, zoom=13)

    # Gambar poligon gambut jika ada
    if gdf_gambut is not None:
        try:
            gdf_gambut.to_crs(epsg=3857).plot(ax=ax, facecolor="#8B4513", edgecolor="#FFA500", alpha=0.25, linewidth=1.2)
        except Exception:
            pass

    # Gambar batas kabupaten jika ada
    if gdf_kab is not None:
        try:
            gdf_kab.to_crs(epsg=3857).boundary.plot(ax=ax, color="#FFD700", linewidth=1.5, linestyle="--")
        except Exception:
            pass

    # Gambar seluruh titik api dalam klaster
    ax.scatter(gdf_pts.geometry.x, gdf_pts.geometry.y, color="orange", alpha=0.35, s=850, zorder=4)
    ax.scatter(gdf_pts.geometry.x, gdf_pts.geometry.y, color="red", edgecolor="white", linewidth=1.8, s=160, zorder=5)

    # Panah arah rambatan angin dari pusat klaster
    rad = math.radians((derajat_angin + 180) % 360)
    panjang_panah = buffer_m * 0.36
    dx = math.sin(rad) * panjang_panah
    dy = math.cos(rad) * panjang_panah
    ax.annotate("", xy=(cx + dx, cy + dy), xytext=(cx, cy),
                arrowprops=dict(facecolor="cyan", edgecolor="black", width=2.5, headwidth=9), zorder=6)

    jumlah_titik = len(df_klaster)
    lat_pusat = df_klaster["latitude"].mean()
    lon_pusat = df_klaster["longitude"].mean()
    
    judul = f"DETEKSI {jumlah_titik} TITIK PANAS — {nama_wilayah.upper()}" if jumlah_titik > 1 else f"LOKASI TITIK PANAS — {nama_wilayah.upper()}"
    ax.set_title(f"{judul}\nPusat Koordinat: {lat_pusat:.4f}, {lon_pusat:.4f} | Panah Biru: Arah Rambatan Angin",
                 fontsize=9, fontweight="bold", pad=10)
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
        except Exception as e:
            print(f"Gagal mengakses {sat['nama']}: {e}")

    if not kumpulan_df:
        print("Aman: Tidak ada titik panas dari keempat satelit di Kalimantan Selatan dalam 24 jam terakhir.")
        return

    df = pd.concat(kumpulan_df, ignore_index=True)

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
    id_tercatat = {item["id"] if isinstance(item, dict) else item for item in riwayat}

    gdf_kab = muat_layer_spasial(FILE_KABUPATEN)
    gdf_gambut = muat_layer_spasial(FILE_GAMBUT)
    gdf_kawasan = muat_layer_spasial(FILE_KAWASAN)

    baris_baru = []
    for _, row in df_valid.iterrows():
        lat = round(float(row["latitude"]), 5)
        lon = round(float(row["longitude"]), 5)
        tgl = str(row["acq_date"])
        jam = str(row["acq_time"]).zfill(4)
        id_hs = f"{lat}_{lon}_{tgl}_{jam}_{row['tipe_sensor']}"

        if id_hs in id_tercatat:
            continue

        dt_utc = datetime.strptime(f"{tgl} {jam}", "%Y-%m-%d %H%M").replace(tzinfo=timezone.utc)
        dt_wita = dt_utc.astimezone(timezone(timedelta(hours=8)))
        waktu_wita_str = dt_wita.strftime("%d %b %Y, %H:%M WITA")

        nama_kab, is_gambut, status_gambut, status_kawasan = cek_overlay_spasial(lat, lon, gdf_kab, gdf_gambut, gdf_kawasan)

        catatan = {
            "id": id_hs,
            "latitude": lat,
            "longitude": lon,
            "tanggal": tgl,
            "waktu_wita": waktu_wita_str,
            "satelit": row["sumber_satelit"],
            "tipe_sensor": row["tipe_sensor"],
            "confidence": str(row["confidence"]),
            "frp": float(row["frp"]),
            "kabupaten": nama_kab,
            "is_gambut": is_gambut,
            "status_gambut": status_gambut,
            "status_kawasan": status_kawasan
        }
        riwayat.append(catatan)
        id_tercatat.add(id_hs)
        baris_baru.append(catatan)

    if not baris_baru:
        print("Tidak ada titik panas baru sejak pengecekan terakhir.")
        return

    df_baru = pd.DataFrame(baris_baru)

    # Pengelompokan klaster spasial (DBSCAN radius ~3 km = 0.027 derajat)
    coords_rad = np.radians(df_baru[["latitude", "longitude"]].values)
    kms_per_radian = 6371.0088
    epsilon = 3.0 / kms_per_radian
    db = DBSCAN(eps=epsilon, min_samples=1, algorithm="ball_tree", metric="haversine").fit(coords_rad)
    df_baru["cluster"] = db.labels_

    for cluster_id, grup in df_baru.groupby("cluster"):
        jumlah = len(grup)
        lat_pusat = round(grup["latitude"].mean(), 5)
        lon_pusat = round(grup["longitude"].mean(), 5)
        frp_maks = grup["frp"].max()
        waktu_terbaru = grup["waktu_wita"].iloc[-1]
        satelit_unik = ", ".join(grup["satelit"].unique())

        # Ambil atribut spasial dari titik dengan FRP tertinggi di klaster tersebut
        titik_utama = grup.loc[grup["frp"].idxmax()]
        nama_wilayah = titik_utama["kabupaten"]
        ada_gambut = grup["is_gambut"].any()
        status_gambut_str = titik_utama["status_gambut"]
        status_kawasan_str = titik_utama["status_kawasan"]

        kec_angin, derajat_angin, arah_rambatan = ambil_angin_lokal(lat_pusat, lon_pusat)
        gmaps_url = f"https://www.google.com/maps?q={lat_pusat},{lon_pusat}"

        file_peta = "peta_alarm.png"
        buat_peta_klaster(grup, nama_wilayah, derajat_angin, gdf_kab, gdf_gambut, file_peta)

        if jumlah > 1:
            judul_embed = f"🔥 KLASTER KEBAKARAN ({jumlah} TITIK API) — {nama_wilayah.upper()}"
        else:
            judul_embed = f"🔥 DETEKSI TITIK PANAS BARU — {nama_wilayah.upper()}"

        # Warna merah gelap jika lahan gambut, merah terang jika non-gambut
        warna_embed = 10038562 if ada_gambut else 15158332
        header_pesan = f"@everyone 🚨 **PERINGATAN PRIORITAS TINGGI (LAHAN GAMBUT) DI {nama_wilayah.upper()}!**" if ada_gambut else f"@everyone 🚨 **PERINGATAN DINI TITIK PANAS TERDETEKSI DI {nama_wilayah.upper()}!**"

        fields = [
            {"name": "📍 Wilayah Administrasi", "value": f"**{nama_wilayah}**", "inline": True},
            {"name": "🌱 Tipe Lahan", "value": f"**{status_gambut_str}**", "inline": True},
            {"name": "💥 Energi Api Maks (FRP)", "value": f"`{frp_maks} MW` ({jumlah} titik)", "inline": True},
            {"name": "🛰️ Satelit Pendeteksi", "value": f"`{satelit_unik}`", "inline": True},
            {"name": "🌐 Koordinat Pusat", "value": f"`{lat_pusat}, {lon_pusat}`", "inline": True},
            {"name": "🕒 Waktu Pantau", "value": waktu_terbaru, "inline": True},
            {"name": "💨 Angin & Arah Rambatan", "value": f"`{kec_angin} km/j` menuju **{arah_rambatan}**", "inline": False},
            {"name": "🗺️ Navigasi Lapangan", "value": f"[Buka Pusat Titik di Google Maps]({gmaps_url})", "inline": False}
        ]

        if gdf_kawasan is not None:
            fields.insert(2, {"name": "🌲 Status Kawasan", "value": status_kawasan_str, "inline": True})

        embed = {
            "title": judul_embed,
            "color": warna_embed,
            "fields": fields,
            "image": {"url": f"attachment://{file_peta}"},
            "footer": {"text": "Sumber: NASA FIRMS (Multi-Satelit) & Open-Meteo • EWS Karhutla Kalsel"}
        }

        payload = {
            "username": "ALARM KARHUTLA KALSEL",
            "content": header_pesan,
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
            print(f"Alarm klaster terkirim: {jumlah} titik di {nama_wilayah}")
        else:
            print(f"Gagal mengirim alarm: {response_discord.text}")

    simpan_riwayat(riwayat)

if __name__ == "__main__":
    jalankan_pemantauan()

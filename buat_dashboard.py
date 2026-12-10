import os
import json
import math
import requests
import geopandas as gpd
import folium
from folium.plugins import MarkerCluster, Fullscreen
from datetime import datetime, timezone, timedelta

FILE_RIWAYAT = "riwayat_hotspot.json"
FILE_PREDIKSI = "prediksi_risiko.json"
FILE_OUTPUT_HTML = "index.html"

FILE_KABUPATEN = "data_spasial/batas_kabupaten.geojson"
FILE_GAMBUT = "data_spasial/batas_gambut.geojson"

TITIK_PANTAU_UDARA = [
    {"nama": "Kota Banjarmasin", "lat": -3.3194, "lon": 114.5908},
    {"nama": "Kota Banjarbaru", "lat": -3.4425, "lon": 114.7625},
    {"nama": "Martapura (Kab. Banjar)", "lat": -3.4106, "lon": 114.8475},
    {"nama": "Pelaihari (Kab. Tanah Laut)", "lat": -3.7989, "lon": 114.7736},
    {"nama": "Kandangan (Kab. Hulu Sungai Selatan)", "lat": -2.7833, "lon": 115.2667}
]

def muat_geojson_wgs84(path_file):
    if not os.path.exists(path_file):
        return None
    gdf = gpd.read_file(path_file)
    if gdf.crs is None:
        gdf = gdf.set_crs(epsg=32750)
    if gdf.crs.to_epsg() != 4326:
        gdf = gdf.to_crs(epsg=4326)
    return gdf

def muat_json(path_file, default_val):
    if os.path.exists(path_file):
        try:
            with open(path_file, "r") as f:
                return json.load(f)
        except Exception:
            return default_val
    return default_val

def ambil_status_udara(lat, lon):
    url = (
        "https://air-quality-api.open-meteo.com/v1/air-quality?"
        f"latitude={lat}&longitude={lon}&hourly=pm2_5,pm10,carbon_monoxide&forecast_days=1"
    )
    for _ in range(2):
        try:
            res = requests.get(url, timeout=15).json()
            hourly = res.get("hourly", {})
            pm25_list = [v for v in hourly.get("pm2_5", []) if v is not None]
            pm10_list = [v for v in hourly.get("pm10", []) if v is not None]
            co_list = [v for v in hourly.get("carbon_monoxide", []) if v is not None]

            if pm25_list:
                dt_utc = datetime.now(timezone.utc)
                idx = min(dt_utc.hour, len(pm25_list) - 1)
                pm25 = float(pm25_list[idx])
                pm10 = float(pm10_list[idx]) if pm10_list else 0.0
                co = float(co_list[idx]) if co_list else 0.0

                if pm25 <= 15.5:
                    return pm25, pm10, co, "BAIK", "green"
                elif pm25 <= 55.4:
                    return pm25, pm10, co, "SEDANG", "blue"
                elif pm25 <= 150.4:
                    return pm25, pm10, co, "TIDAK SEHAT", "orange"
                else:
                    return pm25, pm10, co, "SANGAT TIDAK SEHAT", "red"
        except Exception:
            continue
    return 0, 0, 0, "Tidak tersedia", "gray"

def ambil_angin_hotspot(lat, lon):
    url = (
        "https://api.open-meteo.com/v1/forecast?"
        f"latitude={lat}&longitude={lon}&current=wind_speed_10m,wind_direction_10m"
    )
    for _ in range(2):
        try:
            res = requests.get(url, timeout=12).json()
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

def bangun_peta_web():
    dt_wita = datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=8)))
    waktu_update_str = dt_wita.strftime("%d %b %Y, %H:%M WITA")

    data_prediksi = muat_json(FILE_PREDIKSI, {})
    wilayah_prediksi = data_prediksi.get("wilayah", {}) if isinstance(data_prediksi, dict) else {}
    tgl_prediksi = data_prediksi.get("tanggal_prediksi", "Besok") if isinstance(data_prediksi, dict) else "Besok"

    peta = folium.Map(
        location=[-3.05, 115.35],
        zoom_start=8,
        tiles=None,
        control_scale=True
    )

    folium.TileLayer(
        tiles="OpenStreetMap",
        name="Peta Jalan (OpenStreetMap)",
        overlay=False,
        control=True
    ).add_to(peta)

    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        attr="Esri World Imagery",
        name="Citra Satelit (Esri)",
        overlay=False,
        control=True
    ).add_to(peta)

    folium.TileLayer(
        tiles="CartoDB dark_matter",
        name="Mode Gelap (CartoDB Dark)",
        overlay=False,
        control=True
    ).add_to(peta)

    Fullscreen(position="topright").add_to(peta)

    # 1. Layer Prediksi Kerawanan Titik Api per Kabupaten (Choropleth)
    gdf_kab = muat_geojson_wgs84(FILE_KABUPATEN)
    if gdf_kab is not None:
        try:
            kolom_nama = "KAB" if "KAB"

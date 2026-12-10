import os
import json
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

    gdf_kab = muat_geojson_wgs84(FILE_KABUPATEN)
    if gdf_kab is not None:
        try:
            kolom_nama = "KAB" if "KAB" in gdf_kab.columns else gdf_kab.columns[0]

            def ambil_info(nama, field, default):
                info = wilayah_prediksi.get(str(nama).strip(), {})
                return info.get(field, default)

            gdf_kab["info_risiko"] = gdf_kab[kolom_nama].apply(
                lambda n: f"{ambil_info(n, 'kategori', 'N/A')} ({ambil_info(n, 'probabilitas', 0)}%)"
            )
            gdf_kab["info_cuaca"] = gdf_kab[kolom_nama].apply(
                lambda n: (
                    f"Suhu Max {ambil_info(n, 'suhu_max', '-')}°C | "
                    f"RH Min {ambil_info(n, 'kelembapan_min', '-')}% | "
                    f"Hujan {ambil_info(n, 'hujan_mm', '-')} mm"
                )
            )
            gdf_kab["warna_risiko"] = gdf_kab[kolom_nama].apply(
                lambda n: ambil_info(n, "warna", "#FF6F00")
            )

            folium.GeoJson(
                gdf_kab,
                name=f"Prediksi Kerawanan Titik Api ({tgl_prediksi})",
                style_function=lambda feature: {
                    "fillColor": feature["properties"].get("warna_risiko", "#FF6F00"),
                    "fillOpacity": 0.35,
                    "color": "#37474F",
                    "weight": 1.8,
                    "dashArray": "5, 3"
                },
                highlight_function=lambda feature: {
                    "weight": 3,
                    "fillOpacity": 0.55
                },
                tooltip=folium.GeoJsonTooltip(
                    fields=[kolom_nama, "info_risiko", "info_cuaca"],
                    aliases=["Wilayah:", "Potensi Karhutla:", "Prakiraan Besok:"],
                    style="font-family: Arial, sans-serif; font-size: 12px; padding: 8px;"
                )
            ).add_to(peta)
        except Exception as e:
            print(f"Gagal memuat layer prediksi kabupaten di web: {e}")

    gdf_gambut = muat_geojson_wgs84(FILE_GAMBUT)
    if gdf_gambut is not None:
        try:
            folium.GeoJson(
                gdf_gambut,

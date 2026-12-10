import os
import json
import requests
import geopandas as gpd
import folium
from folium.plugins import MarkerCluster, Fullscreen
from datetime import datetime, timezone, timedelta

FILE_RIWAYAT = "riwayat_hotspot.json"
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

def muat_riwayat():
    if os.path.exists(FILE_RIWAYAT):
        try:
            with open(FILE_RIWAYAT, "r") as f:
                data = json.load(f)
            return [item for item in data if isinstance(item, dict)]
        except Exception:
            return []
    return []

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

    peta = folium.Map(
        location=[-3.05, 115.35],
        zoom_start=8,
        tiles=None,
        control_scale=True
    )

    folium.TileLayer(
        tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        attr="Esri World Imagery",
        name="Citra Satelit (Esri)",
        overlay=False,
        control=True
    ).add_to(peta)

    folium.TileLayer(
        tiles="OpenStreetMap",
        name="Peta Jalan (OpenStreetMap)",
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
            folium.GeoJson(
                gdf_kab,
                name="Batas Kabupaten/Kota",
                style_function=lambda x: {
                    "fillColor": "#FF6F00",
                    "fillOpacity": 0.05,
                    "color": "#FF6F00",
                    "weight": 2.2,
                    "dashArray": "6, 4"
                },
                tooltip=folium.GeoJsonTooltip(
                    fields=["KAB"],
                    aliases=["Wilayah:"]
                ) if "KAB" in gdf_kab.columns else None
            ).add_to(peta)
        except Exception as e:
            print(f"Gagal memuat layer kabupaten di web: {e}")

    gdf_gambut = muat_geojson_wgs84(FILE_GAMBUT)
    if gdf_gambut is not None:
        try:
            folium.GeoJson(
                gdf_gambut,
                name="Kesatuan Hidrologis Gambut (KHG)",
                style_function=lambda x: {
                    "fillColor": "#8B4513",
                    "color": "#D84315",
                    "weight": 1.2,
                    "fillOpacity": 0.25
                }
            ).add_to(peta)
        except Exception as e:
            print(f"Gagal memuat layer gambut di web: {e}")

    grup_hotspot = folium.FeatureGroup(name="Titik Panas (Hotspot Satelit)", show=True)
    klaster_marker = MarkerCluster().add_to(grup_hotspot)

    data_hotspot = muat_riwayat()
    jumlah_gambut = 0

    for item in data_hotspot:
        lat = item.get("latitude")
        lon = item.get("longitude")
        if lat is None or lon is None:
            continue

        is_gambut = item.get("is_gambut", False)
        if is_gambut:
            jumlah_gambut += 1

        warna_ikon = "darkred" if is_gambut else "red"
        baris_popup_hs = [
            '<div style="font-family: Arial, sans-serif; font-size: 12px; width: 230px;">',
            '<h4 style="margin:0 0 6px 0; color:#B71C1C;">Detail Titik Panas</h4>',
            f'<b>Wilayah:</b> {item.get("kabupaten", "Kalimantan Selatan")}<br>',
            f'<b>Tipe Lahan:</b> {item.get("status_gambut", "-")}<br>',
            f'<b>Waktu:</b> {item.get("waktu_wita", "-")}<br>',
            f'<b>Satelit:</b> {item.get("satelit", "-")}<br>',
            f'<b>Energi Api (FRP):</b> {item.get("frp", 0)} MW<br>',
            f'<b>Koordinat:</b> {lat}, {lon}<br>',
            '<hr style="margin:6px 0;">',
            f'<a href="https://www.google.com/maps?q={lat},{lon}" target="_blank">Buka di Google Maps</a>',
            '</div>'
        ]
        popup_html = "".join(baris_popup_hs)

        folium.Marker(
            location=[lat, lon],
            popup=folium.Popup(popup_html, max_width=260),
            icon=folium.Icon(color=warna_ikon, icon="fire", prefix="fa")
        ).add_to(klaster_marker)

    grup_hotspot.add_to(peta)

    grup_udara = folium.FeatureGroup(name="Kualitas Udara Perkotaan (PM2.5)", show=True)
    for kota in TITIK_PANTAU_UDARA:
        pm25, pm10, co, status_str, warna_kota = ambil_status_udara(kota["lat"], kota["lon"])
        baris_popup_udara = [
            '<div style="font-family: Arial, sans-serif; font-size: 12px; width: 210px;">',
            f'<h4 style="margin:0 0 6px 0; color:#1565C0;">{kota["nama"]}</h4>',
            f'<b>Status Udara:</b> {status_str}<br>',
            f'<b>PM2.5:</b> {pm25:.1f} ug/m3<br>',
            f'<b>PM10:</b> {pm10:.1f} ug/m3<br>',
            f'<b>Karbon Monoksida (CO):</b> {co:.0f} ug/m3',
            '</div>'
        ]
        popup_udara = "".join(baris_popup_udara)

        folium.Marker(
            location=[kota["lat"], kota["lon"]],
            popup=folium.Popup(popup_udara, max_width=240),
            icon=folium.Icon(color=warna_kota, icon="cloud", prefix="fa")
        ).add_to(grup_udara)

    grup_udara.add_to(peta)

    total_tercatat = len(data_hotspot)
    baris_panel = [
        '<div style="position: fixed; top: 12px; left: 55px; z-index: 9999; ',
        'background-color: rgba(20, 24, 31, 0.90); color: #FFFFFF; padding: 12px 16px; ',
        'border-radius: 8px; border-left: 5px solid #E53935; ',
        'font-family: Segoe UI, Arial, sans-serif; box-shadow: 0 4px 12px rgba(0,0,0,0.4); max-width: 330px;">',
        '<div style="font-size: 14px; font-weight: bold;">EWS KARHUTLA KALIMANTAN SELATAN</div>',
        f'<div style="font-size: 11px; color: #B0BEC5; margin-top: 3px;">Pembaruan Terakhir: <b>{waktu_update_str}</b></div>',
        '<div style="margin-top: 8px; font-size: 12px; display: flex; gap: 12px;">',
        f'<span>Riwayat Titik: <b>{total_tercatat}</b></span>',
        f'<span>Lahan Gambut: <b>{jumlah_gambut}</b></span>',
        '</div>',
        '<div style="font-size: 10px; color: #90A4AE; margin-top: 6px;">Sumber: NASA FIRMS (VIIRS/MODIS) & Open-Meteo</div>',
        '</div>'
    ]
    panel_info = "".join(baris_panel)
    peta.get_root().html.add_child(folium.Element(panel_info))

    folium.LayerControl(collapsed=False).add_to(peta)
    peta.save(FILE_OUTPUT_HTML)
    print(f"Dashboard web interaktif berhasil diperbarui: {FILE_OUTPUT_HTML}")

if __name__ == "__main__":
    bangun_peta_web()

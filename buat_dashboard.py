import os
import json
import requests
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

def muat_riwayat():
    if not os.path.exists(FILE_RIWAYAT):
        return []
    try:
        with open(FILE_RIWAYAT, "r") as f:
            data = json.load(f)
        return [item for item in data if isinstance(item, dict)]
    except Exception:
        return []

def ambil_status_udara(lat, lon):
    try:
        url = (
            f"https://air-quality-api.open-meteo.com/v1/air-quality?"
            f"latitude={lat}&longitude={lon}¤t=pm2_5,pm10,carbon_monoxide"
        )
        res = requests.get(url, timeout=10).json()
        curr = res["current"]
        pm25 = float(curr.get("pm2_5", 0))
        pm10 = float(curr.get("pm10", 0))
        co = float(curr.get("carbon_monoxide", 0))

        if pm25 <= 15.5:
            return pm25, pm10, co, "BAIK", "green"
        elif pm25 <= 55.4:
            return pm25, pm10, co, "SEDANG", "blue"
        elif pm25 <= 150.4:
            return pm25, pm10, co, "TIDAK SEHAT", "orange"
        else:
            return pm25, pm10, co, "SANGAT TIDAK SEHAT", "red"
    except Exception:
        return 0, 0, 0, "Tidak tersedia", "gray"

def bangun_peta_web():
    dt_wita = datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=8)))
    waktu_update_str = dt_wita.strftime("%d %b %Y, %H:%M WITA")

    # Pusat peta di Kalimantan Selatan
    peta = folium.Map(
        location=[-3.05, 115.35],
        zoom_start=8,
        tiles=None,
        control_scale=True
    )

    # Pilihan Basemap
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

    # Layer Opsional 1: Batas Kabupaten/Kota
    if os.path.exists(FILE_KABUPATEN):
        try:
            folium.GeoJson(
                FILE_KABUPATEN,
                name="Batas Kabupaten/Kota",
                style_function=lambda x: {
                    "fillColor": "transparent",
                    "color": "#FFD700",
                    "weight": 1.5,
                    "dashArray": "5, 5"
                }
            ).add_to(peta)
        except Exception as e:
            print(f"Gagal memuat layer kabupaten di web: {e}")

    # Layer Opsional 2: Lahan Gambut (KHG)
    if os.path.exists(FILE_GAMBUT):
        try:
            folium.GeoJson(
                FILE_GAMBUT,
                name="Kesatuan Hidrologis Gambut (KHG)",
                style_function=lambda x: {
                    "fillColor": "#8B4513",
                    "color": "#FFA500",
                    "weight": 1,
                    "fillOpacity": 0.25
                }
            ).add_to(peta)
        except Exception as e:
            print(f"Gagal memuat layer gambut di web: {e}")

    # Layer 3: Titik Panas (Hotspot)
    grup_hotspot = folium.FeatureGroup(name="🔥 Titik Panas (Hotspot Satelit)", show=True)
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
        popup_html = f"""
        <div style="font-family: Arial, sans-serif; font-size: 12px; width: 230px;">
            <h4 style="margin:0 0 6px 0; color:#B71C1C;">🔥 Detail Titik Panas</h4>
            <b>Wilayah:</b> {item.get('kabupaten', 'Kalimantan Selatan')}<br>
            <b>Tipe Lahan:</b> {item.get('status_gambut', '-')}<br>
            <b>Waktu:</b> {item.get('waktu_wita', '-')}<br>
            <b>Satelit:</b> {item.get('satelit', '-')}<br>
            <b>Energi Api (FRP):</b> {item.get('frp', 0)} MW<br>
            <b>Koordinat:</b> {lat}, {lon}<br>
            <hr style="margin:6px 0;">
            <a href="https://www.google.com/maps?q={lat},{lon}" target="_blank">Buka di Google Maps ↗</a>
        </div>
        """
        folium.Marker(
            location=[lat, lon],
            popup=folium.Popup(popup_html, max_width=260),
            icon=folium.Icon(color=warna_ikon, icon="fire", prefix="fa")
        ).add_to(klaster_marker)

    grup_hotspot.add_to(peta)

    # Layer 4: Pemantauan Kualitas Udara Perkotaan
    grup_udara = folium.FeatureGroup(name="🍃 Kualitas Udara Perkotaan (PM2.5)", show=True)
    for kota in TITIK_PANTAU_UDARA:
        pm25, pm10, co, status_str, warna_kota = ambil_status_udara(kota["lat"], kota["lon"])
        popup_udara = f"""
        <div style="font-family: Arial, sans-serif; font-size: 12px; width: 210px;">
            <h4 style="margin:0 0 6px 0; color:#1565C0;">🍃 {kota['nama']}</h4>
            <b>Status Udara:</b> {status_str}<br>
            <b>PM2.5:</b> {pm25:.1f} µg/m³<br>
            <b>PM10:</b> {pm10:.1f} µg/m³<br>
            <b>Karbon Monoksida (CO):</b> {co:.0f} µg/m³
        </div>
        """
        folium.Marker(
            location=[kota["lat"], kota["lon"]],
            popup=folium.Popup(popup_udara, max_width=240),
            icon=folium.Icon(color=warna_kota, icon="cloud", prefix="fa")
        ).add_to(grup_udara)

    grup_udara.add_to(peta)

    # Panel Informasi Melayang (Header Dashboard)
    total_tercatat = len(data_hotspot)
    panel_info = f"""
    <div style="
        position: fixed;
        top: 12px; left: 55px; z-index: 9999;
        background-color: rgba(20, 24, 31, 0.90);
        color: #FFFFFF;
        padding: 12px 16px;
        border-radius: 8px;
        border-left: 5px solid #E53935;
        font-family: 'Segoe UI', Arial, sans-serif;
        box-shadow: 0 4px 12px rgba(0,0,0,0.4);
        max-width: 330px;
    ">
        <div style="font-size: 14px; font-weight: bold; letter-spacing: 0.3px;">
            🛰️ EWS KARHUTLA KALIMANTAN SELATAN
        </div>
        <div style="font-size: 11px; color: #B0BEC5; margin-top: 3px;">
            Pembaruan Terakhir: <b>{waktu_update_str}</b>
        </div>
        <div style="margin-top: 8px; font-size: 12px; display: flex; gap: 12px;">
            <span>🔥 Riwayat Titik: <b>{total_tercatat}</b></span>
            <span>🌱 Lahan Gambut: <b>{jumlah_gambut}</b></span>
        </div>
        <div style="font-size: 10px; color: #90A4AE; margin-top: 6px;">
            Sumber: NASA FIRMS (VIIRS/MODIS) & Open-Meteo
        </div>
    </div>
    """
    peta.get_root().html.add_child(folium.Element(panel_info))

    folium.LayerControl(collapsed=False).add_to(peta)
    peta.save(FILE_OUTPUT_HTML)
    print(f"Dashboard web interaktif berhasil diperbarui: {FILE_OUTPUT_HTML}")

if __name__ == "__main__":
    bangun_peta_web()

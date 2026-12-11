import os
import json
import math
import requests
import pandas as pd
import geopandas as gpd
import folium
from folium.plugins import MarkerCluster, Fullscreen, HeatMap
from datetime import datetime, timezone, timedelta

FILE_RIWAYAT = "riwayat_hotspot.json"
FILE_CSV_HIST = "data_hotspot_kalsel.csv"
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

def ambil_data_hujan_dan_angin(lat, lon, ambang_kering_mm=0.5):
    url = (
        "https://api.open-meteo.com/v1/forecast?"
        f"latitude={lat}&longitude={lon}"
        "&daily=precipitation_sum"
        "¤t=precipitation,wind_speed_10m,wind_direction_10m"
        "&timezone=Asia%2FMakassar&past_days=7&forecast_days=2"
    )
    for _ in range(2):
        try:
            res = requests.get(url, timeout=15).json()
            daily = res.get("daily", {})
            hujan_list = daily.get("precipitation_sum", [])

            hujan_besok = None
            hari_kering = 0
            if len(hujan_list) >= 9:
                riwayat_hingga_hari_ini = [float(x) if x is not None else 0.0 for x in hujan_list[:-1]]
                hujan_besok = round(float(hujan_list[-1]) if hujan_list[-1] is not None else 0.0, 1)
                for mm in reversed(riwayat_hingga_hari_ini):
                    if mm <= ambang_kering_mm:
                        hari_kering += 1
                    else:
                        break

            current = res.get("current", {})
            hujan_saat_ini = float(current.get("precipitation") or 0.0)
            kecepatan_angin = float(current.get("wind_speed_10m") or 8.0)
            arah_datang = float(current.get("wind_direction_10m") or 0.0)
            arah_tiup = (arah_datang + 180.0) % 360.0

            return hujan_besok, hari_kering, round(hujan_saat_ini, 2), round(kecepatan_angin, 1), round(arah_tiup, 1)
        except Exception:
            continue
    return None, 0, 0.0, 8.0, 90.0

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

def kumpulkan_titik_heatmap(data_hotspot):
    titik_bobot = []
    for item in data_hotspot:
        lat = item.get("latitude")
        lon = item.get("longitude")
        if lat is not None and lon is not None:
            frp = float(item.get("frp", 3.0) or 3.0)
            bobot = max(0.3, min(3.0, frp / 10.0))
            titik_bobot.append([float(lat), float(lon), bobot])

    if not titik_bobot and os.path.exists(FILE_CSV_HIST):
        try:
            df_csv = pd.read_csv(FILE_CSV_HIST)
            if "latitude" in df_csv.columns and "longitude" in df_csv.columns:
                for _, row in df_csv.dropna(subset=["latitude", "longitude"]).iterrows():
                    frp = float(row["frp"]) if "frp" in df_csv.columns and pd.notna(row["frp"]) else 3.0
                    bobot = max(0.3, min(3.0, frp / 10.0))
                    titik_bobot.append([float(row["latitude"]), float(row["longitude"]), bobot])
        except Exception:
            pass

    return titik_bobot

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
        tiles="https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png",
        attr='© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> © CARTO',
        name="Mode Gelap (CartoDB Dark)",
        overlay=False,
        control=True
    ).add_to(peta)

    Fullscreen(position="topright").add_to(peta)

    info_hujan_wilayah = {}
    radar_aliran_data = []
    gdf_kab = muat_geojson_wgs84(FILE_KABUPATEN)
    nama_layer_risiko = f"Prediksi Kerawanan Titik Api ({tgl_prediksi})"
    nama_layer_aliran = "Aliran Curah Hujan & Angin (Otomatis)"
    nama_layer_gambut = "Kesatuan Hidrologis Gambut (KHG)"
    nama_layer_hotspot = "Titik Panas (Hotspot Satelit)"
    nama_layer_asap = "Pemodelan Sebaran Asap (Wind Plume)"
    nama_layer_heatmap = "Kepadatan Titik Api Historis (Heatmap)"
    nama_layer_udara = "Kualitas Udara Perkotaan (PM2.5)"

    if gdf_kab is not None:
        try:
            kolom_nama = "KAB" if "KAB" in gdf_kab.columns else gdf_kab.columns[0]

            gdf_dissolved = gdf_kab.dissolve(by=kolom_nama, as_index=False)
            for _, row in gdf_dissolved.iterrows():
                nama_kab = str(row[kolom_nama]).strip()
                centroid = row.geometry.centroid
                hujan_besok, hari_kering, hujan_now, kec_angin, arah_tiup = ambil_data_hujan_dan_angin(
                    centroid.y, centroid.x
                )
                info_hujan_wilayah[nama_kab] = {
                    "hujan_besok": hujan_besok,
                    "hari_kering": hari_kering,
                    "hujan_now": hujan_now,
                    "kec_angin": kec_angin,
                    "arah_tiup": arah_tiup
                }

                intensitas_acuan = max(hujan_now, (hujan_besok or 0.0) / 5.0)
                if intensitas_acuan >= 10.0:
                    rgb_inti = "126, 87, 194"
                    rgb_luar = "66, 165, 245"
                    hex_panah = "#7E57C2"
                elif intensitas_acuan >= 2.0:
                    rgb_inti = "30, 136, 229"
                    rgb_luar = "77, 208, 225"
                    hex_panah = "#1E88E5"
                else:
                    rgb_inti = "77, 208, 225"
                    rgb_luar = "129, 212, 250"
                    hex_panah = "#4DD0E1"

                radar_aliran_data.append({
                    "wilayah": nama_kab,
                    "lat": round(float(centroid.y), 5),
                    "lon": round(float(centroid.x), 5),
                    "arah_tiup": arah_tiup,
                    "kec_angin": kec_angin,
                    "hujan_now": hujan_now,
                    "hujan_besok": hujan_besok if hujan_besok is not None else 0.0,
                    "intensitas": round(min(1.0, max(0.35, intensitas_acuan / 10.0)), 2),
                    "rgb_inti": rgb_inti,
                    "rgb_luar": rgb_luar,
                    "hex_panah": hex_panah
                })

            def ambil_info(nama, field, default):
                info = wilayah_prediksi.get(str(nama).strip(), {})
                return info.get(field, default)

            def ambil_hujan(nama, field, default):
                info = info_hujan_wilayah.get(str(nama).strip(), {})
                val = info.get(field, default)
                return default if val is None else val

            gdf_kab["info_risiko"] = gdf_kab[kolom_nama].apply(
                lambda n: f"{ambil_info(n, 'kategori', 'N/A')} ({ambil_info(n, 'probabilitas', 0)}%)"
            )
            gdf_kab["info_cuaca"] = gdf_kab[kolom_nama].apply(
                lambda n: (
                    f"Suhu Max {ambil_info(n, 'suhu_max', '-')}°C | "
                    f"RH Min {ambil_info(n, 'kelembapan_min', '-')}% | "
                    f"Hujan Besok {ambil_hujan(n, 'hujan_besok', '-')} mm"
                )
            )
            gdf_kab["info_kekeringan"] = gdf_kab[kolom_nama].apply(
                lambda n: f"{ambil_hujan(n, 'hari_kering', 0)} hari tanpa hujan"
            )
            gdf_kab["warna_risiko"] = gdf_kab[kolom_nama].apply(
                lambda n: ambil_info(n, "warna", "#FF6F00")
            )

            folium.GeoJson(
                gdf_kab,
                name=nama_layer_risiko,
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
                    fields=[kolom_nama, "info_risiko", "info_cuaca", "info_kekeringan"],
                    aliases=["Wilayah:", "Potensi Karhutla:", "Prakiraan:", "Status Kering:"],
                    style="font-family: Arial, sans-serif; font-size: 12px; padding: 8px;"
                )
            ).add_to(peta)

        except Exception as e:
            print(f"Gagal memuat layer kabupaten/aliran hujan di web: {e}")

    grup_aliran = folium.FeatureGroup(name=nama_layer_aliran, show=True)
    grup_aliran.add_to(peta)

    gdf_gambut = muat_geojson_wgs84(FILE_GAMBUT)
    if gdf_gambut is not None:
        try:
            folium.GeoJson(
                gdf_gambut,
                name=nama_layer_gambut,
                style_function=lambda x: {
                    "fillColor": "#8B4513",
                    "color": "#D84315",
                    "weight": 1.2,
                    "fillOpacity": 0.25
                }
            ).add_to(peta)
        except Exception as e:
            print(f"Gagal memuat layer gambut di web: {e}")

    grup_hotspot = folium.FeatureGroup(name=nama_layer_hotspot, show=True)
    grup_asap = folium.FeatureGroup(name=nama_layer_asap, show=True)
    klaster_marker = MarkerCluster().add_to(grup_hotspot)

    raw_riwayat = muat_json(FILE_RIWAYAT, [])
    data_hotspot = [item for item in raw_riwayat if isinstance(item, dict)] if isinstance(raw_riwayat, list) else []
    jumlah_gambut = 0
    peringatan_asap_kota = []

    for idx_hs, item in enumerate(data_hotspot):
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
        folium.Marker(
            location=[lat, lon],
            popup=folium.Popup("".join(baris_popup_hs), max_width=260),
            icon=folium.Icon(color=warna_ikon, icon="fire", prefix="fa")
        ).add_to(klaster_marker)

        if idx_hs >= len(data_hotspot) - 25:
            _, _, _, kecepatan_kmh, arah_tiup = ambil_data_hujan_dan_angin(lat, lon)
            if kecepatan_kmh is not None:
                frp = float(item.get("frp", 5.0) or 5.0)
                jarak_jangkauan = round(max(10.0, min(35.0, (kecepatan_kmh * 1.1) + (frp * 0.15))), 1)
                poligon_asap = buat_poligon_kerucut_asap(lat, lon, arah_tiup, jarak_jangkauan)

                kota_kena = []
                for kota in TITIK_PANTAU_UDARA:
                    jarak_kota = hitung_jarak_km(lat, lon, kota["lat"], kota["lon"])
                    if jarak_kota <= jarak_jangkauan * 1.15:
                        bearing_kota = hitung_bearing(lat, lon, kota["lat"], kota["lon"])
                        selisih_sudut = abs((bearing_kota - arah_tiup + 180) % 360 - 180)
                        if selisih_sudut <= 25.0:
                            kota_kena.append(f"{kota['nama']} (~{jarak_kota:.1f} km)")
                            if kota["nama"] not in peringatan_asap_kota:
                                peringatan_asap_kota.append(kota["nama"])

                info_kota_str = ", ".join(kota_kena) if kota_kena else "Tidak mengarah ke pusat kota"
                popup_asap = (
                    '<div style="font-family: Arial, sans-serif; font-size: 12px; width: 230px;">'
                    '<h4 style="margin:0 0 6px 0; color:#455A64;">Simulasi Sebaran Asap</h4>'
                    f'<b>Sumber Api:</b> {item.get("kabupaten", "-")}<br>'
                    f'<b>Arah Tiupan:</b> Ke {round(arah_tiup)}°<br>'
                    f'<b>Kecepatan Angin:</b> {kecepatan_kmh} km/jam<br>'
                    f'<b>Estimasi Jangkauan:</b> ±{jarak_jangkauan} km<br>'
                    f'<b>Potensi Paparan Kota:</b> {info_kota_str}'
                    '</div>'
                )

                folium.Polygon(
                    locations=poligon_asap,
                    color="#546E7A",
                    weight=1.2,
                    fill=True,
                    fill_color="#78909C",
                    fill_opacity=0.35,
                    popup=folium.Popup(popup_asap, max_width=250)
                ).add_to(grup_asap)

    grup_hotspot.add_to(peta)
    grup_asap.add_to(peta)

    titik_heatmap = kumpulkan_titik_heatmap(data_hotspot)
    grup_heatmap = folium.FeatureGroup(name=nama_layer_heatmap, show=False)
    if titik_heatmap:
        HeatMap(
            titik_heatmap,
            radius=22,
            blur=16,
            max_zoom=11,
            gradient={0.2: "blue", 0.45: "lime", 0.7: "orange", 1.0: "red"}
        ).add_to(grup_heatmap)
    grup_heatmap.add_to(peta)

    grup_udara = folium.FeatureGroup(name=nama_layer_udara, show=True)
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
        folium.Marker(
            location=[kota["lat"], kota["lon"]],
            popup=folium.Popup("".join(baris_popup_udara), max_width=240),
            icon=folium.Icon(color=warna_kota, icon="cloud", prefix="fa")
        ).add_to(grup_udara)

    grup_udara.add_to(peta)

    wilayah_tertinggi = "-"
    if wilayah_prediksi:
        top_w = max(wilayah_prediksi.values(), key=lambda x: x.get("probabilitas", 0))
        wilayah_tertinggi = f"{top_w['kabupaten']} ({top_w['probabilitas']}% - {top_w['kategori']})"

    kering_terlama_str = "-"
    hujan_tertinggi_str = "-"
    if info_hujan_wilayah:
        top_kering = max(info_hujan_wilayah.items(), key=lambda kv: kv[1].get("hari_kering", 0))
        kering_terlama_str = f"{top_kering[0]} ({top_kering[1].get('hari_kering', 0)} hr)"

        valid_hujan = [(k, v["hujan_besok"]) for k, v in info_hujan_wilayah.items() if v.get("hujan_besok") is not None]
        if valid_hujan:
            top_hujan = max(valid_hujan, key=lambda kv: kv[1])
            hujan_tertinggi_str = f"{top_hujan[0]} ({top_hujan[1]} mm)"

    status_paparan_asap = ", ".join(peringatan_asap_kota) if peringatan_asap_kota else "Aman (Nihil sebaran ke kota)"
    total_tercatat = len(data_hotspot)
    jumlah_sampel_heat = len(titik_heatmap)

    ui_html = f"""
    <style>
      #ews-info-card {{
        position: fixed; top: 12px; left: 55px; z-index: 9999;
        background-color: rgba(20, 24, 31, 0.92); color: #FFFFFF;
        padding: 10px 14px; border-radius: 8px; border-left: 4px solid #E53935;
        font-family: 'Segoe UI', Arial, sans-serif; box-shadow: 0 4px 12px rgba(0,0,0,0.4);
        max-width: 360px; transition: all 0.2s ease;
      }}
      #ews-info-header {{
        display: flex; align-items: center; justify-content: space-between; gap: 10px;
      }}
      .ews-toggle-btn {{
        background: rgba(255,255,255,0.14); color: inherit; border: 1px solid rgba(150,150,150,0.35);
        border-radius: 5px; padding: 2px 8px; font-size: 11px; cursor: pointer; font-weight: 600;
      }}
      .ews-toggle-btn:hover {{ background: rgba(255,255,255,0.25); }}
      #ews-info-body.collapsed {{ display: none; }}
      #ews-info-card.compact {{ padding: 7px 11px; }}

      #ews-legend-box {{
        position: fixed; bottom: 28px; left: 12px; z-index: 9999;
        background-color: rgba(255, 255, 255, 0.95); color: #263238;
        padding: 10px 14px; border-radius: 8px; border: 1px solid #CFD8DC;
        font-family: 'Segoe UI', Arial, sans-serif; font-size: 11px;
        box-shadow: 0 2px 8px rgba(0,0,0,0.2); max-width: 255px;
      }}
      #ews-legend-header {{
        display: flex; align-items: center; justify-content: space-between; gap: 12px;
      }}
      #ews-legend-body.collapsed {{ display: none; }}
      #ews-legend-box.compact {{ padding: 7px 11px; }}
      .ews-sec {{ margin-top: 6px; padding-top: 6px; border-top: 1px solid #ECEFF1; }}
      .ews-sec.hidden-layer {{ display: none; }}
      .ews-swatch {{
        display: inline-block; width: 11px; height: 11px; margin-right: 6px;
        border-radius: 2px; vertical-align: -1px;
      }}

      #ews-flow-canvas {{
        position: fixed; top: 0; left: 0; width: 100vw; height: 100vh;
        pointer-events: none; z-index: 550;
      }}
    </style>

    <canvas id="ews-flow-canvas"></canvas>

    <div id="ews-info-card">
      <div id="ews-info-header">
        <div style="font-size: 13px; font-weight: bold;">EWS KARHUTLA KALSEL</div>
        <button id="btn-toggle-info" class="ews-toggle-btn" type="button" onclick="toggleInfoCard()">Sembunyikan</button>
      </div>
      <div id="ews-info-body">
        <div style="font-size: 11px; color: #B0BEC5; margin-top: 3px;">Update: <b>{waktu_update_str}</b></div>
        <div style="margin-top: 7px; font-size: 11px; display: flex; gap: 10px; flex-wrap: wrap;">
          <span>Hotspot: <b>{total_tercatat}</b></span>
          <span>Gambut: <b>{jumlah_gambut}</b></span>
          <span>Heatmap: <b>{jumlah_sampel_heat}</b></span>
        </div>
        <div id="info-row-risiko" class="ews-sec" style="border-top:none; padding-top:4px; margin-top:4px; font-size: 11px; color: #FFD54F;">
          Siaga ({tgl_prediksi}): <b>{wilayah_tertinggi}</b>
        </div>
        <div id="info-row-hujan" style="font-size: 11px; color: #81D4FA; margin-top: 3px;">
          Hujan Max: <b>{hujan_tertinggi_str}</b> | Kering: <b>{kering_terlama_str}</b>
        </div>
        <div id="info-row-asap" style="font-size: 11px; color: #80DEEA; margin-top: 3px;">
          Sebaran Asap: <b>{status_paparan_asap}</b>
        </div>
      </div>
    </div>

    <div id="ews-legend-box">
      <div id="ews-legend-header">
        <span style="font-weight: bold; font-size: 11px;">Keterangan Layer Aktif</span>
        <button id="btn-toggle-legend" class="ews-toggle-btn" type="button" onclick="toggleLegendBox()">Tutup</button>
      </div>
      <div id="ews-legend-body">
        <div id="leg-sec-risiko" class="ews-sec">
          <div style="font-weight: bold; margin-bottom: 4px;">Potensi Titik Api ({tgl_prediksi})</div>
          <div><span class="ews-swatch" style="background:#B71C1C;"></span>Ekstrem (≥ 75%)</div>
          <div><span class="ews-swatch" style="background:#E65100;"></span>Tinggi (55% - 74%)</div>
          <div><span class="ews-swatch" style="background:#FBC02D;"></span>Sedang (35% - 54%)</div>
          <div><span class="ews-swatch" style="background:#2E7D32;"></span>Rendah (< 35%)</div>
        </div>

        <div id="leg-sec-aliran" class="ews-sec">
          <div style="font-weight: bold; margin-bottom: 4px;">Aliran Hujan & Angin</div>
          <div><span class="ews-swatch" style="background:#7E57C2;"></span>Hujan Deras (≥ 10 mm)</div>
          <div><span class="ews-swatch" style="background:#1E88E5;"></span>Hujan Sedang (2 - 9.9 mm)</div>
          <div><span class="ews-swatch" style="background:#4DD0E1;"></span>Ringan / Arus Angin</div>
        </div>

        <div id="leg-sec-asap" class="ews-sec">
          <span class="ews-swatch" style="background:#78909C;"></span>Trajektori Asap (Wind Plume)
        </div>

        <div id="leg-sec-gambut" class="ews-sec">
          <span class="ews-swatch" style="background:#8B4513;"></span>Kesatuan Hidrologis Gambut
        </div>
      </div>
    </div>

    <script>
      function toggleInfoCard() {{
        const body = document.getElementById('ews-info-body');
        const card = document.getElementById('ews-info-card');
        const btn = document.getElementById('btn-toggle-info');
        const collapsed = body.classList.toggle('collapsed');
        card.classList.toggle('compact', collapsed);
        btn.textContent = collapsed ? 'Info' : 'Sembunyikan';
      }}

      function toggleLegendBox() {{
        const body = document.getElementById('ews-legend-body');
        const box = document.getElementById('ews-legend-box');
        const btn = document.getElementById('btn-toggle-legend');
        const collapsed = body.classList.toggle('collapsed');
        box.classList.toggle('compact', collapsed);
        btn.textContent = collapsed ? 'Legenda' : 'Tutup';
      }}

      window.addEventListener('load', function () {{
        const radarData = {json.dumps(radar_aliran_data)};
        const canvas = document.getElementById('ews-flow-canvas');
        const layerNames = {{
          risiko: {json.dumps(nama_layer_risiko)},
          aliran: {json.dumps(nama_layer_aliran)},
          asap: {json.dumps(nama_layer_asap)},
          gambut: {json.dumps(nama_layer_gambut)}
        }};

        if (!canvas) return;
        const ctx = canvas.getContext('2d');
        let flowActive = true;

        function resolveMap() {{
          for (const key of Object.keys(window)) {{
            const obj = window[key];
            if (obj && typeof obj.latLngToContainerPoint === 'function' && typeof obj.getZoom === 'function') {{
              return obj;
            }}
          }}
          return null;
        }}

        let mapObj = resolveMap();

        function resizeCanvas() {{
          canvas.width = window.innerWidth;
          canvas.height = window.innerHeight;
        }}
        resizeCanvas();
        window.addEventListener('resize', resizeCanvas);

        // Bangun jaringan aliran melengkung + partikel bergerak di sekitar tiap wilayah
        const ribbons = [];
        const particles = [];

        if (Array.isArray(radarData)) {{
          radarData.forEach((d, idx) => {{
            const numRibbons = 5;
            for (let r = 0; r < numRibbons; r++) {{
              const spreadOffset = (r - (numRibbons - 1) / 2) * 16;
              const lengthScale = 0.75 + (r % 3) * 0.22;
              const curveDir = (r % 2 === 0 ? 1 : -1) * 0.28;
              ribbons.push({{
                item: d,
                spreadOffset,
                lengthScale,
                curveDir,
                phase: (idx * 0.19 + r * 0.27) % 1.0
              }});

              for (let p = 0; p < 2; p++) {{
                particles.push({{
                  item: d,
                  spreadOffset,
                  lengthScale,
                  curveDir,
                  t: (p * 0.5 + r * 0.17 + idx * 0.11) % 1.0
                }});
              }}
            }}
          }});
        }}

        function evalRibbonPoint(pt, rad, perpRad, spanLen, curveAmp, spreadOffset, tNorm) {{
          const s = (tNorm - 0.5) * spanLen;
          const arch = Math.sin(tNorm * Math.PI) * curveAmp;
          const alongX = Math.sin(rad) * s;
          const alongY = -Math.cos(rad) * s;
          const perpX = Math.cos(perpRad) * (spreadOffset + arch);
          const perpY = Math.sin(perpRad) * (spreadOffset + arch);
          return {{
            x: pt.x + alongX + perpX,
            y: pt.y + alongY + perpY
          }};
        }}

        function drawFrame(nowMs) {{
          if (!mapObj) mapObj = resolveMap();
          ctx.clearRect(0, 0, canvas.width, canvas.height);

          if (mapObj && flowActive && Array.isArray(radarData)) {{
            const tSec = nowMs / 1000;

            // 1. Sel radar gradasi lembut
            radarData.forEach((d, idx) => {{
              const pt = mapObj.latLngToContainerPoint([d.lat, d.lon]);
              const pulse = 0.92 + 0.12 * Math.sin(tSec * 2.0 + idx);
              const radius = (52 + d.intensitas * 48) * pulse;
              const rad = (d.arah_tiup || 0) * Math.PI / 180;
              const drift = Math.sin(tSec * 1.1 + idx) * 9;
              const cx = pt.x + Math.sin(rad) * drift;
              const cy = pt.y - Math.cos(rad) * drift;

              const grad = ctx.createRadialGradient(cx, cy, 4, cx, cy, radius);
              grad.addColorStop(0, `rgba(${{d.rgb_inti}}, ${{(0.28 + d.intensitas * 0.24).toFixed(2)}})`);
              grad.addColorStop(0.55, `rgba(${{d.rgb_luar}}, ${{(0.14 + d.intensitas * 0.14).toFixed(2)}})`);
              grad.addColorStop(1, `rgba(${{d.rgb_luar}}, 0)`);

              ctx.beginPath();
              ctx.arc(cx, cy, radius, 0, Math.PI * 2);
              ctx.fillStyle = grad;
              ctx.fill();
            }});

            // 2. Garis aliran melengkung + kepala panah arah angin-hujan
            ribbons.forEach((rb, rIdx) => {{
              const d = rb.item;
              const pt = mapObj.latLngToContainerPoint([d.lat, d.lon]);
              const rad = (d.arah_tiup || 0) * Math.PI / 180;
              const perpRad = rad + Math.PI / 2;
              const spanLen = (68 + d.intensitas * 42) * rb.lengthScale;
              const curveAmp = rb.curveDir * 24 + Math.sin(tSec * 1.4 + rIdx) * 4;

              ctx.beginPath();
              const steps = 14;
              for (let i = 0; i <= steps; i++) {{
                const u = i / steps;
                const p = evalRibbonPoint(pt, rad, perpRad, spanLen, curveAmp, rb.spreadOffset, u);
                if (i === 0) ctx.moveTo(p.x, p.y);
                else ctx.lineTo(p.x, p.y);
              }}
              ctx.strokeStyle = `rgba(${{d.rgb_luar}}, ${{(0.42 + d.intensitas * 0.28).toFixed(2)}})`;
              ctx.lineWidth = 1.6 + d.intensitas * 1.1;
              ctx.lineCap = 'round';
              ctx.stroke();

              // Kepala panah di ujung aliran (berdenyut halus)
              const tip = evalRibbonPoint(pt, rad, perpRad, spanLen, curveAmp, rb.spreadOffset, 0.92);
              const prev = evalRibbonPoint(pt, rad, perpRad, spanLen, curveAmp, rb.spreadOffset, 0.72);
              const angle = Math.atan2(tip.y - prev.y, tip.x - prev.x);
              const headLen = 7.5;

              ctx.beginPath();
              ctx.moveTo(tip.x, tip.y);
              ctx.lineTo(tip.x - headLen * Math.cos(angle - Math.PI / 6), tip.y - headLen * Math.sin(angle - Math.PI / 6));
              ctx.moveTo(tip.x, tip.y);
              ctx.lineTo(tip.x - headLen * Math.cos(angle + Math.PI / 6), tip.y - headLen * Math.sin(angle + Math.PI / 6));
              ctx.strokeStyle = `rgba(224, 247, 250, ${{(0.68 + 0.25 * Math.sin(tSec * 3 + rIdx)).toFixed(2)}})`;
              ctx.lineWidth = 1.8;
              ctx.stroke();
            }});

            // 3. Partikel aliran bergerak otomatis sepanjang jalur
            particles.forEach((pr) => {{
              const d = pr.item;
              const speed = 0.22 + Math.min(0.65, (d.kec_angin || 8) / 24);
              pr.t = (pr.t + speed * 0.011) % 1.0;

              const pt = mapObj.latLngToContainerPoint([d.lat, d.lon]);
              const rad = (d.arah_tiup || 0) * Math.PI / 180;
              const perpRad = rad + Math.PI / 2;
              const spanLen = (68 + d.intensitas * 42) * pr.lengthScale;
              const curveAmp = pr.curveDir * 24;

              const pos = evalRibbonPoint(pt, rad, perpRad, spanLen, curveAmp, pr.spreadOffset, pr.t);
              const alpha = Math.sin(pr.t * Math.PI) * (0.55 + d.intensitas * 0.35);

              ctx.beginPath();
              ctx.arc(pos.x, pos.y, 2.3 + d.intensitas * 1.2, 0, Math.PI * 2);
              ctx.fillStyle = `rgba(255, 255, 255, ${{alpha.toFixed(2)}})`;
              ctx.fill();
            }});
          }}

          requestAnimationFrame(drawFrame);
        }}
        requestAnimationFrame(drawFrame);

        function readCheckedOverlays() {{
          const checked = new Set();
          document.querySelectorAll('.leaflet-control-layers-overlays input[type="checkbox"]').forEach((cb) => {{
            if (cb.checked) {{
              const lbl = cb.parentElement ? cb.parentElement.textContent.trim() : '';
              if (lbl) checked.add(lbl);
            }}
          }});
          return checked;
        }}

        function syncLegendWithActiveLayers() {{
          const activeNames = readCheckedOverlays();
          if (mapObj && activeNames.size === 0) {{
            mapObj.eachLayer((lyr) => {{
              if (lyr.options && lyr.options.name) {{
                activeNames.add(lyr.options.name);
              }}
            }});
          }}

          flowActive = activeNames.has(layerNames.aliran);
          canvas.style.display = flowActive ? 'block' : 'none';

          const setVis = (id, visible) => {{
            const el = document.getElementById(id);
            if (!el) return;
            el.classList.toggle('hidden-layer', !visible);
          }};

          setVis('leg-sec-risiko', activeNames.has(layerNames.risiko));
          setVis('info-row-risiko', activeNames.has(layerNames.risiko));

          setVis('leg-sec-aliran', flowActive);
          setVis('info-row-hujan', flowActive);

          setVis('leg-sec-asap', activeNames.has(layerNames.asap));
          setVis('info-row-asap', activeNames.has(layerNames.asap));

          setVis('leg-sec-gambut', activeNames.has(layerNames.gambut));
        }}

        syncLegendWithActiveLayers();
        document.addEventListener('change', (e) => {{
          if (e.target && e.target.closest && e.target.closest('.leaflet-control-layers')) {{
            syncLegendWithActiveLayers();
          }}
        }});
      }});
    </script>
    """
    peta.get_root().html.add_child(folium.Element(ui_html))

    folium.LayerControl(collapsed=False).add_to(peta)
    peta.save(FILE_OUTPUT_HTML)
    print(f"Dashboard web interaktif berhasil diperbarui: {FILE_OUTPUT_HTML}")

if __name__ == "__main__":
    bangun_peta_web()

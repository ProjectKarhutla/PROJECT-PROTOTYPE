import os
import json
import math
import requests
import pandas as pd
import geopandas as gpd
import folium
from folium.plugins import MarkerCluster, Fullscreen, HeatMap, TimestampedGeoJson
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

def ambil_data_hujan_dan_animasi(lat, lon, ambang_kering_mm=0.5):
    """
    Mengambil prakiraan hujan besok (mm), hari tanpa hujan berturut-turut (dry spell),
    serta seri waktu per jam untuk animasi hujan.
    """
    url = (
        "https://api.open-meteo.com/v1/forecast?"
        f"latitude={lat}&longitude={lon}"
        "&daily=precipitation_sum"
        "&hourly=precipitation,wind_speed_10m,wind_direction_10m"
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

            hourly = res.get("hourly", {})
            times = hourly.get("time", [])
            precs = hourly.get("precipitation", [])
            winds = hourly.get("wind_speed_10m", [])
            dirs = hourly.get("wind_direction_10m", [])

            now_wita = datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=8))).strftime("%Y-%m-%dT%H:00")
            seri_jam = []
            for i, t_str in enumerate(times):
                if t_str >= now_wita:
                    p_val = float(precs[i]) if i < len(precs) and precs[i] is not None else 0.0
                    w_val = float(winds[i]) if i < len(winds) and winds[i] is not None else 5.0
                    d_val = float(dirs[i]) if i < len(dirs) and dirs[i] is not None else 0.0
                    seri_jam.append({
                        "time": t_str,
                        "prec": round(p_val, 2),
                        "wind": round(w_val, 1),
                        "dir": round(d_val, 1)
                    })
                if len(seri_jam) >= 12:
                    break

            return hujan_besok, hari_kering, seri_jam
        except Exception:
            continue
    return None, 0, []

def geser_lon_lat(lat, lon, jarak_km, bearing_deg):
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
    return round(math.degrees(lat2), 5), round(math.degrees(lon2), 5)

def buat_layer_animasi_hujan(seri_per_wilayah):
    features = []
    for nama_kab, info in seri_per_wilayah.items():
        lat0 = info["lat"]
        lon0 = info["lon"]
        for jam in info.get("seri_jam", []):
            prec = jam["prec"]
            arah_tiup = (jam["dir"] + 180.0) % 360.0
            geser_km = min(18.0, jam["wind"] * 0.45)
            lat_pos, lon_pos = geser_lon_lat(lat0, lon0, geser_km, arah_tiup)

            if prec >= 5.0:
                warna = "#0D47A1"
                radius = 18
                label_hujan = f"Hujan Sedang/Lebat ({prec} mm/jam)"
            elif prec >= 0.5:
                warna = "#1E88E5"
                radius = 13
                label_hujan = f"Hujan Ringan ({prec} mm/jam)"
            else:
                warna = "#90CAF9"
                radius = 7
                label_hujan = f"Kering / Gerimis Sangat Ringan ({prec} mm/jam)"

            features.append({
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [lon_pos, lat_pos]
                },
                "properties": {
                    "time": jam["time"],
                    "popup": (
                        f"<b>{nama_kab}</b><br>"
                        f"Waktu: {jam['time'].replace('T', ' ')} WITA<br>"
                        f"Status: {label_hujan}<br>"
                        f"Angin: {jam['wind']} km/jam"
                    ),
                    "icon": "circle",
                    "iconstyle": {
                        "fillColor": warna,
                        "fillOpacity": 0.72 if prec >= 0.5 else 0.35,
                        "color": "#0D47A1",
                        "weight": 1.5,
                        "radius": radius
                    }
                }
            })

    if not features:
        return None

    return TimestampedGeoJson(
        {"type": "FeatureCollection", "features": features},
        period="PT1H",
        duration="PT1H",
        add_last_point=False,
        auto_play=False,
        loop=True,
        max_speed=3,
        loop_button=True,
        date_options="YYYY-MM-DD HH:mm",
        time_slider_drag_update=True
    )

def ambil_angin_hotspot(lat, lon):
    url = (
        "https://api.open-meteo.com/v1/forecast?"
        f"latitude={lat}&longitude={lon}¤t=wind_speed_10m,wind_direction_10m"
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
    lat2, lon2 = geser_lon_lat(lat, lon, jarak_km, bearing_deg)
    return [lat2, lon2]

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
        tiles="CartoDB dark_matter",
        name="Mode Gelap (CartoDB Dark)",
        overlay=False,
        control=True
    ).add_to(peta)

    Fullscreen(position="topright").add_to(peta)

    info_hujan_wilayah = {}
    gdf_kab = muat_geojson_wgs84(FILE_KABUPATEN)
    if gdf_kab is not None:
        try:
            kolom_nama = "KAB" if "KAB" in gdf_kab.columns else gdf_kab.columns[0]

            gdf_dissolved = gdf_kab.dissolve(by=kolom_nama, as_index=False)
            for _, row in gdf_dissolved.iterrows():
                nama_kab = str(row[kolom_nama]).strip()
                centroid = row.geometry.centroid
                hujan_besok, hari_kering, seri_jam = ambil_data_hujan_dan_animasi(centroid.y, centroid.x)
                info_hujan_wilayah[nama_kab] = {
                    "hujan_besok": hujan_besok,
                    "hari_kering": hari_kering,
                    "lat": round(float(centroid.y), 5),
                    "lon": round(float(centroid.x), 5),
                    "seri_jam": seri_jam
                }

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

            # 1. Layer Prediksi Kerawanan Titik Api per Kabupaten (Choropleth)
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
                    fields=[kolom_nama, "info_risiko", "info_cuaca", "info_kekeringan"],
                    aliases=["Wilayah:", "Potensi Karhutla:", "Prakiraan:", "Status Kering:"],
                    style="font-family: Arial, sans-serif; font-size: 12px; padding: 8px;"
                )
            ).add_to(peta)

            # 2. Layer Animasi Curah Hujan Per Jam
            anim_hujan = buat_layer_animasi_hujan(info_hujan_wilayah)
            if anim_hujan is not None:
                grup_anim_hujan = folium.FeatureGroup(name="Animasi Curah Hujan Per Jam", show=True)
                anim_hujan.add_to(grup_anim_hujan)
                grup_anim_hujan.add_to(peta)

        except Exception as e:
            print(f"Gagal memuat layer kabupaten/animasi hujan di web: {e}")

    # 3. Layer Lahan Gambut Opsional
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

    # 4. Layer Titik Panas & Pemodelan Arah Sebaran Asap (Wind Plume)
    grup_hotspot = folium.FeatureGroup(name="Titik Panas (Hotspot Satelit)", show=True)
    grup_asap = folium.FeatureGroup(name="Pemodelan Sebaran Asap (Wind Plume)", show=True)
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
            kecepatan_kmh, arah_datang = ambil_angin_hotspot(lat, lon)
            if kecepatan_kmh is not None:
                arah_tiup = (arah_datang + 180.0) % 360.0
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
                    f'<b>Arah Tiupan:</b> Ke {arah_kompas(arah_tiup)} ({round(arah_tiup)}°)<br>'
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

    # 5. Layer Kepadatan Titik Api Historis (Heatmap)
    titik_heatmap = kumpulkan_titik_heatmap(data_hotspot)
    grup_heatmap = folium.FeatureGroup(name="Kepadatan Titik Api Historis (Heatmap)", show=False)
    if titik_heatmap:
        HeatMap(
            titik_heatmap,
            radius=22,
            blur=16,
            max_zoom=11,
            gradient={0.2: "blue", 0.45: "lime", 0.7: "orange", 1.0: "red"}
        ).add_to(grup_heatmap)
    grup_heatmap.add_to(peta)

    # 6. Layer Kualitas Udara Perkotaan (PM2.5)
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
        folium.Marker(
            location=[kota["lat"], kota["lon"]],
            popup=folium.Popup("".join(baris_popup_udara), max_width=240),
            icon=folium.Icon(color=warna_kota, icon="cloud", prefix="fa")
        ).add_to(grup_udara)

    grup_udara.add_to(peta)

    # 7. Panel Informasi & Legenda Warna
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

    baris_panel = [
        '<div style="position: fixed; top: 12px; left: 55px; z-index: 9999; ',
        'background-color: rgba(20, 24, 31, 0.90); color: #FFFFFF; padding: 12px 16px; ',
        'border-radius: 8px; border-left: 5px solid #E53935; ',
        'font-family: Segoe UI, Arial, sans-serif; box-shadow: 0 4px 12px rgba(0,0,0,0.4); max-width: 375px;">',
        '<div style="font-size: 14px; font-weight: bold;">EWS KARHUTLA KALIMANTAN SELATAN</div>',
        f'<div style="font-size: 11px; color: #B0BEC5; margin-top: 3px;">Pembaruan Terakhir: <b>{waktu_update_str}</b></div>',
        '<div style="margin-top: 8px; font-size: 12px; display: flex; gap: 12px;">',
        f'<span>Riwayat Titik: <b>{total_tercatat}</b></span>',
        f'<span>Lahan Gambut: <b>{jumlah_gambut}</b></span>',
        f'<span>Sampel Heatmap: <b>{jumlah_sampel_heat}</b></span>',
        '</div>',
        f'<div style="font-size: 11px; color: #FFD54F; margin-top: 6px;">Siaga Tertinggi ({tgl_prediksi}): <b>{wilayah_tertinggi}</b></div>',
        f'<div style="font-size: 11px; color: #81D4FA; margin-top: 3px;">Hujan Tertinggi: <b>{hujan_tertinggi_str}</b> | Kering: <b>{kering_terlama_str}</b></div>',
        f'<div style="font-size: 11px; color: #80DEEA; margin-top: 3px;">Arah Sebaran Asap: <b>{status_paparan_asap}</b></div>',
        '<div style="font-size: 10px; color: #90A4AE; margin-top: 4px;">Sumber: NASA FIRMS & Open-Meteo</div>',
        '</div>'
    ]
    peta.get_root().html.add_child(folium.Element("".join(baris_panel)))

    baris_legenda = [
        '<div style="position: fixed; bottom: 72px; left: 12px; z-index: 9999; ',
        'background-color: rgba(255, 255, 255, 0.93); color: #263238; padding: 10px 14px; ',
        'border-radius: 8px; border: 1px solid #CFD8DC; font-family: Segoe UI, Arial, sans-serif; ',
        'font-size: 11px; box-shadow: 0 2px 8px rgba(0,0,0,0.2);">',
        f'<div style="font-weight: bold; margin-bottom: 6px;">Potensi Titik Api ({tgl_prediksi})</div>',
        '<div><span style="display:inline-block;width:12px;height:12px;background:#B71C1C;margin-right:6px;border-radius:2px;"></span>Ekstrem (≥ 75%)</div>',
        '<div><span style="display:inline-block;width:12px;height:12px;background:#E65100;margin-right:6px;border-radius:2px;"></span>Tinggi (55% - 74%)</div>',
        '<div><span style="display:inline-block;width:12px;height:12px;background:#FBC02D;margin-right:6px;border-radius:2px;"></span>Sedang (35% - 54%)</div>',
        '<div><span style="display:inline-block;width:12px;height:12px;background:#2E7D32;margin-right:6px;border-radius:2px;"></span>Rendah (< 35%)</div>',
        '<div style="margin-top:6px;padding-top:6px;border-top:1px solid #ECEFF1;"><span style="display:inline-block;width:12px;height:12px;background:#1E88E5;margin-right:6px;border-radius:50%;"></span>Animasi Hujan Per Jam</div>',
        '<div style="margin-top:4px;"><span style="display:inline-block;width:12px;height:12px;background:#78909C;margin-right:6px;border-radius:2px;"></span>Trajektori Asap (Wind Plume)</div>',
        '</div>'
    ]
    peta.get_root().html.add_child(folium.Element("".join(baris_legenda)))

    folium.LayerControl(collapsed=False).add_to(peta)
    peta.save(FILE_OUTPUT_HTML)
    print(f"Dashboard web interaktif berhasil diperbarui: {FILE_OUTPUT_HTML}")

if __name__ == "__main__":
    bangun_peta_web()

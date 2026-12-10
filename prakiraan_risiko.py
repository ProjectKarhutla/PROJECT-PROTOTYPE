import os
import json
import requests
import geopandas as gpd
from datetime import datetime, timezone, timedelta

FILE_KABUPATEN = "data_spasial/batas_kabupaten.geojson"
FILE_OUTPUT_PREDIKSI = "prediksi_risiko.json"
DISCORD_WEBHOOK_URL = os.environ.get("DISCORD_WEBHOOK_URL", "")

def muat_kabupaten_wgs84():
    if not os.path.exists(FILE_KABUPATEN):
        print("File batas_kabupaten.geojson tidak ditemukan.")
        return None
    gdf = gpd.read_file(FILE_KABUPATEN)
    if gdf.crs is None:
        gdf = gdf.set_crs(epsg=32750)
    if gdf.crs.to_epsg() != 4326:
        gdf = gdf.to_crs(epsg=4326)
    return gdf

def ambil_prakiraan_besok(lat, lon):
    url = (
        "https://api.open-meteo.com/v1/forecast?"
        f"latitude={lat}&longitude={lon}"
        "&daily=temperature_2m_max,relative_humidity_2m_min,precipitation_sum,wind_speed_10m_max"
        "&timezone=Asia%2FMakassar&forecast_days=2"
    )
    for _ in range(2):
        try:
            res = requests.get(url, timeout=15).json()
            daily = res.get("daily", {})
            # Indeks 1 adalah hari besok (indeks 0 hari ini)
            if len(daily.get("time", [])) >= 2:
                return {
                    "tanggal_besok": daily["time"][1],
                    "suhu_max": float(daily["temperature_2m_max"][1]),
                    "kelembapan_min": float(daily["relative_humidity_2m_min"][1]),
                    "hujan_mm": float(daily["precipitation_sum"][1]),
                    "angin_max": float(daily["wind_speed_10m_max"][1])
                }
        except Exception:
            continue
    return None

def hitung_probabilitas_karhutla(cuaca):
    """
    Menghitung indeks probabilitas titik api (0-100%) berdasarkan
    kombinasi suhu maksimum, kekeringan udara (RH min), kecepatan angin,
    dan faktor peredam curah hujan.
    """
    suhu = cuaca["suhu_max"]
    rh = cuaca["kelembapan_min"]
    hujan = cuaca["hujan_mm"]
    angin = cuaca["angin_max"]

    # Komponen skor masing-masing variabel (total maksimal 100)
    skor_suhu = max(0.0, min(30.0, (suhu - 27.0) * 4.5))
    skor_kering = max(0.0, min(40.0, (85.0 - rh) * 0.85))
    skor_angin = max(0.0, min(15.0, angin * 0.75))

    # Faktor kekeringan curah hujan (hujan > 5 mm meredam risiko secara signifikan)
    if hujan == 0:
        skor_hujan = 15.0
    elif hujan < 2.0:
        skor_hujan = 10.0
    elif hujan < 5.0:
        skor_hujan = 4.0
    else:
        skor_hujan = -20.0

    probabilitas = int(round(max(2.0, min(98.0, skor_suhu + skor_kering + skor_angin + skor_hujan))))

    if probabilitas >= 75:
        kategori = "EKSTREM"
        warna = "#B71C1C"
    elif probabilitas >= 55:
        kategori = "TINGGI"
        warna = "#E65100"
    elif probabilitas >= 35:
        kategori = "SEDANG"
        warna = "#FBC02D"
    else:
        kategori = "RENDAH"
        warna = "#2E7D32"

    return probabilitas, kategori, warna

def jalankan_prediksi():
    gdf = muat_kabupaten_wgs84()
    if gdf is None:
        return

    dt_wita = datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=8)))
    hasil_prediksi = {}
    tanggal_target = "-"

    # Gabungkan poligon berdasarkan nama kabupaten (karena Kotabaru/Batola punya beberapa pulau/poligon)
    kolom_nama = "KAB" if "KAB" in gdf.columns else gdf.columns[0]
    gdf_dissolved = gdf.dissolve(by=kolom_nama, as_index=False)

    for _, row in gdf_dissolved.iterrows():
        nama_kab = str(row[kolom_nama]).strip()
        centroid = row.geometry.centroid
        cuaca = ambil_prakiraan_besok(centroid.y, centroid.x)

        if cuaca:
            tanggal_target = cuaca["tanggal_besok"]
            prob, kategori, warna = hitung_probabilitas_karhutla(cuaca)
            hasil_prediksi[nama_kab] = {
                "kabupaten": nama_kab,
                "tanggal": tanggal_target,
                "probabilitas": prob,
                "kategori": kategori,
                "warna": warna,
                "suhu_max": cuaca["suhu_max"],
                "kelembapan_min": cuaca["kelembapan_min"],
                "hujan_mm": cuaca["hujan_mm"],
                "angin_max": cuaca["angin_max"]
            }

    output_data = {
        "waktu_analisis": dt_wita.strftime("%d %b %Y, %H:%M WITA"),
        "tanggal_prediksi": tanggal_target,
        "wilayah": hasil_prediksi
    }

    with open(FILE_OUTPUT_PREDIKSI, "w") as f:
        json.dump(output_data, f, indent=2)

    print(f"Prediksi risiko titik api untuk {tanggal_target} berhasil disimpan ({len(hasil_prediksi)} wilayah).")

    # Kirim ringkasan ke Discord jika dijalankan manual atau pada pukul 07.00 WITA
    event_name = os.environ.get("GITHUB_EVENT_NAME", "")
    if DISCORD_WEBHOOK_URL and (event_name == "workflow_dispatch" or (dt_wita.hour == 7 and dt_wita.minute < 15)):
        urut_risiko = sorted(hasil_prediksi.values(), key=lambda x: x["probabilitas"], reverse=True)
        baris_pesan = [
            f"**PRAKIRAAN POTENSI TITIK API (KARHUTLA) — {tanggal_target}**",
            "Analisis meteorologi berbasis prakiraan suhu, kelembapan, angin & curah hujan:\n"
        ]
        for w in urut_risiko[:5]:
            baris_pesan.append(
                f"• **{w['kabupaten']}**: **{w['probabilitas']}% ({w['kategori']})** "
                f"| Suhu {w['suhu_max']}°C, RH {w['kelembapan_min']}%, Hujan {w['hujan_mm']} mm"
            )
        try:
            requests.post(DISCORD_WEBHOOK_URL, json={"content": "\n".join(baris_pesan)}, timeout=10)
        except Exception as e:
            print(f"Gagal mengirim ringkasan prediksi ke Discord: {e}")

if __name__ == "__main__":
    jalankan_prediksi()

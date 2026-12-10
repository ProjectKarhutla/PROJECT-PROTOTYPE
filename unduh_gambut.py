import os
import requests
import geopandas as gpd
from shapely.geometry import shape

OUTPUT_GEOJSON = "data_spasial/batas_gambut.geojson"
FILE_KABUPATEN = "data_spasial/batas_kabupaten.geojson"

# Daftar endpoint ArcGIS REST publik KLHK untuk Kesatuan Hidrologis Gambut (KHG)
ENDPOINT_KHG = [
    "https://geoportal.menlhk.go.id/server/rest/services/jsdg/KHG/MapServer/0/query",
    "https://geoportal.menlhk.go.id/server/rest/services/PPKH/KHG/MapServer/0/query",
    "https://sigap.menlhk.go.id/server/rest/services/KLHK/Kesatuan_Hidrologis_Gambut/MapServer/0/query"
]

# Bounding Box Kalimantan Selatan (WGS 1984)
BBOX_KALSEL = "114.1,-4.3,116.6,-1.3"

def unduh_data_khg():
    os.makedirs("data_spasial", exist_ok=True)
    gdf_hasil = None

    for url in ENDPOINT_KHG:
        print(f"Mencoba menarik data dari: {url}")
        params = {
            "where": "1=1",
            "geometry": BBOX_KALSEL,
            "geometryType": "esriGeometryEnvelope",
            "inSR": "4326",
            "spatialRel": "esriSpatialRelIntersects",
            "outFields": "*",
            "returnGeometry": "true",
            "outSR": "4326",
            "f": "geojson"
        }
        try:
            resp = requests.get(url, params=params, timeout=45)
            if resp.status_code == 200:
                data = resp.json()
                features = data.get("features", [])
                if features:
                    gdf_hasil = gpd.GeoDataFrame.from_features(features, crs="EPSG:4326")
                    print(f"Berhasil menarik {len(gdf_hasil)} poligon KHG.")
                    break
        except Exception as e:
            print(f"Gagal mengakses {url}: {e}")

    if gdf_hasil is None or gdf_hasil.empty:
        print("Server KLHK sedang tidak merespons atau tidak ada fitur ditemukan.")
        return

    # Potong (Clip) persis mengikuti batas administratif Kalimantan Selatan jika tersedia
    if os.path.exists(FILE_KABUPATEN):
        try:
            gdf_kalsel = gpd.read_file(FILE_KABUPATEN)
            if gdf_kalsel.crs is None:
                gdf_kalsel = gdf_kalsel.set_crs(epsg=32750)
            if gdf_kalsel.crs.to_epsg() != 4326:
                gdf_kalsel = gdf_kalsel.to_crs(epsg=4326)
            gdf_hasil = gpd.clip(gdf_hasil, gdf_kalsel)
            print("Poligon KHG berhasil dipotong (Clip) sesuai batas Kalimantan Selatan.")
        except Exception as e:
            print(f"Peringatan saat proses clip: {e}")

    # Sederhanakan geometri (~150 meter) agar ukuran GeoJSON ringan (< 5 MB)
    gdf_hasil["geometry"] = gdf_hasil["geometry"].simplify(tolerance=0.0015, preserve_topology=True)
    gdf_hasil = gdf_hasil[~gdf_hasil.is_empty]

    gdf_hasil.to_file(OUTPUT_GEOJSON, driver="GeoJSON")
    print(f"File spasial gambut berhasil disimpan ke: {OUTPUT_GEOJSON}")

if __name__ == "__main__":
    unduh_data_khg()

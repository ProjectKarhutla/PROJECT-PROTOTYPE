import os
import json
import requests
import pandas as pd
from datetime import datetime, timezone, timedelta
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

WEBHOOK_REKAP = os.environ.get("WEBHOOK_REKAP")
FILE_RIWAYAT = "riwayat_hotspot.json"
FILE_CSV_EKSPOR = "data_hotspot_kalsel.csv"
FILE_GRAFIK = "grafik_mingguan.png"

def muat_data_riwayat():
    if not os.path.exists(FILE_RIWAYAT):
        return pd.DataFrame()
    try:
        with open(FILE_RIWAYAT, "r") as f:
            data = json.load(f)
        # Ambil hanya catatan berbentuk dictionary (format terstruktur baru)
        data_bersih = [item for item in data if isinstance(item, dict)]
        return pd.DataFrame(data_bersih)
    except Exception as e:
        print(f"Gagal membaca riwayat: {e}")
        return pd.DataFrame()

def buat_grafik_mingguan(df_minggu, rentang_str):
    fig, ax = plt.subplots(figsize=(7.5, 4.2), dpi=150)

    if df_minggu.empty:
        ax.text(0.5, 0.5, "NIHIL TITIK PANAS\nTidak ada kejadian titik panas terdeteksi dalam 7 hari terakhir",
                ha="center", va="center", fontsize=11, fontweight="bold", color="#2E7D32")
        ax.set_xlim(0, 1)
        ax.set_ylim(0, 1)
        ax.set_axis_off()
    else:
        rekap_kab = df_minggu["kabupaten"].value_counts().sort_values(ascending=True)
        bars = ax.barh(rekap_kab.index, rekap_kab.values, color="#D32F2F", edgecolor="#7F0000", height=0.55)
        ax.set_xlabel("Jumlah Titik Panas (Hotspot)", fontsize=9.5, fontweight="bold")
        ax.set_title(f"SEBARAN TITIK PANAS KALIMANTAN SELATAN\nPeriode: {rentang_str}",
                     fontsize=10.5, fontweight="bold", pad=12)
        ax.grid(axis="x", linestyle="--", alpha=0.5)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)

        for bar in bars:
            lebar = bar.get_width()
            ax.text(lebar + 0.1, bar.get_y() + bar.get_height()/2, f"{int(lebar)}",
                    va="center", ha="left", fontsize=9, fontweight="bold")

    plt.tight_layout()
    plt.savefig(FILE_GRAFIK, bbox_inches="tight")
    plt.close(fig)

def jalankan_rekap_mingguan():
    if not WEBHOOK_REKAP:
        print("Error: WEBHOOK_REKAP belum diatur di GitHub Secrets.")
        return

    dt_wita = datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=8)))
    tgl_akhir = dt_wita.date()
    tgl_awal = tgl_akhir - timedelta(days=7)
    rentang_str = f"{tgl_awal.strftime('%d %b %Y')} – {tgl_akhir.strftime('%d %b %Y')}"

    df_semua = muat_data_riwayat()

    # 1. Ekspor seluruh database riwayat ke file CSV siap buka di ArcMap/Excel
    if not df_semua.empty:
        kolom_urutan = [
            "id", "tanggal", "waktu_wita", "latitude", "longitude",
            "kabupaten", "status_gambut", "status_kawasan", "satelit", "confidence", "frp"
        ]
        kolom_tersedia = [k for k in kolom_urutan if k in df_semua.columns]
        df_semua[kolom_tersedia].to_csv(FILE_CSV_EKSPOR, index=False)
        print(f"Database CSV diperbarui: {len(df_semua)} total rekaman disimpan ke {FILE_CSV_EKSPOR}.")
    else:
        # Buat file CSV kosong ber-header jika belum ada rekaman
        pd.DataFrame(columns=[
            "id", "tanggal", "waktu_wita", "latitude", "longitude",
            "kabupaten", "status_gambut", "status_kawasan", "satelit", "confidence", "frp"
        ]).to_csv(FILE_CSV_EKSPOR, index=False)

    # 2. Filter data 7 hari terakhir untuk laporan mingguan
    if not df_semua.empty and "tanggal" in df_semua.columns:
        df_semua["tgl_dt"] = pd.to_datetime(df_semua["tanggal"], errors="coerce").dt.date
        df_minggu = df_semua[(df_semua["tgl_dt"] >= tgl_awal) & (df_semua["tgl_dt"] <= tgl_akhir)].copy()
    else:
        df_minggu = pd.DataFrame()

    buat_grafik_mingguan(df_minggu, rentang_str)

    if df_minggu.empty:
        total_titik = 0
        titik_gambut = 0
        kab_tertinggi = "Nihil"
        frp_maks = 0.0
        warna_embed = 3066993
        ringkasan = "✅ Tidak ada kejadian titik panas yang terdeteksi di wilayah Kalimantan Selatan selama 7 hari terakhir."
    else:
        total_titik = len(df_minggu)
        titik_gambut = int(df_minggu["is_gambut"].sum()) if "is_gambut" in df_minggu.columns else 0
        kab_tertinggi = df_minggu["kabupaten"].value_counts().index[0]
        jml_kab_tertinggi = df_minggu["kabupaten"].value_counts().iloc[0]
        kab_tertinggi_str = f"{kab_tertinggi} ({jml_kab_tertinggi} titik)"
        frp_maks = df_minggu["frp"].max() if "frp" in df_minggu.columns else 0.0
        warna_embed = 15105570
        ringkasan = f"Tercatat **{total_titik} titik panas** selama sepekan terakhir dengan konsentrasi tertinggi di **{kab_tertinggi_str}**."
        kab_tertinggi = kab_tertinggi_str

    embed = {
        "title": "📊 LAPORAN EVALUASI MINGGUAN EWS KARHUTLA KALSEL",
        "description": f"**Periode Pantauan:** {rentang_str}\n{ringkasan}",
        "color": warna_embed,
        "fields": [
            {"name": "🔥 Total Titik Panas (7 Hari)", "value": f"`{total_titik} titik`", "inline": True},
            {"name": "🌱 Kejadian di Lahan Gambut", "value": f"`{titik_gambut} titik`", "inline": True},
            {"name": "💥 Energi Api Maks (FRP)", "value": f"`{frp_maks} MW`", "inline": True},
            {"name": "📍 Wilayah Konsentrasi Tertinggi", "value": f"**{kab_tertinggi}**", "inline": False},
            {"name": "💾 Pembaruan Basis Data GIS", "value": f"File `{FILE_CSV_EKSPOR}` telah diperbarui otomatis di repositori GitHub (siap olah ArcMap/Excel).", "inline": False}
        ],
        "image": {"url": f"attachment://{FILE_GRAFIK}"},
        "footer": {"text": "Rekap Otomatis Mingguan • EWS Karhutla Kalimantan Selatan"}
    }

    payload = {
        "username": "REKAP MINGGUAN KALSEL",
        "embeds": [embed]
    }

    with open(FILE_GRAFIK, "rb") as img:
        res_discord = requests.post(
            WEBHOOK_REKAP,
            data={"payload_json": json.dumps(payload)},
            files={"file": (FILE_GRAFIK, img, "image/png")},
            timeout=20
        )

    if res_discord.status_code in [200, 204]:
        print("Laporan evaluasi mingguan berhasil dikirim ke Discord.")
    else:
        print(f"Gagal mengirim rekap mingguan: {res_discord.text}")

if __name__ == "__main__":
    jalankan_rekap_mingguan()

# PFMS V1.0.30.4 — Release Guide

## Upgrade dari V1.0.30.3
1. Backup repository GitHub dan Google Sheets.
2. Ekstrak `PFMS_V1.0.30.4_PATCH_ONLY.zip`.
3. Upload isi ZIP ke root repository dengan mempertahankan struktur folder.
4. Jangan mengganti `.streamlit/secrets.toml`, token Gemini, atau kredensial Google.
5. Deploy ulang aplikasi.
6. Pastikan footer/version indicator menampilkan `1.0.30.4`.

## Smoke test
1. Buat atau pastikan terdapat satu record dengan tanggal lelang kemarin.
2. Pastikan record tersebut tidak tampil di dropdown utama `Muat objek tersimpan untuk koreksi / analisis ulang`.
3. Buka expander `Arsip objek dengan tanggal lelang yang sudah lewat`; pastikan record lama muncul dan dapat dimuat.
4. Pastikan objek bertanggal hari ini dan masa depan tetap tampil di dropdown utama.
5. Pastikan objek tanpa tanggal tetap tampil dengan label `Tanggal belum ditetapkan`.
6. Pada dashboard, pastikan tanggal setor/ tanggal lelang lampau tidak muncul di `Jadwal lelang dan batas setor terdekat`.
7. Pastikan objek Jade Sudimoro dengan tanggal 23 Desember 2026 tetap muncul dan batas setor 22 Desember 2026 juga tampil ketika kedua tanggal belum lewat.
8. Pastikan project management, histori analisis, dan Google Sheets tidak kehilangan record.

## Catatan
Filter tanggal menggunakan tanggal lokal Asia/Jakarta dari aplikasi. Hari lelang yang sama dengan tanggal hari ini tetap ditampilkan. Properti kedaluwarsa tidak dihapus; akses tetap tersedia dari arsip.

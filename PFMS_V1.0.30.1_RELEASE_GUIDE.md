# PFMS V1.0.30.1 — Release Guide

## Upgrade
Baseline: V1.0.30  
Target: V1.0.30.1  
Jenis: compatibility hotfix untuk Gemini structured output.

1. Backup repository/source V1.0.30 dan data Google Sheets.
2. Extract isi `pfms-v1.0.30.1-gemini-schema-hotfix-patch.zip` ke root repository, pilih overwrite/replace untuk file yang diminta.
3. Jangan menghapus atau mengganti `.streamlit/secrets.toml`. Patch tidak memuat file secrets.
4. Deploy/restart Streamlit. Tidak ada migration Google Sheets dan tidak ada dependency baru.
5. Periksa versi aplikasi menampilkan V1.0.30.1.

## Smoke test wajib di staging
1. Buka Analisa Objek Lelang → Editor Analisa Awal Terpadu.
2. Tempelkan kembali laporan Jade Sudimoro H1-35 yang sebelumnya gagal.
3. Pastikan proses tidak lagi mengeluarkan error schema `exclusiveMinimum`.
4. Pastikan hasil parsing tampil sebagai draft dan belum diterapkan sampai Owner menyetujuinya.
5. Periksa LT objek 72 m²; LB objek tetap ditandai estimasi 36–40 m²; limit Rp130.000.000; uang jaminan Rp26.000.000; tanggal lelang 23 Desember 2026.
6. Periksa sepuluh pembanding: harga/URL yang tidak memiliki kutipan sumber listing yang cocok harus ditahan untuk verifikasi, bukan dipaksakan masuk ke valuasi.
7. Periksa fasilitas, tiga kelompok risiko, buyer persona dan 12 item BoQ.
8. Jalankan ulang laporan yang identik: cache V1.0.30.1 dapat digunakan setelah hasil baru berhasil disimpan.

## Catatan
Patch mengubah hanya validasi schema parser dan metadata versi/dokumentasi/tes. Aturan strict-positive tetap dipertahankan oleh Pydantic di sisi aplikasi. Tes lokal tidak menggantikan uji live Gemini API di staging.

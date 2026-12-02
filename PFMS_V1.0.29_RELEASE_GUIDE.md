# PFMS V1.0.29 — Release & Upgrade Guide

## 1. Paket

- `pfms-v1.0.29-location-risk-upgrade-patch.zip`: patch file-level untuk upgrade dari source V1.0.28.
- `property-flipper-management-system-v1.0.29.zip`: full source V1.0.29.
- Patch ini tidak mengganti `.streamlit/secrets.toml`, kredensial, atau konfigurasi rahasia deployment.

## 2. Upgrade dari V1.0.28

1. Buat backup repository/source V1.0.28 dan database Google Sheets sebelum deploy.
2. Unduh dan ekstrak patch ZIP ke root repository V1.0.28, dengan mempertahankan struktur folder.
3. Jangan menimpa atau menghapus `.streamlit/secrets.toml` milik deployment.
4. Pastikan `config.py` menampilkan `APP_VERSION = "1.0.29"`.
5. Jalankan tes lokal dan deploy ke environment staging terlebih dahulu. Perhatikan log aplikasi saat memuat properti lama.
6. Jalankan smoke test pada bagian 3 sebelum dipakai untuk keputusan bidding.

Tidak diperlukan migrasi header/tab Google Sheets. Data tambahan dalam Risk Register disimpan di payload JSON `input_data`/`latest_analysis` yang sudah digunakan oleh sistem. Tab `RISK_REGISTER` standalone tidak ditambah kolom; saat properti dimuat kembali, nilai editor dipulihkan dari snapshot JSON.

## 3. Smoke test yang direkomendasikan

Gunakan properti uji/staging, bukan langsung mengubah catatan objek aktif.

### A. Data lama dan Location Intelligence
- Muat satu record yang dibuat pada V1.0.28 dan pastikan form tetap terbuka serta data lama tidak hilang.
- Isi catatan lokasi yang sudah ada dengan contoh seperti: `Tier: suburban/economic; Gerbang tol 4 km / 8 menit; Stasiun 6,5 km; Pasar 900 m; terdapat riwayat genangan; truk besar sering melintas`.
- Pastikan panel Location Intelligence mengidentifikasi tier, fasilitas dan kategori, proximity, risiko genangan, serta truk.
- Pastikan jarak/waktu ditandai sebagai catatan Owner, bukan rute terverifikasi.
- Pastikan sinyal risiko yang belum ditautkan/ditelaah muncul sebagai review Bid Readiness.

### B. Tanpa penyesuaian angka
- Biarkan `exit_price_discount_pct` dan `holding_delay_months` kosong pada Risk Register.
- Pastikan catatan lokasi saja tidak otomatis mengubah FMV/ARV, holding cost, atau MAO.
- Pastikan sistem hanya menampilkan sinyal review dan permintaan verifikasi.

### C. Dampak risiko yang memiliki dasar
- Pada satu risiko aktif, masukkan contoh diskon `10`, tambahan holding `2`, dan dasar dampak tertulis (contoh: bukti riwayat genangan dari wawancara beberapa warga dan foto tanda bekas air; ganti dengan bukti nyata yang tersedia).
- Analisa ulang dan periksa nilai exit mentah versus nilai setelah penyesuaian.
- Pastikan dua bulan tambahan masuk ke total holding, biaya holding, kebutuhan kas, stress test, asumsi durasi Monte Carlo, dan hasil MAO/maximum bid.
- Pastikan laporan Markdown/DOCX/PDF mengungkap nilai mentah dan nilai setelah penyesuaian.

### D. Validasi dasar dan status risiko
- Hapus `impact_basis` tetapi pertahankan angka diskon/delay. Sistem harus menolak menerapkan angka tersebut dan menampilkan readiness review.
- Ubah status menjadi Mitigated, Resolved, atau Closed. Pastikan diskon/delay tidak lagi diterapkan.
- Uji lebih dari satu risiko aktif untuk memeriksa diskon multiplikatif serta penjumlahan bulan holding.

### E. Laporan dan keputusan
- Pastikan enam skenario Buyer-Aware Exit dari Python tidak tertukar oleh Gemini.
- Pastikan hasil bid ceiling tidak meningkat ketika risiko terukur memperburuk harga exit atau memperpanjang holding, dengan input lain tetap sama.
- Periksa cash available, reserve, deposit, dan kebutuhan dana aktual secara terpisah sebelum mengambil keputusan.

## 4. Menjalankan pengujian lokal

Dari root repository:

```bash
python -m pytest -q
python -m compileall -q app.py config.py core reports services storage tests
```

Hasil pada runtime build V1.0.29: **328 tests passed** dan compileall berhasil.

## 5. Batas validasi runtime

Build ini diuji dengan automated tests serta ekspor laporan lokal. Runtime ini tidak memiliki Streamlit, Google Sheets client libraries/credential live, atau Gemini API credential untuk menjalankan aplikasi end-to-end pada deployment. Karena itu, lakukan smoke test staging setelah patch dipasang. Jangan anggap hasil automated tests sebagai bukti integrasi live.

## 6. Rollback

Jika smoke test gagal, hentikan penggunaan build baru untuk keputusan bidding dan pulihkan source backup V1.0.28. Karena tidak ada migrasi header Google Sheets, rollback source tidak membutuhkan rollback skema; tetapi backup payload dan spreadsheet tetap disarankan sebelum deploy.

## 7. Catatan model

- Owner FMV/ARV diisi sebagai indikasi sebelum diskon risiko.
- Satu total diskon risiko saat ini diterapkan konsisten pada FMV AS-IS dan ARV AFTER REPAIR.
- Jarak/waktu fasilitas dari catatan Owner belum diverifikasi melalui layanan peta.
- Risk discount/delay adalah input deterministik yang memiliki dasar, bukan probabilitas kejadian empiris. Monte Carlo belum melakukan event sampling untuk setiap risiko secara tersendiri.

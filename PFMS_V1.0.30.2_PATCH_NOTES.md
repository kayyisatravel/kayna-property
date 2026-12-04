# PFMS V1.0.30.2 — Patch Notes

**Tanggal rilis:** 4 Desember 2026  
**Basis:** V1.0.30.1  
**Tipe:** Perbaikan integrasi Comparable, BoQ/RAB, dan underwriting gate

## 1. Comparable: semua kandidat tetap terlihat, hanya evidence kuat yang aktif

- Setiap kandidat pembanding bernama yang diekstrak dari laporan awal dipertahankan di Comparable Editor.
- Kandidat hanya masuk valuasi utama bila kutipan sumber cocok, harga dibuktikan oleh kutipan, nama/kompleks tertaut ke kutipan, dan URL listing individual tervalidasi serta terhubung ke listing.
- Kandidat yang belum memenuhi syarat tidak dibuang. Harga ekstraksi dipertahankan sebagai **kandidat**, catatan verifikasi ditampilkan, dan tanda `Keluarkan dari valuasi utama?` aktif secara default.
- Kandidat pending tidak dikirim ke pemeriksaan pasar Gemini; Gemini tidak dapat menghapus gate evidence tersebut. Owner harus memverifikasi bukti dan mengedit flag secara sadar.
- Jumlah kandidat, yang tervalidasi otomatis, dan yang pending ditampilkan terpisah.

**Implikasi:** daftar pembanding tidak lagi tampak hanya satu baris ketika sumber laporan memuat banyak kandidat, tetapi data yang belum tervalidasi juga tidak boleh memperkuat FMV/ARV.

## 2. BoQ terpadu menjadi sumber Step 4

- Bila BoQ dari Unified Initial Analysis sudah dimuat, Step 4 menggunakan editor BoQ yang sama sebagai sumber utama.
- Parser tabel RAB lama dan permintaan Gemini kedua tidak dijalankan ulang untuk isi BoQ yang sama.
- Baris BoQ dengan prioritas kosong/tidak dikenal menjadi `Disarankan`; label eksplisit `Bersyarat`, `Opsional`, dan `Tidak diperlukan` tetap dipertahankan.
- Harga satuan hanya berasal dari Pricebook Python atau override manual Owner yang tercatat; harga buatan Gemini tidak dipakai dalam kalkulasi.
- Rentang kuantitas yang terbalik dikosongkan dengan catatan verifikasi, bukan menyebabkan parser gagal.

## 3. RAB parsial tidak boleh disamakan dengan Rp0 atau RAB lengkap

- Kuantitas atau harga satuan kosong/nol pada item yang masuk lingkup dihitung sebagai item belum terharga.
- Subtotal item yang sudah memiliki harga tetap terlihat sebagai **subtotal parsial**.
- Jumlah item terharga, item belum terharga, dan kelengkapan RAB ditampilkan secara eksplisit.
- Jika scope renovasi wajib belum lengkap, PFMS menahan profit/ROI/MAO REPAIR, stress test finansial, Monte Carlo dan skenario Buyer Exit AFTER REPAIR sampai RAB dilengkapi.
- Analisis AS-IS tetap dihitung terpisah tanpa membebankan biaya renovasi.

## 4. Konsistensi FMV AS-IS dan ARV AFTER REPAIR

Jika ARV hasil kalkulasi lebih rendah dari FMV AS-IS untuk aset yang sama, jalur AFTER REPAIR ditandai perlu rekonsiliasi. PFMS tidak menggunakan pasangan nilai yang bertentangan untuk menghitung profit atau MAO REPAIR.

## 5. Kompatibilitas

- Versi aplikasi: `1.0.30.2`.
- Versi cache parser ditingkatkan agar hasil ekstraksi lama tidak dipakai dengan aturan baru.
- Tidak ada migrasi header/schema Google Sheets.
- Tidak ada perubahan pada `.streamlit/secrets.toml`; file rahasia tidak disertakan di paket rilis.
- Dependency baru tidak ditambahkan.

## 6. Batasan

Pemeriksaan lokal tidak menggantikan smoke test deploy Streamlit, panggilan Gemini live, dan koneksi Google Sheets pada environment milik Owner. Lakukan smoke test setelah deploy menggunakan salinan database dan kredensial yang sudah tersedia di environment deploy.

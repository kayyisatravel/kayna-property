# PFMS V1.0.28 — Release Guide & Smoke Test

## Upgrade target

Patch ini ditujukan untuk repository PFMS **V1.0.27**.

## Cara menerapkan

1. Backup branch/repository V1.0.27 yang sedang digunakan.
2. Ekstrak `pfms-v1.0.28-buyer-aware-exit-upgrade-patch.zip` ke root repository dengan mempertahankan struktur folder.
3. Pastikan file baru `core/buyer_exit_engine.py` ikut masuk.
4. Jangan mengganti atau menghapus `.streamlit/secrets.toml`.
5. Commit dan deploy ulang melalui alur deployment yang biasa digunakan.
6. Pastikan versi aplikasi menampilkan `1.0.28`.

Full source dapat digunakan untuk instalasi baru, bukan untuk menimpa konfigurasi rahasia deployment yang sudah ada.

## Cara input harian — hanya tiga paket data

1. **Koordinat objek:** gunakan latitude/longitude yang sudah ada pada Langkah 1.
2. **Listing sekitar:** gunakan tabel pembanding yang sudah ada. Isi sekitar 10 listing unik paling relevan bila tersedia. URL individual, harga, LT/LB, kondisi dan sumber tetap perlu diperiksa.
3. **Lingkungan dan kondisi terlihat:** di Langkah 2, buka expander `Informasi lokasi & fasilitas sekitar` dan isi 5–10 poin singkat. Deskripsi fasad, catatan survei dan foto yang sudah ada digunakan kembali untuk kondisi bangunan.

Tidak wajib membuat laporan panjang dan tidak perlu mengirim hasil prompt besar dari AI eksternal.

## Smoke test setelah deploy

### A. Form dan pemuatan data lama

- Buka objek baru dan objek tersimpan dari V1.0.27.
- Pastikan objek lama tetap dapat dimuat meskipun belum memiliki `location_context`.
- Isi koordinat, catatan lokasi/fasilitas, deskripsi visual dan foto.
- Pindah Langkah 2 → 3 → 4 → kembali ke Langkah 2; pastikan semua input tetap tampil.

### B. Comparable

- Masukkan 3–10 listing unik jika tersedia.
- Pastikan listing duplikat tidak otomatis dihapus.
- Pastikan harga, LT/LB, URL, kondisi dan tanggal tetap sesuai setelah impor/parsing.

### C. Buyer-Aware Exit

- Jalankan analisis dengan FMV as-is dan ARV setelah repair yang memiliki dasar.
- Pastikan muncul dua strategi: AS-IS dan AFTER REPAIR.
- Masing-masing menampilkan Fast, Base dan Optimistic bila ketiga nilai tersedia.
- Pastikan AS-IS tidak menghitung RAB renovasi; AFTER REPAIR tetap memakai RAB dan contingency.
- Pastikan biaya penguasaan, legal, holding, marketing dan cadangan risiko tetap dipertahankan pada AS-IS.
- Bila FMV as-is atau ARV tidak tersedia, pastikan PFMS menampilkan alasan dan tidak mengarang angka.

### D. MAO, BEP dan Monte Carlo

- Periksa MAO ROI minimum dan ceiling GO pada masing-masing strategi.
- Periksa BEP/stress-test pada masing-masing strategi.
- Periksa Monte Carlo pada harga limit untuk AS-IS dan AFTER REPAIR.
- Ubah `selling_months`; pastikan asumsi waktu pemasaran dan holding ikut berubah.
- Ubah rentang Monte Carlo; pastikan hasil berubah dan peringatan frekuensi simulasi bersyarat tetap tampil.

### E. Gemini

- Perbarui AI Feasibility Brief.
- Pastikan analisis memuat positioning lokasi, buyer segments, substitusi pasar dan rekomendasi strategi exit.
- Pastikan Gemini tidak mengganti angka Python dan menyebut waktu pemasaran sebagai asumsi, bukan Days on Market empiris.
- Bila Gemini tidak tersedia, keluaran Python tetap tampil.

### F. Memo

- Unduh DOCX, PDF dan Markdown.
- Pastikan tabel enam exit scenario serta MAO/BEP/Monte Carlo per strategi muncul.
- Pastikan nomor bab dan tabel lain tetap terjaga.

## Validasi yang telah dilakukan secara lokal

- `python -m py_compile` untuk app/config/core/services/reports/storage/tests.
- `pytest -q`: 316 passed.
- Validasi fungsi pure-Python untuk enam scenario, no-data, as-is cost stripping, dan financial integration.
- Uji render/ekspor DOCX dan PDF dengan snapshot uji.

## Batas pengujian

Streamlit tidak tersedia di runtime lokal ini dan instalasi paket melalui jaringan gagal. Karena itu, render widget real-time dan deployment Streamlit Cloud belum diuji langsung. Google Sheets dan Gemini API juga belum diuji memakai kredensial deployment Owner.

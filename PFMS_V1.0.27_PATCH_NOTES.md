# PFMS V1.0.27 — Probabilistic Underwriting & Model Governance

## Ringkasan

V1.0.27 memperluas PFMS dari analisis skenario deterministik menjadi analisis ketidakpastian yang dapat diulang dan diaudit. Rilis ini tidak mengubah otoritas Owner dan tidak mengklaim probabilitas hasil investasi yang belum dikalibrasi dengan outcome transaksi Kayna.

## Perubahan utama

### 1. Monte Carlo underwriting
- Simulasi triangular untuk exit value, renovation overrun, holding period, dan penggunaan cadangan.
- Jumlah iterasi dapat dipilih 1.000, 5.000, 10.000, atau 20.000; seed dapat diulang.
- Output P10/P50/P90 untuk exit, profit, ROI, kebutuhan kas, holding, overrun dan pemakaian cadangan.
- Frekuensi simulasi profit negatif, memenuhi ROI minimum, memenuhi ROI GO, dan kekurangan kas.
- Menjalankan simulasi pada harga limit dan model bid ceiling bila tersedia.
- Menampilkan Spearman rank correlation untuk faktor yang paling berkaitan dengan ROI di dalam sampel simulasi.
- Shared stress factors menghubungkan tekanan pasar dengan exit/holding dan tekanan eksekusi dengan overrun/holding/reserve use.

**Peringatan:** frekuensi simulasi adalah hasil bersyarat pada distribusi/rentang/seed/asumsi dependensi input. Ini bukan probabilitas empiris atau jaminan hasil proyek nyata. Sensitivitas Spearman juga bukan hubungan kausal atau korelasi historis.

### 2. Valuation triangulation
- Comparable Market Model.
- Land + Depreciated Replacement Cost, jika nilai tanah per m², luas referensi, biaya bangun, depresiasi, elastisitas ukuran dan sumber dimasukkan. Kontribusi tanah memakai power-law size adjustment yang dapat diatur Owner; alpha default 0,8 adalah asumsi sensitivitas, bukan kalibrasi lokal.
- NOI Capitalization, jika sewa pasar, rasio biaya operasi, cap rate dan sumber tersedia.
- Tidak ada weighted average arbitrer.
- Nilai berbasis sewa tetap terpisah dari estimasi harga jual end-user.
- Income cross-check kini menggunakan NOI setelah biaya operasi, bukan sewa bruto.

### 3. Potensi duplikasi comparable
- Menandai kandidat duplikat berdasarkan ID objek, URL, alamat/nama, koordinat, dimensi dan harga.
- Tidak menghapus baris otomatis; Owner harus memverifikasi.

### 4. Model governance
- Dokumentasi metode aktif dan metode yang ditunda (Bayesian, Kalman, conformal prediction, survival analysis, learned ensemble).
- Menjelaskan data historis yang perlu dikumpulkan untuk kalibrasi lokal.

## Kompatibilitas
- Tidak ada perubahan tab/header/skema Google Sheets.
- Data baru berada pada payload/snapshot analisis yang sudah ada.
- Tidak ada dependency Python baru; Monte Carlo memakai standard library.
- `.streamlit/secrets.toml` tidak disertakan atau diubah.

## Pengujian lokal
- Automated regression suite: **308 passed**.
- `py_compile` seluruh modul: lulus.
- Simulasi 5.000 iterasi pada fixture tes selesai sekitar 0,9 detik; 20.000 iterasi sekitar 3,5 detik pada lingkungan uji ini. Waktu produksi bergantung pada resource deployment.
- Pengujian memo Markdown/DOCX/PDF termasuk pengecekan disclaimer dan tabel sensitivitas: lulus.
- ZIP integrity dan pemeriksaan secrets/cache: lulus setelah packaging.

## Batasan yang belum diuji
- Tidak ada live test pada Streamlit Cloud, Google Sheets, dan Gemini API dengan credential deployment pengguna.
- Belum ada kalibrasi ke histori closing Kayna; Monte Carlo adalah conditional scenario simulation, bukan real-world probability.
- Belum ada Kalman/Bayesian/Conformal/Survival model aktif karena struktur dan jumlah outcome lokal belum memadai untuk estimasi yang bertanggung jawab.

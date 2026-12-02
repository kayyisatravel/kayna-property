# PFMS V1.0.29 — Location Intelligence & Risk-Adjusted Underwriting

## Tujuan

Mengintegrasikan catatan lokasi yang sudah diinput Owner dan Risk Register ke dalam alur underwriting yang sudah berjalan. Perubahan ini tidak menambahkan form lokasi baru dan tidak mengganti Market Engine, Buyer-Aware Exit Engine, atau Python Financial Calculator.

## Data yang digunakan

- Catatan `survey.location_context` yang sudah ada.
- Koordinat dan data objek yang sudah ada.
- Comparable listings yang sudah ada.
- Risk Register yang sudah ada, dengan tiga kolom input tambahan: `exit_price_discount_pct`, `holding_delay_months`, dan `impact_basis`.

## Location Intelligence

Ekstraksi deterministik membaca:

- Banjir, genangan, rob, dan kata-kata terkait drainase/afvoer.
- Truk/kendaraan berat, kemacetan, bottleneck, dan akses jalan/parkir terbatas.
- Tier/kelas kawasan yang dinyatakan eksplisit Owner.
- Karakter kawasan yang disebut Owner seperti suburban/peri-urban, perdesaan/sawah, perumahan, industri/logistik, dan mixed-use.
- Kategori fasilitas: transportasi, pendidikan, kesehatan, perdagangan, sosial-keagamaan, dan industri/logistik.
- Angka jarak dan waktu yang ditulis eksplisit berdekatan dengan nama fasilitas. Angka disimpan bersama bukti teks, unit asli dan hasil normalisasi. Sistem tidak menghitung rute atau mengklaim jarak terverifikasi.
- Persona pembeli dan katalis infrastruktur yang disebut eksplisit dalam catatan Owner.

Setiap sinyal tetap berstatus catatan Owner atau hipotesis Owner. Ekstraksi bukan geocoding, pemeriksaan lapangan, verifikasi sumber eksternal, atau skor demand. Catatan lokasi yang berisi risiko tetapi belum tertaut/ditelaah muncul sebagai item review Bid Readiness.

## Risk Register dan dampak finansial

Kolom opsional:

1. `exit_price_discount_pct`: diskon indikasi exit per risiko (maksimum 50% per baris).
2. `holding_delay_months`: tambahan holding per risiko (maksimum 36 bulan per baris).
3. `impact_basis`: sumber/alasan tertulis yang mendasari dampak.

Aturan:

- Angka diskon/delay tidak diterapkan jika `impact_basis` kosong. Sistem menampilkan masalah tersebut sebagai readiness review.
- Diskon untuk risiko aktif digabung secara multiplikatif; diskon gabungan dibatasi sampai 90%.
- Tambahan holding dari risiko aktif dijumlahkan.
- Baris berstatus `Mitigated`, `Resolved`, atau `Closed` tidak lagi menerapkan diskon, delay, atau cadangan risiko.
- Cadangan risiko (`cost_reserve`) menaikkan kebutuhan kas termasuk buffer; bukan biaya aktual dalam perhitungan profit sampai benar-benar digunakan.
- Catatan lokasi bebas tidak otomatis menghasilkan diskon harga atau tambahan Days-on-Market.

### Jalur integrasi

- Diskon harga yang diberi dasar diterapkan ke FMV AS-IS dan ARV AFTER REPAIR; nilai mentah sebelum diskon tetap disimpan untuk audit.
- Tambahan holding masuk ke total durasi proyek dan biaya holding.
- Nilai exit dan tambahan holding diteruskan ke Buyer-Aware Exit, financial stress test, Monte Carlo, kebutuhan kas/liquidity dan perhitungan maximum bid/MAO.
- Rasio auction limit terhadap FMV AS-IS dihitung ulang setelah diskon risiko.
- Bid Readiness memberi review atas risiko lokasi yang belum tertaut atau belum dinilai dampaknya. Ini bukan hard-stop otomatis; hard stop tetap perlu konfirmasi Owner pada input yang memang termasuk hard stop.

## Batasan model

- Diskon gabungan saat ini diterapkan konsisten pada indikasi FMV AS-IS dan ARV AFTER REPAIR. Owner harus memastikan nilai input adalah indikasi sebelum diskon risiko agar tidak double-count.
- Sistem belum memiliki histori empiris lokal yang cukup untuk mempelajari berapa persen dampak banjir/truk/akses atau berapa bulan keterlambatan yang lazim. Karena itu, Owner harus memasukkan dampak numerik dan dasarnya secara eksplisit.
- Jarak/waktu yang diekstrak dari catatan bukan jarak rute Google Maps atau waktu tempuh terverifikasi. Sumber/tanggal dan validasi lapangan tetap tanggung jawab Owner.
- Fasilitas, karakter kawasan, katalis infrastruktur, dan persona pembeli adalah konteks untuk interpretasi, bukan bukti closing price atau demand aktual.
- Monte Carlo tetap bersyarat pada distribusi asumsi Owner; penambahan risk delay tidak mengubahnya menjadi probabilitas empiris.

## Penyimpanan dan kompatibilitas

- Tidak ada perubahan `storage/gsheets_db.py` atau header/tab Google Sheets.
- Kolom input risiko tambahan disimpan dalam `input_data` dan `latest_analysis` pada payload JSON yang sudah ada di `PROPERTIES`/`ANALYSIS_HISTORY`.
- Tab `RISK_REGISTER` terpisah tetap menggunakan skema lama; ia tidak menyimpan tiga kolom baru sebagai kolom mandiri. Saat objek dimuat kembali, form menggunakan snapshot JSON lengkap.
- Tidak ada dependency Python baru dan tidak ada perubahan pada `.streamlit/secrets.toml`.

## Validasi lokal

- `pytest -q`: 328 passed.
- `python -m compileall -q app.py config.py core reports services storage tests`: passed.
- Markdown, DOCX dan PDF report integration tested, termasuk bukti kedekatan fasilitas dan before/after risk-adjusted exit.
- Streamlit UI live, Google Sheets credentials dan Gemini API tidak diuji pada runtime ini. Lakukan smoke test deployment sesuai release guide.

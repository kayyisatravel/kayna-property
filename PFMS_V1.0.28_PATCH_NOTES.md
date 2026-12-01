# PFMS V1.0.28 — Buyer-Aware Exit Intelligence

## Tujuan

V1.0.28 membuat PFMS menilai properti dari sisi produk yang akan dibeli oleh calon pembeli, tanpa mengganti PFMS dengan prompt atau laporan AI eksternal. PFMS tetap menjadi pusat input, kalkulasi, histori, underwriting, Monte Carlo dan keputusan Owner.

## Input Owner yang dipertahankan tetap ringkas

1. **Koordinat objek:** memakai field latitude/longitude yang sudah ada di Langkah 1.
2. **Listing sekitar objek:** memakai editor pembanding yang sudah ada. Rekomendasi sekitar 10 listing unik paling relevan; duplikasi antarportal harus ditinjau, bukan dihitung berkali-kali.
3. **Kawasan dan kondisi fisik:** satu catatan opsional baru untuk fasilitas/akses/karakter lingkungan. Deskripsi fasad, catatan survei, dan foto survei yang sudah ada dipakai kembali untuk kondisi bangunan yang terlihat.

Tidak ada upload laporan AI eksternal, prompt master besar, atau formulir lokasi terpisah.

## Perubahan utama

### Buyer-Aware Exit Intelligence

PFMS kini membentuk dua strategi:

- **AS-IS:** penjualan tanpa RAB renovasi. Biaya penguasaan, legal, holding, pemasaran, dan cadangan risiko proyek tetap dipertahankan sesuai input.
- **AFTER REPAIR:** memakai RAB, allowance, contingency, dan cadangan kondisi sesuai input Owner.

Setiap strategi mempunyai tiga skenario:

- Fast: harga konservatif/kompetitif, asumsi pemasaran 70% dari `selling_months` Owner.
- Base: harga dasar, memakai `selling_months` Owner.
- Optimistic: harga atas yang tersedia dari Market Engine, dengan waktu pemasaran minimal tambahan 2 bulan atau 150% dari asumsi dasar.

Untuk tiap skenario, Python menghitung harga exit indikatif, waktu pemasaran asumsi, total holding, anggaran renovasi/cadangan, profit bersih dan Project ROI all-in.

### Integrasi finansial per strategi

Kedua strategi sekarang memiliki referensi tersendiri:

- MAO berdasarkan floor ROI minimum.
- Ceiling referensi untuk GO.
- Break-even / stress-test.
- Monte Carlo pada harga limit lelang.

AS-IS tidak dikenai biaya RAB/contingency renovasi yang memang tidak dikerjakan, tetapi biaya penguasaan, legal, holding, pemasaran dan cadangan risiko tidak dihapus.

### Gemini Buyer Intelligence

Gemini menerima koordinat, catatan fasilitas/lingkungan Owner, deskripsi kondisi bangunan, listing yang telah diinput, dan enam skenario Python. Gemini diminta untuk:

- menginterpretasikan positioning subpasar;
- mengidentifikasi hipotesis buyer segment;
- membandingkan alternatif/substitusi hanya jika datanya tersedia;
- menjelaskan trade-off AS-IS versus AFTER REPAIR;
- mengkritisi asumsi yang tidak didukung.

Gemini tidak boleh mengarang jarak, fasilitas, demografi, pendapatan, harga transaksi, harga exit, atau waktu penjualan.

## Batasan penting

- Waktu penjualan masih berupa asumsi perencanaan dari `selling_months` yang dimasukkan Owner. Ini belum merupakan estimasi Days on Market empiris.
- Harga skenario berasal dari indikasi Market Engine yang cocok dengan kondisi atau input Owner yang diberi label provisional. Jika dasar FMV/ARV tidak tersedia, PFMS tidak menciptakan nilai pengganti.
- Monte Carlo mengukur hasil di dalam rentang input yang ditetapkan; Monte Carlo tidak memvalidasi kebenaran ARV atau permintaan pasar.
- Buyer persona merupakan hipotesis analitis, bukan fakta demografi terverifikasi.
- Sekitar 10 listing adalah target praktis, bukan syarat keras. Kualitas dan keunikan listing lebih penting daripada jumlah.

## Kompatibilitas

- Tidak ada perubahan tab/header atau migrasi Google Sheets.
- Catatan lokasi tersimpan pada payload survei/analisis yang sudah ada.
- Hasil exit tersimpan sebagai bagian dari snapshot analisis.
- Tidak ada dependency Python baru.
- `.streamlit/secrets.toml` tidak disertakan atau ditimpa.

## Validasi lokal

- Regression test: 316 passed.
- Python compile dan AST checks: passed.
- AS-IS/AFTER-REPAIR cost separation: passed.
- Six-scenario output dan unavailable-value behavior: passed.
- Strategy-specific MAO/BEP/Monte Carlo: covered by underwriting tests.
- Markdown, DOCX dan PDF output: passed.
- Live Streamlit Cloud, Google Sheets dan Gemini API belum diuji. Paket Streamlit tidak tersedia di lingkungan lokal dan instalasi jaringan tidak dapat dilakukan.

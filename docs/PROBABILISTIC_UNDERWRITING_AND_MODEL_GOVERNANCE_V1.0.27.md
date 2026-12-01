# PFMS V1.0.27 — Probabilistic Underwriting & Model Governance

## Tujuan

PFMS memperluas underwriting deterministik menjadi analisis ketidakpastian yang dapat diaudit. Peran tetap dipisahkan:

- **Python:** sumber tunggal angka, biaya, ROI, simulasi, dan diagnostik.
- **Gemini Flash:** membaca konteks, menguji asumsi, dan menjelaskan trade-off berdasarkan output Python.
- **Owner:** menetapkan asumsi, mengonfirmasi bukti, menilai toleransi risiko, dan membuat keputusan final.

Tidak ada probabilitas empiris yang boleh diklaim sebelum model dikalibrasi dengan outcome transaksi Kayna yang memadai.

## 1. Metode yang aktif pada V1.0.27

### 1.1 Monte Carlo triangular

Engine mengambil:
- Rentang nilai exit dari Market Engine (minimum, most likely/base, maximum).
- Rentang renovation overrun (minimum, most likely, maximum).
- Rentang total holding period.
- Rentang persentase pemakaian cadangan risiko.
- Kas tersedia pada tanggal lelang.

Distribusi triangular dipakai karena Owner dapat memasukkan tiga titik yang mudah dipahami: minimum, paling mungkin, dan maksimum. Engine menjalankan 1.000–20.000 iterasi (default UI 5.000) dan dapat diulang melalui seed.

Engine memakai shared latent stress factors agar beberapa variabel tidak dianggap independen sepenuhnya:
- Tekanan pasar yang lebih tinggi cenderung menurunkan exit price dan memperpanjang holding.
- Tekanan eksekusi yang lebih tinggi cenderung meningkatkan renovation overrun, pemakaian cadangan, dan holding.

Hubungan ini merupakan **asumsi struktural simulasi**, bukan korelasi historis Kayna. Owner perlu mengubah rentang input bila bukti lapangan berbeda.

Output:
- P10/P50/P90 untuk exit price, profit, ROI, kebutuhan kas, holding, overrun, dan pemakaian cadangan.
- Frekuensi simulasi rugi, mencapai ROI minimum, mencapai ROI GO, dan kekurangan kas.
- Perhitungan dilakukan terpisah pada harga limit dan model bid ceiling jika tersedia.
- Spearman rank correlation antara input simulasi (exit, overrun, holding, reserve use) dan ROI untuk menunjukkan faktor yang paling memengaruhi hasil di dalam simulasi.

**Batas interpretasi:** frekuensi hasil adalah frekuensi bersyarat pada distribusi, parameter, seed, dan asumsi dependensi yang dipilih. Angka seperti "82% mencapai ROI 25%" hanya berarti 82% sampel simulasi di bawah asumsi tersebut memenuhi ambang. Itu bukan probabilitas empiris proyek nyata akan mencapai ROI 25%, bukan jaminan hasil, dan bukan confidence level statistik dari pasar.

Spearman rank correlation adalah diagnostik sensitivitas di dalam sampel simulasi; bukan bukti sebab-akibat dan bukan korelasi historis.

### 1.2 Valuation triangulation / ensemble diagnostic

V1.0.27 menampilkan metode independen berdampingan:
1. Comparable Market Model (hasil Market Engine).
2. Land + Depreciated Replacement Cost (hanya bila Owner mengisi nilai tanah per m², luas referensi unit rate, biaya pengganti baru, depresiasi, elastisitas ukuran, dan basis sumber). Kontribusi tanah menggunakan `U_land × LT_ref × (LT_subject / LT_ref)^alpha`; alpha 1.0 linear, alpha <1 menunjukkan asumsi diminishing marginal contribution. Alpha default 0.8 adalah parameter sensitivitas Owner, bukan koefisien pasar lokal yang sudah dikalibrasi. Nilai ZNT atau unit rate yang berlaku langsung per seluruh luas harus dinilai secara terpisah; Owner dapat memakai alpha 1.0 jika basis unit rate memang linear.
3. NOI Capitalization (hanya bila Owner mengisi sewa pasar, rasio biaya operasi, cap rate, dan basis sumber).

Metode income menggunakan:

`NOI = Sewa bruto tahunan × (1 − rasio biaya operasi)`

`Indikasi nilai pendapatan = NOI / cap rate`

Nilai income capitalization **tidak dimasukkan** ke median cross-check harga jual end-user, sebab nilai berbasis sewa tidak otomatis sama dengan harga jual rumah untuk dihuni pemilik.

**Batas rilis:** triangulasi Cost Approach di atas adalah cross-check terpisah berbasis input Owner; ia belum melakukan residual land extraction otomatis pada setiap comparable listing. Power-law size adjustment pada V1.0.27 hanya berlaku di cross-check Cost Approach, bukan mengganti formula utama Comparable Market Engine. Model residual per listing, depresiasi komponen per pembanding, dan kalibrasi koefisien ukuran lokal perlu fase khusus serta data spesifikasi bangunan yang lebih lengkap. Jangan menganggap angka cross-check sebagai nilai appraisal.

Median cross-check hanya ditampilkan saat sekurang-kurangnya dua metode cross-check tersedia. Tidak ada bobot yang dibuat-buat. Status konvergen/divergen hanya menyatakan kedekatan angka antar metode yang diinput, bukan bukti akurasi pasar. Model biaya tanah/bangunan adalah cross-check indikatif, bukan appraisal; kualitasnya tergantung bukti nilai tanah, luas referensi, alpha, biaya pengganti baru, dan depresiasi.

Jika dua metode menggunakan sumber dasar yang sama (misalnya nilai tanah Cost Approach diambil dari listing yang juga masuk Comparable Market), keduanya tidak sepenuhnya independen. Owner harus menulis basis sumber secara transparan; sistem tidak dapat memverifikasi independensi sumber hanya dari catatan teks.

### 1.3 Deduplikasi / entity-resolution candidate

Engine memberi tanda kandidat listing duplikat menggunakan kombinasi:
- `underlying_property_id` yang sama;
- URL sama;
- kemiripan alamat/nama;
- koordinat dalam radius 100 meter;
- kemiripan LT, LB, dan harga.

Sistem **tidak menghapus otomatis**. Owner harus meninjau foto, alamat lengkap, nomor rumah, agen, dan sumber listing. Beberapa rumah di satu cluster memang dapat memiliki dimensi dan harga mirip.

## 2. Metode yang sengaja belum diaktifkan

### 2.1 Bayesian updating

Belum layak mengubah skor probabilitas risiko 1–5 menjadi posterior otomatis. Risk Register saat ini menyimpan penilaian subjektif dan status mitigasi, belum memiliki dataset outcome berulang (kejadian terjadi/tidak terjadi, exposure, tanggal, biaya aktual, dan hasil mitigasi).

Untuk mengaktifkan Bayesian updating, Kayna perlu merekam prior/assumption, bukti baru, event exposure, outcome aktual, serta biaya/dampak. Tanpa outcome, posterior hanya akan memberi tampilan matematis terhadap opini.

### 2.2 Kalman filter / time-series state estimation

Belum diaktifkan untuk menyaring listing individual. Kalman lebih tepat untuk mengestimasi tren indeks harga kawasan dari observasi berurutan (misalnya indeks bulanan per segmen dan kecamatan), bukan untuk mengidentifikasi apakah dua portal memuat rumah yang sama.

Sebelum dipakai, Kayna perlu memiliki indeks berkala yang konsisten, tanggal observasi, komposisi segmen yang stabil, penanda perubahan sumber, dan data yang tidak tercampur antara asking dan closing.

### 2.3 Conformal prediction

Belum digunakan untuk menyebut P10/P90 sebagai prediction interval terkalibrasi. Untuk itu diperlukan pasangan prediksi historis dan harga closing aktual yang tidak digunakan saat melatih/menyetel model, dipisahkan secara kronologis dan geografis. Kalibrasi harus diuji ulang ketika pasar atau komposisi data berubah.

### 2.4 Survival analysis / Days on Market

Belum diaktifkan karena perlu data listing start date, update/relist dates, sold/withdrawn/censored status, dan tanggal closing. Listing yang hilang dari portal tidak boleh otomatis dianggap terjual.

### 2.5 Ensemble berbobot otomatis

Belum dilakukan. Bobot model tidak boleh dipilih hanya karena terlihat profesional. Bobot perlu dikalibrasi terhadap harga closing out-of-sample, segmentasi lokasi dan jenis properti, serta pemantauan error tiap metode.

## 3. Data historis yang perlu dikumpulkan Kayna

Agar metode di atas dapat berkembang dari model asumsi menjadi model terkalibrasi, simpan minimal:

### Per listing/comparable
- ID objek fisik jika diketahui; URL; portal; agen/pemilik; tanggal ditemukan; tanggal publikasi/update.
- Alamat atau pin koordinat; cluster/kelurahan/kecamatan.
- Asking awal, histori perubahan harga, asking terakhir, penawaran yang diterima jika diketahui, harga transaksi aktual jika terverifikasi.
- LT, LB, bentuk tanah, lebar muka, lantai, kamar, akses, jenis hak, umur dan kondisi.
- As-is atau siap huni, detail renovasi, fasilitas, banjir/akses/lingkungan.

### Per proyek Kayna
- Harga bid, tanggal lelang, biaya akuisisi aktual, RAB awal, RAB revisi, biaya aktual, contingency terpakai.
- Status penghuni, lama pengosongan, biaya negosiasi/pengosongan, keterlambatan legal.
- Tanggal mulai renovasi, selesai renovasi, mulai listing, penurunan harga, penawaran, closing atau tidak terjual.
- Harga closing terverifikasi, biaya penjualan, profit aktual, modal dan cash-flow dates.
- Forecast saat keputusan dibuat dan hasil aktualnya.

Jangan mengisi outcome yang tidak diketahui dengan nol atau menganggap listing menghilang sebagai sold.

## 4. Tata kelola model dan aturan penggunaan harian

1. Simpan seed dan parameter distribusi bersama snapshot analisis agar hasil dapat direproduksi.
2. Tampilkan asumsi Owner terpisah dari fakta dan hasil Python.
3. Jangan tampilkan frekuensi simulasi sebagai probabilitas empiris.
4. Jangan otomatis mengubah GO/HOLD atau MAO hanya karena Monte Carlo menghasilkan frekuensi tertentu. Hasil menjadi bahan pertimbangan Owner dan alat stress testing.
5. Bila market range tidak tersedia atau tidak defensible, jangan menjalankan Monte Carlo dan jangan membuat ROI/MAO palsu.
6. Jangan memasukkan rental capitalization ke harga jual end-user tanpa penjelasan.
7. Tandai potensi comparable duplikat untuk review; jangan hapus otomatis.
8. Perubahan asumsi/rules harus menghasilkan snapshot analisis baru; jangan mengubah histori secara diam-diam.
9. Pemantauan model harus membandingkan estimasi lama dengan hasil aktual dan mencatat bias (over/under valuation), MAE/MAPE atau metrik lain yang sesuai per segmen.

## 5. Kapan metode lanjutan dapat diaktifkan

- Bayesian: setelah tersedia event/outcome terstruktur untuk tiap jenis risiko.
- Kalman/time series: setelah tersedia seri waktu indeks pasar per area/segmen dengan definisi yang konsisten.
- Conformal: setelah ada dataset prediksi-vs-closing yang dipisahkan out-of-sample dan cukup representatif per segmen.
- Survival analysis: setelah histori listing, relisting, penarikan iklan, dan closing/censored lengkap.
- Learned ensemble / hedonic: setelah ada observasi cukup dan validasi out-of-sample yang mencegah overfitting geografis/waktu.

Tidak ada angka minimum sampel tunggal yang berlaku untuk semua model. Kecukupan data bergantung pada jumlah fitur, variasi geografis, segmentasi, tingkat noise, dan desain validasi.

## 6. Referensi metodologis

- NIST, *Uncertainty Machine*: https://uncertainty.nist.gov/ — distribusi input, ketidakpastian dan korelasi.
- NIST, *Monte Carlo methods for uncertainty evaluation*: https://www.nist.gov/ — penggunaan simulasi untuk propagation of uncertainty.
- RICS, *Comparable evidence in real estate valuation*: https://www.rics.org/ — pemeriksaan dan pembobotan bukti comparable, kehati-hatian terhadap asking price.
- Zillow, *How does the Zestimate work?*: https://www.zillow.com/zestimate/ — contoh AVM skala besar dan ketergantungan pada ketersediaan data lokal/property attributes; bukan desain yang dapat langsung disalin tanpa dataset setara.
- Conformal prediction for real-estate AVM: gunakan sebagai referensi penelitian setelah Kayna memiliki data closing lokal yang sesuai; jangan mengklaim interval terkalibrasi sebelum backtesting.

# PFMS V1.0.30 — Unified Initial Analysis Intake & Intelligent Field Mapping

## Ringkasan

V1.0.30 menambahkan satu editor untuk menempelkan laporan analisa awal lengkap. Satu proses terstruktur dengan Gemini mengekstrak informasi yang tersedia ke draft Langkah 1–4 PFMS. Python kemudian menormalisasi nilai, memeriksa bukti terhadap teks sumber, menandai konflik, dan menyiapkan draft untuk ditinjau Owner sebelum diterapkan.

## Fitur utama

1. **Unified Initial Analysis Editor**
   - Input satu narasi riset awal yang panjang.
   - Parser mengekstrak identitas lelang/properti, survei, lokasi/fasilitas, risiko, pembanding, Buyer Demand, panduan valuasi analis, dan BoQ.
   - Hasil ditampilkan sebagai preview sebelum diterapkan.

2. **Intelligent Field Mapping**
   - Langkah 1: identitas objek, informasi lelang, luas, spesifikasi, dan data sertifikat yang dilaporkan.
   - Langkah 2: kondisi fisik, akses, lokasi, fasilitas, catatan penghunian, dan Risk Register.
   - Langkah 3: pembanding pasar, asking price, segmentasi, dan sumber listing yang dapat dipetakan.
   - Langkah 4: item BoQ, volume, satuan, kategori renovasi, dan harga satuan Pricebook Python jika cocok.
   - Persona pembeli, motivasi, key selling points, affordability notes dan buyer objections diteruskan ke konteks intelijen lokasi.

3. **Evidence & consistency guardrails**
   - Harga pembanding tidak diterapkan ke editor jika harga tidak cocok dengan kutipan sumber baris listing.
   - URL hanya dikaitkan bila tertulis dalam laporan, dekat dengan bukti baris listing, harga cocok, label listing cocok, dan domain sesuai platform.
   - Jarak dan waktu fasilitas diperiksa menggunakan satuan terpisah; angka yang tidak cocok dengan kutipan ditahan untuk pemeriksaan.
   - Label severity risiko tidak diubah menjadi skor probability/impact.
   - Discount exit, cadangan biaya, dan holding delay numerik hanya diterima jika nilainya dan labelnya didukung kutipan sumber.
   - Status penghunian, legalitas terverifikasi, dan keselamatan struktur tidak pernah dikonfirmasi otomatis dari narasi atau foto.
   - Rentang rekomendasi harga analis disimpan sebagai panduan Owner, bukan sebagai hasil FMV/ARV Python.
   - Item BoQ diberi harga satuan oleh Python Pricebook bila ada pasangan yang aman; item yang tidak dikenali tetap belum dihargai.

4. **Review & apply**
   - Default: isi kolom kosong dan gabungkan tabel tanpa duplikasi.
   - Opsi kedua: ganti field/tabel terkait dengan hasil laporan.
   - Manual editors tetap tersedia dan tetap dapat dikoreksi Owner.
   - Conflict, missing/unverified evidence, dan pembanding yang belum terpetakan dapat dilihat sebelum apply.

5. **Cache & API usage**
   - Cache key menggabungkan hash laporan, versi schema parser, dan model Gemini.
   - Session cache dibatasi untuk menyimpan maksimal 10 hasil terbaru.
   - Cache terstruktur permanen memanfaatkan kolom `DOCUMENTS.extraction_json` dan `document_hash` yang sudah ada.
   - Raw narrative penuh tidak disimpan; yang tersimpan adalah structured extraction, source hash, dan kutipan bukti field-level.
   - Token input/output dan jumlah percobaan API ditampilkan bila metadata tersedia dari API.

## Kompatibilitas

- Dibangun di atas V1.0.29.
- Langkah 1–4 dan seluruh editor manual lama tetap tersedia.
- Parser dokumen pengumuman lelang resmi tetap terpisah untuk cross-check tanggal dan ketentuan KPKNL.
- Tidak ada migrasi tab/header/skema Google Sheets.
- Tidak ada dependency Python baru.
- `.streamlit/secrets.toml`, `.env`, dan credential deployment tidak disertakan dan tidak ditimpa.

## Batasan yang diketahui

- Parser mengolah teks laporan. Foto atau PDF resmi tetap menggunakan parser dokumen lelang/foto yang tersedia; gambar yang hanya disebut dalam teks tetapi tidak dilampirkan tidak bisa diperiksa oleh parser narasi.
- URL yang tidak terhubung dekat dengan bukti listing akan dikosongkan dan memerlukan pemetaan manual. Ini sengaja konservatif agar tidak salah sumber.
- Parsing adalah ekstraksi dari informasi yang diberikan, bukan validasi eksternal bahwa informasi tersebut benar.
- Jarak dan waktu masih merupakan klaim laporan sampai diverifikasi melalui rute independen.
- Satuan biaya Pricebook merupakan screening PFMS, bukan quotation kontraktor atau HSPK resmi.
- Jika laporan sangat panjang dan output Gemini terpotong, sistem menolak apply dan meminta laporan diringkas/dipecah. Hasil parsial tidak diterapkan diam-diam.

## Validasi build

Lihat `PFMS_V1.0.30_VALIDATION.txt` untuk hasil tes dan pemeriksaan paket. Live Streamlit, Google Sheets, dan Gemini API deployment belum diuji dari lingkungan build lokal.

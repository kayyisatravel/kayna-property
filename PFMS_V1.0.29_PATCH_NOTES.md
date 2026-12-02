# PFMS V1.0.29 — Patch Notes

**Upgrade target:** V1.0.28  
**Release date:** 2 December 2026  
**Release type:** Location Intelligence & Risk-Adjusted Underwriting

## Ringkasan

V1.0.29 menutup kesenjangan antara catatan lokasi Owner, Risk Register, dan hasil underwriting. Sistem memakai kembali catatan lokasi yang sudah ada, tanpa menambah form panjang dan tanpa mengganti alur utama empat langkah.

## Perubahan utama

### 1. Location Intelligence
- Mengidentifikasi indikasi banjir/genangan/rob/drainase, lalu lintas truk/kemacetan, serta kendala akses.
- Mengelompokkan fasilitas yang secara eksplisit disebut dalam catatan: transportasi, pendidikan, kesehatan, perdagangan, sosial-keagamaan, dan industri/logistik.
- Mengekstrak jarak/waktu yang tertulis dekat nama fasilitas, menyimpan bukti asli dan normalisasi unit. Ini bukan jarak rute yang diverifikasi.
- Mengambil tier/karakter kawasan, sinyal persona pembeli, dan katalis infrastruktur yang tertulis eksplisit.
- Menandai sinyal Owner yang belum ditautkan atau belum ditelaah sebagai review Bid Readiness.

### 2. Risk Register
Tiga kolom opsional ditambahkan ke editor risiko yang sudah ada:

| Kolom | Fungsi | Batas input |
|---|---|---:|
| `exit_price_discount_pct` | Penyesuaian indikasi harga exit atas risiko yang memiliki dasar | 0–50% per risiko aktif |
| `holding_delay_months` | Tambahan waktu proyek akibat risiko | 0–36 bulan per risiko aktif |
| `impact_basis` | Bukti/alasan yang mendasari angka | Wajib bila diskon atau delay diisi |

Diskon antar-risiko digabung secara multiplikatif dan dibatasi maksimal 90%; delay dijumlahkan. Risiko berstatus Mitigated, Resolved, atau Closed tidak lagi diterapkan. Catatan lokasi bebas tidak menghasilkan potongan harga atau keterlambatan secara otomatis.

### 3. Dampak sampai keputusan investasi
- Diskon berbasis risiko diteruskan ke indikasi FMV AS-IS dan ARV AFTER REPAIR, dengan nilai sebelum penyesuaian tetap tersedia untuk audit.
- Tambahan bulan holding meningkatkan biaya holding, total kebutuhan modal, dan estimasi waktu proyek.
- Nilai exit serta holding yang sudah disesuaikan digunakan oleh Buyer-Aware Exit, financial stress test, Monte Carlo duration assumptions, liquidity/cash requirement, dan perhitungan MAO / maximum bid.
- Rasio auction limit terhadap FMV AS-IS dihitung ulang setelah penyesuaian risiko.
- Gemini menerima temuan Location Intelligence yang terstruktur dan tetap diwajibkan memakai enam skenario Buyer-Aware Exit dari Python sebagai sumber angka.

### 4. Laporan dan penyimpanan
- Markdown, DOCX, dan PDF menampilkan temuan lokasi, status sumber Owner, fasilitas/proximity yang diekstrak, serta harga exit mentah versus harga setelah penyesuaian risiko.
- Tidak ada perubahan header/tab Google Sheets. Kolom risiko baru tersimpan di payload JSON properti/analisis yang sudah ada. Tab `RISK_REGISTER` terpisah tetap memakai skema lama.
- Tidak ada dependency Python baru. `.streamlit/secrets.toml` tidak disertakan atau ditimpa.

## Batasan yang harus diketahui

1. Satu diskon gabungan saat ini diterapkan konsisten ke FMV AS-IS dan ARV AFTER REPAIR. Masukkan Owner FMV/ARV sebelum diskon risiko agar tidak terjadi double-count.
2. Jarak/waktu hasil ekstraksi adalah catatan Owner, bukan pengukuran rute atau hasil verifikasi independen.
3. Tier, fasilitas, persona, dan katalis infrastruktur tidak otomatis menghasilkan premi harga, skor permintaan, atau estimasi Days-on-Market.
4. Monte Carlo memakai discount/delay sebagai asumsi tetap; engine belum mensimulasikan kejadian risiko secara individual berdasarkan frekuensi empiris.
5. Data baru di Risk Register disimpan melalui snapshot JSON yang sudah ada. Tab `RISK_REGISTER` standalone tidak memiliki kolom mandiri untuk tiga isian baru.

## Validasi

- Regression suite: **328 passed**.
- Python compileall: passed.
- Integrasi ekspor Markdown, DOCX, dan PDF diuji lokal.
- Live Streamlit UI, Google Sheets, dan Gemini API belum diuji di runtime ini karena dependensi/credential live tidak tersedia.

Lihat `PFMS_V1.0.29_RELEASE_GUIDE.md` dan `docs/LOCATION_INTELLIGENCE_AND_RISK_ENGINE_V1.0.29.md` untuk detail implementasi dan smoke test.

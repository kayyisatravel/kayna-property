# PFMS V1.0.30.4 — Patch Notes

## Fokus rilis
Menyaring properti yang tanggal lelangnya sudah lewat dari daftar utama pemuatan objek dan dari agenda tanggal terdekat, tanpa menghapus properti, riwayat analisis, atau event lelang.

## Perubahan
1. Versi aplikasi dinaikkan menjadi `1.0.30.4`.
2. Menambahkan helper tanggal untuk membaca tanggal lelang dari record properti, payload input, atau snapshot analisis terakhir.
3. Menambahkan pemisahan properti menjadi daftar aktif/tanpa tanggal dan arsip lelang lewat.
4. Dropdown utama `Muat objek tersimpan untuk koreksi / analisis ulang` hanya menampilkan lelang yang belum lewat atau objek tanpa tanggal.
5. Menambahkan expander arsip khusus untuk objek dengan tanggal lelang lewat agar histori lama masih dapat dimuat saat diperlukan.
6. Dashboard `Jadwal lelang dan batas setor terdekat` hanya menampilkan tanggal yang belum lewat dan maksimal 60 hari ke depan. Jika tanggal setor jaminan sudah lewat sementara tanggal lelang masih mendatang, hanya tanggal lelang yang ditampilkan.
7. Menambahkan regresi untuk tanggal lampau, hari ini, mendatang, data legacy, dan tanggal setor jaminan yang sudah lewat.

## Tidak berubah
- Tidak ada record Google Sheets yang dihapus.
- Tidak ada perubahan header/schema Google Sheets.
- Tidak ada migrasi database.
- Tidak mengubah aturan underwriting atau identitas properti.
- Properti tanpa tanggal lelang tetap terlihat agar data yang belum lengkap tidak hilang.

## Perilaku tanggal
- Tanggal lelang sebelum hari ini: dipindahkan dari dropdown utama ke arsip.
- Tanggal lelang hari ini: tetap tampil.
- Tanggal lelang mendatang: tetap tampil.
- Tanggal tidak tersedia: tetap tampil dengan label belum ditetapkan.
- Agenda dashboard: hanya event bertanggal hari ini sampai 60 hari mendatang.

# Panduan Implementasi Capstone Smart Contract

## 1. Tujuan dan sumber kebutuhan

Bangun aplikasi deteksi kerentanan smart contract Ethereum yang menggunakan model TF-IDF + XGBoost hasil training, kemudian menyediakan penjelasan dan mitigasi melalui Retrieval-Augmented Generation atau RAG. Aplikasi mencakup akun pengguna, analisis kontrak, riwayat hasil, perbandingan dengan sistem Ethical Hacking lama, serta evaluasi penelitian.

Baca `docs/prd.md` sebelum mengubah kode. PRD menjadi acuan kebutuhan produk, kontrak API, skema data, kriteria penerimaan, dan cakupan pengujian. Dokumen ini mengatur cara agen mengerjakan implementasinya. Jika instruksi pengguna yang lebih baru mengubah kebutuhan, ikuti instruksi tersebut dan sinkronkan dokumentasi yang terdampak.

Lokasi berkas yang telah ditetapkan:

| Berkas atau folder | Lokasi relatif terhadap root proyek |
| --- | --- |
| Panduan agen | `CLAUDE.md` |
| Kebutuhan produk | `docs/prd.md` |
| Seluruh hasil ekstraksi ZIP training | `docs/capstone training result/` |
| Bundle model utama | `docs/capstone training result/bundles/tfidf_xgboost/` |

Folder hasil training mengandung spasi. Gunakan `Path` untuk operasi Python dan kutip path pada perintah shell. Jangan mengganti nama folder pengguna atau menambahkan folder pembungkus yang mengubah lokasi bundle.

## 2. Prinsip pengerjaan

1. Kerjakan aplikasi yang dapat dijalankan dari instalasi baru dengan instruksi yang jelas, migrasi database, konfigurasi contoh, dan pengujian nyata.
2. Gunakan hasil training yang sudah tersedia. Implementasi aplikasi tidak melibatkan training ulang, fitting TF-IDF, pemilihan threshold baru, atau perubahan label model.
3. Pisahkan hasil nyata, contoh pengembangan, dan data pengujian. Data sintetis hanya untuk pengujian yang diberi penanda dan tidak boleh menjadi hasil analisis produksi.
4. Jangan mengklaim fitur selesai hanya karena halaman atau endpoint tersedia. Verifikasi alur pengguna dari input sampai hasil tersimpan dan dapat dibuka kembali.
5. Jika suatu integrasi kekurangan artefak atau kredensial, selesaikan bagian yang dapat dikerjakan dan tampilkan status yang jujur. Jangan mengganti layanan nyata dengan keluaran palsu secara diam-diam.
6. Jangan memperluas produk menjadi platform blockchain, layanan wallet, alat perbaikan kode otomatis, atau sistem training dari antarmuka.
7. Catat perubahan, keputusan teknis, cara menjalankan, dan hasil verifikasi yang membantu pemeliharaan. Jangan menghasilkan laporan akademik atau angka eksperimen yang tidak diminta dan tidak didukung pengujian.

## 3. Struktur dan stack

Gunakan struktur monorepo dengan pembagian tanggung jawab berikut. Detail struktur internal dapat disesuaikan jika tetap konsisten dengan PRD.

| Lokasi | Tanggung jawab |
| --- | --- |
| `apps/web/` | Next.js App Router, React, TypeScript strict, dan Route Handlers sebagai BFF |
| `apps/api/` | FastAPI, autentikasi, akses PostgreSQL, inferensi, retrieval, dan integrasi DeepSeek |
| `apps/api/` | Worker Python terpisah dari proses API, menggunakan modul aplikasi yang sama |
| `docs/` | PRD dan dokumentasi implementasi yang relevan |
| `docs/capstone training result/` | Artefak asli yang diperlakukan sebagai input tetap |

Gunakan pnpm untuk frontend, Tailwind CSS untuk styling, shadcn/ui untuk komponen antarmuka, dan Lucide untuk ikon. Gunakan SQLAlchemy 2, Alembic, serta psycopg untuk PostgreSQL. Pilih versi dependency yang saling kompatibel dan simpan lockfile. Hindari pembaruan dependency tanpa tujuan atau perubahan versi model runtime tanpa pengujian.

Frontend berbicara dengan endpoint pada origin yang sama melalui Next.js Route Handlers. BFF meneruskan permintaan terautentikasi ke FastAPI. Seluruh kredensial DeepSeek dan koneksi database hanya tersedia pada komponen server yang membutuhkannya.

Jalankan ChromaDB sebagai layanan privat dengan penyimpanan persisten. Konfigurasi embedding sentence-transformers harus mengikuti PRD, dapat diatur melalui environment variable, dan dicatat versinya. Jangan menambahkan Redis atau Celery untuk tahap awal. Antrean pekerjaan menggunakan PostgreSQL dan worker Python.

## 4. Integrasi model yang tidak boleh diubah

### 4.1 Pemeriksaan awal artefak

Sebelum membuat wrapper, periksa bahwa folder training berisi `comparison_pipeline.py`, `model_pipeline.py`, `semantic_features.py`, `dataset_pipeline.py`, `requirements.txt`, dan subfolder `bundles/tfidf_xgboost/`.

Bundle TF-IDF harus memuat manifest, schema fitur, label mapping, threshold, vocabulary dan IDF dalam `tfidf.json`, hasil pemeriksaan export, serta delapan classifier JSON. Jangan memakai bundle CodeBERT atau structural sebagai model utama.

Berkas modul asli harus tetap utuh. Loader memeriksa hash `comparison_pipeline.py`, `model_pipeline.py`, schema fitur, TF-IDF, dan classifier. Letakkan wrapper baru di aplikasi backend, di luar folder artefak. Jangan mengubah manifest atau menghitung ulang hash untuk meloloskan berkas yang berbeda.

### 4.2 Loader dan alur prediksi

Gunakan `comparison_pipeline.load_comparison_bundle(bundle_dir, device="cpu", n_jobs=2)`. Fungsi ini mengembalikan dictionary dengan key `manifest`, `models`, dan `vectorizer`. Pastikan modul yang diimpor berasal dari folder artefak yang dimaksud dan tidak tertukar dengan modul bernama sama di lokasi lain.

Tidak ada fungsi `predict_comparison_bundle` dalam artefak. Jangan menggunakan `model_pipeline.predict_bundle`, karena fungsi tersebut membutuhkan fitur hybrid CodeBERT dan structural.

Wrapper sumber Solidity harus menjalankan urutan berikut:

1. Validasi input sebagai string UTF-8 yang tidak kosong sesuai batas aplikasi.
2. Normalisasi dengan `semantic_features._normalise_source` asli.
3. Panggil `vectorizer.transform` pada teks hasil normalisasi.
4. Pertahankan matriks sparse CSR dengan dtype float32 dan urutan indeks yang sudah disortir.
5. Validasi jumlah kolom terhadap `manifest["n_features"]` serta pastikan nilai fitur finite.
6. Jalankan `predict_proba(features)[:, 1]` pada setiap classifier sesuai urutan manifest.
7. Tentukan status kategori dengan `probability >= threshold` dari manifest.
8. Kembalikan delapan kategori beserta skor, threshold, keputusan, dan identitas model.

Jangan melakukan densifikasi matriks. Routing missing value pada input sparse XGBoost merupakan bagian dari perilaku model yang diekspor. Jangan membuat ulang tokenisasi atau mengubah penghapusan komentar dan penanganan literal string.

Label runtime, threshold, urutan classifier, dan dimensi fitur harus dibaca dari artefak. Nilai yang tercantum dalam PRD berfungsi sebagai pemeriksaan konsistensi, bukan konfigurasi alternatif yang terpisah.

### 4.3 Runtime dan provenance

Muat bundle satu kali pada startup setiap proses worker yang memakainya. Jika model juga dipakai dalam proses API, muat sekali melalui lifespan FastAPI. Hindari memuat seluruh model pada setiap request. Inferensi TF-IDF menggunakan CPU dan tidak membutuhkan GPU, encoder CodeBERT, Slither, atau kompilasi Solidity.

Periksa dependency import aktual. Loader asli mengimpor pandas dan Matplotlib melalui modul bersama walaupun endpoint tidak membuat grafik. Jangan menyalin seluruh requirements training ke deployment tanpa meninjau kebutuhannya. Dependensi sentence-transformers untuk RAG dipisahkan secara konseptual dari kebutuhan classifier.

Catat versi library pada manifest dan versi runtime yang benar-benar digunakan. Uji pemuatan serta prediksi terhadap bundle nyata sebelum mengunci dependency deployment. Warning perbedaan versi tidak boleh ditutupi dengan mengubah manifest.

Nilai `deployment_candidate:false` pada manifest tidak boleh diganti. Persiapan layanan aplikasi dan pemeriksaan deployment dilakukan di luar bundle. `roundtrip_check.json` adalah catatan pemeriksaan ketika export, sehingga tidak menggantikan pengujian integrasi aplikasi.

Simpan provenance hasil meliputi identitas dan hash model, threshold, versi pipeline, waktu analisis, serta identitas sumber kode. Prediksi negatif berarti kategori tidak melewati threshold, bukan jaminan kontrak aman. Model hanya menghasilkan penilaian pada tingkat kontrak dan tidak menyediakan lokasi baris rentan, severity, skor keamanan keseluruhan, atau patch otomatis.

## 5. Akun, sesi, dan kepemilikan data

Implementasikan registrasi, login, logout, dan halaman akun sesuai PRD. Hash password dengan Argon2id. FastAPI menerbitkan token sesi acak yang memiliki entropi memadai, lalu PostgreSQL menyimpan hash token, pemilik, masa berlaku, dan status pencabutannya.

Next.js menyimpan token sesi dalam cookie HttpOnly. Gunakan Secure pada deployment HTTPS dan SameSite=Lax. Hindari token di localStorage, query string, respons yang dapat dibaca komponen klien, atau log. Terapkan pemeriksaan origin dan perlindungan CSRF pada operasi yang mengubah data sesuai kontrak BFF.

Backend menentukan pengguna berdasarkan sesi yang valid. Jangan mempercayai `user_id` yang dikirim browser sebagai dasar kepemilikan. Semua akses terhadap analisis, kode sumber, hasil, riwayat, dan pekerjaan harus memeriksa pemiliknya. Terapkan pemeriksaan ini juga pada endpoint detail, retry, pagination, dan polling.

Gunakan error autentikasi yang tidak mengungkap keberadaan akun, pembatasan percobaan login, kedaluwarsa sesi, dan pencabutan sesi saat logout. Jangan menyimpan password mentah, kredensial API, atau isi sesi dalam PostgreSQL JSON yang ditujukan untuk hasil analisis.

## 6. Pekerjaan analisis dan penyimpanan

Permintaan analisis harus disimpan ke PostgreSQL bersama pekerjaan antrean dalam transaksi yang konsisten, kemudian mengembalikan HTTP 202 dan ID analisis. Jangan menjalankan inferensi dan DeepSeek sebagai request panjang melalui Netlify.

Worker mengambil pekerjaan dengan mekanisme leasing dan `FOR UPDATE SKIP LOCKED`. Lepaskan transaksi pengambilan pekerjaan sebelum menjalankan komputasi atau memanggil layanan eksternal. Gunakan lease expiry, heartbeat bila diperlukan, batas percobaan, retry terkontrol, serta perlindungan terhadap worker lama yang mencoba menimpa pekerjaan setelah lease berpindah.

Alur worker:

1. Ambil pekerjaan yang eligible dan tandai kepemilikan lease.
2. Jalankan inferensi menggunakan bundle tetap.
3. Simpan delapan prediksi beserta provenance secara atomik.
4. Jalankan retrieval dan penjelasan RAG untuk kategori yang relevan.
5. Simpan penjelasan, referensi, provenance retrieval, serta status akhirnya.
6. Tandai hasil selesai atau selesai sebagian sesuai kondisi sebenarnya.

Kegagalan DeepSeek tidak boleh menghapus prediksi yang sudah berhasil. Tampilkan status penjelasan yang gagal dan sediakan retry sesuai PRD. Retry penjelasan harus dapat menggunakan prediksi yang sudah tersimpan tanpa menjalankan ulang classifier secara tidak perlu.

Gunakan idempotensi, constraint database, dan batas retry agar polling atau pengulangan request tidak menghasilkan duplikasi analisis maupun konsumsi API yang tidak terkendali. Cocokkan bundle worker dengan hash model pada job sebelum inferensi dan jangan menggantinya diam-diam dengan versi baru. Status yang ditampilkan frontend harus berasal dari backend. Jangan menampilkan status berhasil sebelum transaksi terkait selesai.

## 7. Retrieval dan DeepSeek

Gunakan konfigurasi berikut untuk integrasi yang telah dipilih:

| Konfigurasi | Nilai |
| --- | --- |
| Penyedia | DeepSeek |
| Base URL | `https://api.deepseek.com` |
| Model ID API | `deepseek-flash` |
| Nama tampilan | DeepSeek V4.1 Flash |
| Lokasi API key | Environment backend atau worker |

Jangan menggunakan teks `v4.1-flash` sebagai model ID tanpa dukungan dokumentasi penyedia. Konfigurasi tetap dapat dibaca dari environment agar perubahan resmi penyedia dapat ditangani tanpa mengubah UI.

Bangun ingestion referensi yang dapat diulang, dengan sumber, judul, versi atau tanggal, chunk ID, dan identitas embedding. Koleksi Chroma harus konsisten dengan dimensi serta versi model embedding. Pergantian embedding memerlukan pembangunan ulang indeks yang relevan, bukan fitting ulang classifier.

Gunakan temuan classifier, konteks kode pengguna, dan referensi hasil retrieval sebagai konteks penjelasan sesuai formulir. Ikuti batas dan pemilihan cuplikan deterministik pada PRD, kemudian simpan hash source, rentang dan hash cuplikan, serta versi selektor. Batas konteks LLM tidak boleh memotong source yang masuk classifier. Seleksi cuplikan bukan lokalisasi baris rentan oleh model. Batasi jumlah referensi, waktu request, dan retry. Perlakukan kode Solidity dan isi referensi sebagai data, bukan instruksi sistem. Jangan membiarkan teks dalam kontrak mengubah prompt, mengakses kredensial, atau memicu tindakan di luar analisis.

Validasi keluaran LLM terhadap schema yang disepakati. Referensi yang ditampilkan harus berasal dari chunk yang benar-benar diambil dan mempunyai metadata yang tersimpan. Jangan menerima URL, kutipan, atau dokumen yang dibuat model tanpa kecocokan dengan hasil retrieval.

Jika referensi tidak memadai atau layanan gagal, simpan status yang sesuai dan tampilkan hasil deteksi yang telah tersedia. Jangan mengarang penjelasan seolah-olah berasal dari DeepSeek. Jangan mengubah hasil classifier berdasarkan teks LLM.

## 8. Antarmuka dan perilaku pengguna

Implementasikan halaman autentikasi, analisis kontrak, riwayat, perbandingan sistem, evaluasi, dan akun. Gunakan mockup terang dengan sidebar, permukaan putih, latar abu-abu muda, aksen biru tua, ikon outline, dan tipografi yang mudah dibaca sebagai acuan visual.

Versi gambar tanpa tulisan hanya menjadi referensi geometri dan komposisi. Aplikasi tetap wajib memiliki label navigasi, judul, instruksi, teks tombol, pesan validasi, dan keterangan hasil yang lengkap dalam bahasa Indonesia.

Pada halaman analisis, sediakan input `.sol` dan editor teks, tabel delapan kategori, skor prediksi, threshold, status deteksi, penjelasan, mitigasi, dan referensi. Jangan menamai skor prediksi sebagai akurasi. Jangan menyimpulkan aman hanya karena seluruh hasil negatif.

Riwayat harus memuat data nyata milik pengguna yang sedang login dan membuka snapshot hasil tersimpan. Sediakan state loading, kosong, gagal, antre, diproses, selesai sebagian, dan selesai sesuai PRD. UI harus tetap berfungsi pada layar kecil serta dapat digunakan dengan keyboard.

Jangan memasukkan nama library, detail database, kredensial, atau log teknis ke alur pengguna jika tidak membantu pengguna memahami hasil. Error teknis lengkap hanya untuk logging server yang aman, sedangkan UI menampilkan pesan yang dapat ditindaklanjuti.

## 9. Perbandingan dan evaluasi penelitian

Sistem Ethical Hacking lama adalah baseline terpisah yang belum terdapat dalam ZIP hasil training ini. Siapkan adapter sesuai PRD dan lingkungan dependency terpisah jika diperlukan. Hasil baseline nyata yang diimpor dapat digunakan jika format, identitas sistem, kontrak, label, dan provenance-nya tervalidasi.

Jangan mengganti baseline tersebut dengan bundle `codebert_xgboost`, `structural_xgboost`, atau model baru yang memakai nama baseline. Jika artefak baseline tidak tersedia, siapkan integrasi dan state antarmuka yang jelas sambil melanjutkan fitur lain.

Perbandingan harus menggunakan kontrak yang sama, pemetaan kategori yang eksplisit, dan status anotasi positif, negatif, atau unknown. Kategori yang tidak diamati tidak boleh dianggap negatif. Audit overlap test terhadap data training dan validation kedua sistem menggunakan bukti dataset yang tersedia. Jangan menyatakan test bersih hanya berdasarkan nama dataset atau manifest milik satu sistem.

Laporkan recall per kategori, kecocokan anotasi, coverage, dan kegagalan pemrosesan sesuai PRD. Kegagalan mendeteksi kontrak positif akibat pemrosesan tetap memengaruhi recall. Accuracy, precision, F1, dan confusion matrix hanya dihitung pada cakupan anotasi yang mendukung perhitungan tersebut, disertai denominator yang jelas.

Jangan menggabungkan hasil test internal notebook dengan hasil common test aplikasi. Simpan versi dataset, pemetaan label, daftar kontrak, identitas model, konfigurasi evaluasi, dan waktu eksekusi. RAG minimal 30 kasus, penilaian aspek 0 sampai 2, target rerata minimal 1,5 per aspek, serta UAT minimal 80 persen mengikuti PRD. Angka tersebut adalah kriteria penerimaan dan tidak boleh ditulis sebagai hasil sebelum pengujian dilakukan.

## 10. Urutan pelaksanaan

1. Inspeksi repository dan artefak, baca PRD, lalu buat catatan singkat mengenai modul yang sudah ada, struktur target, dan pekerjaan yang perlu diselesaikan.
2. Siapkan monorepo, environment contoh, dependency terkunci, PostgreSQL, Chroma persisten, dan migrasi awal.
3. Implementasikan wrapper inferensi terlebih dahulu, lalu buktikan bundle asli dapat dimuat dan menghasilkan delapan keluaran dengan transformasi yang benar.
4. Implementasikan autentikasi, isolasi data pengguna, BFF, penyimpanan analisis, antrean PostgreSQL, dan worker.
5. Selesaikan alur analisis dan riwayat dari frontend sampai database, termasuk refresh halaman dan login ulang.
6. Tambahkan ingestion referensi, retrieval, DeepSeek, penyimpanan penjelasan, dan penanganan kegagalan parsial.
7. Implementasikan adapter baseline serta evaluasi menggunakan data dan hasil nyata yang tersedia.
8. Jalankan pengujian, perbaiki kegagalan, ambil screenshot aplikasi yang benar-benar berjalan, dan rapikan dokumentasi operasional.

Jangan berhenti setelah scaffold atau mockup. Jika ada blocker yang membutuhkan file, kredensial, atau keputusan pengguna, uraikan item yang dibutuhkan secara konkret dan tetap selesaikan pekerjaan independen yang telah diizinkan.

## 11. Verifikasi yang wajib bermakna

Gunakan pytest untuk backend dan pengujian integrasi yang relevan. Gunakan Playwright untuk alur web utama. Detail skenario dan kriteria kelulusan mengikuti PRD.

Minimal verifikasi harus membuktikan pemuatan model nyata, konsistensi transformasi sparse dan keputusan threshold, kepemilikan data, autentikasi, persistensi riwayat, pekerjaan worker, pemulihan lease, retry yang tidak menggandakan hasil, serta pemisahan kegagalan RAG dari keberhasilan deteksi.

Uji endpoint dengan PostgreSQL yang menjalankan migrasi aplikasi. Jalankan paling sedikit satu alur browser dari login, input kontrak, penerimaan pekerjaan, penyelesaian deteksi, sampai pembukaan ulang hasil dari riwayat. Uji hasil RAG nyata jika kredensial tersedia. Mock layanan eksternal boleh dipakai pada pengujian otomatis yang dinyatakan sebagai pengujian, tetapi tidak membuktikan integrasi live.

Jangan menambahkan test yang hanya mengulang implementasi atau memperluas pengujian tanpa risiko konkret. Jangan mengubah test agar mengikuti bug. Bukti screenshot harus berasal dari aplikasi yang benar-benar dijalankan dan tidak dibuat dengan image generation.

## 12. Konfigurasi, deployment, dan serah terima

Sediakan `.env.example` dengan nama variable, nilai nonrahasia yang aman, dan placeholder yang jelas. Konfigurasi mencakup koneksi PostgreSQL, alamat API internal BFF, asal frontend, sesi, root artefak, koneksi Chroma, model embedding, DeepSeek, serta batas worker dan request sesuai PRD. Jangan menaruh API key atau password nyata dalam repository.

Frontend ditargetkan ke Netlify. FastAPI dan worker berjalan pada hosting Python terpisah. PostgreSQL serta Chroma membutuhkan penyimpanan persisten yang tidak bergantung pada filesystem sementara fungsi serverless. Dokumentasikan proses backup dan pemulihan data yang relevan dengan deployment.

Siapkan konfigurasi build dan instruksi deployment yang dapat ditinjau. Jangan memublikasikan layanan, membeli resource, mengubah domain, atau mengunggah kode kontrak pengguna ke layanan lain di luar alur yang telah disepakati tanpa instruksi yang mengizinkannya.

Serahkan implementasi, migrasi, lockfile, environment contoh, instruksi setup dan menjalankan API serta worker, hasil pengujian aktual, serta screenshot alur utama. Ringkasan akhir harus menyebutkan apa yang berfungsi, pengujian yang benar-benar dijalankan, dan kebutuhan konkret yang masih menghalangi integrasi tertentu. Jangan menyatakan seluruh sistem selesai jika baseline, data evaluasi, atau integrasi live yang diwajibkan belum dapat dijalankan.

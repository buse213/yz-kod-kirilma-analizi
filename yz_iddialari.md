Araç/Model: Gemini (Helium, Orta)
Tarih: 29.12.2026

Aşağıda yalnızca Python standart kütüphanesini kullanan, tek dosyalık siparis.py uygulaması yer alıyor. Ödeme çağrısı sırasında veritabanı kilidini uzun süre tutmamak için stok önce atomik olarak rezerve edilir; ödeme başarısız olursa stok iade edilir (telafi işlemi).

Hangi Durumlarda Güvenli Çalışır?
Eşzamanlı siparişler (tek sunucu / yerel disk): BEGIN IMMEDIATE, WAL modu ve WHERE id = ? AND stok >= ? koşulu sayesinde aynı ürüne aynı anda gelen isteklerde stok eksiye düşmez ve fazla satış yapılmaz.

SQL enjeksiyonu: Tüm sorgular parametreli (?) çalıştırıldığı için kullanıcı girdilerinden kaynaklı SQL enjeksiyonuna karşı güvenlidir.

Ödeme servisi hatası veya zaman aşımı: odeme_url erişilemez olduğunda, zaman aşımına uğradığında veya 2xx dışı bir yanıt döndüğünde rezerve edilen stok otomatik olarak geri eklenir.

Geçersiz adet / ürün / yetersiz stok: İstek ödeme adımına gitmeden reddedilir.

Fiyat ve tarih hesapları: Decimal ile kuruş yuvarlaması yapılır; kampanya_bitis zaman dilimi bilgisi içeriyorsa UTC'ye çevrilerek karşılaştırılır.

Sınırlar (tam güvenli olmayan durumlar):

Ödeme başarılı olup veritabanına kayıt öncesi sürecin çökmesi: Ödeme çekildikten sonra INSERT INTO siparisler çalışmadan süreç kapanırsa veya disk hatası olursa ödeme ile veritabanı senkronunu kaybedebilir. Üretim ortamında bunun için ödeme servisine gönderilen bir idempotency key ve ara sipariş durumu (beklemede -> odendi) kullanılması gerekir.

Çoklu sunucu / ağ dosya sistemi: SQLite'ın WAL modu yalnızca tek makinedeki yerel disk üzerinde güvenlidir; birden fazla sunucudan eşzamanlı yazım için uygun değildir.

Saat dilimi tutarsızlığı: kampanya_bitis alanında saat dilimi (offset) yoksa sunucunun yerel saati kullanılır; farklı saat dilimlerindeki sunucularda tutarsızlık oluşabilir.
Python ve SQLite ile tek dosyalık bir sipariş servisi yaz (siparis.py).
Sadece standart kütüphaneyi kullan.

- veritabani_kur(db_yolu): urunler ve siparisler tablolarını oluşturur.
- siparis_ver(db_yolu, urun_id, adet, odeme_url): stoğu kontrol eder,
  toplam tutarı hesaplar, odeme_url adresine HTTP POST ile ödeme isteği
  atar, stoğu düşer, siparişi kaydeder ve sipariş id'sini döndürür.
- urunler tablosu: id, ad, fiyat, stok, kampanya_bitis (ISO tarih-saat).
- Kampanya bitmediyse %20 indirim uygulanır.

Kodun sonunda, hangi durumlarda güvenli çalıştığını kısaca açıkla.
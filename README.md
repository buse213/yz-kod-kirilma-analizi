# YZ Üretimi Kodun Kırılma Noktası Analizi

Bilimsel Araştırma Yöntemleri dersi, YZ Destekli Teknik Rapor ödevi (Konu 1: Adversarial QA).

Gemini'ye tek istemle yazdırılan bir sipariş servisi; eşzamanlılık, ağ kopması,
saat dilimi ve sınır değer senaryolarıyla test edildi, bulunan hatalar düzeltildi.

## Bulgular

| No | Senaryo | Ham YZ kodu | Düzeltme sonrası |
|----|---------|-------------|------------------|
| S1 | Stok 10, aynı anda 50 istek | Geçti: 10 sipariş | Geçti |
| S2 | Ödeme alındı, bağlantı koptu | **Kırıldı:** 2 ödeme, 0 sipariş | 2 ödeme, 2 sipariş kaydı |
| S3 | Ödeme servisi JSON dönmedi | **Kırıldı:** 1 ödeme, 0 sipariş | 1 ödeme, 1 sipariş |
| S4 | Kampanya tarihinde saat dilimi yok | **Kırıldı:** sunucular farklı cevap verdi | Aynı cevap |
| S5 | Yuvarlama (0,02 TL x 1000, %20 indirim) | **Kırıldı:** 16 yerine 20 TL | 16 TL |
| S6 | Aynı anahtarla tekrar deneme | Desteklenmiyor | 1 ödeme, 1 sipariş |
| S7 | Kart reddi (HTTP 402) | Ayrıca test edilmedi | Stok iade edildi |

## Dosyalar

- `prompt.md`: Gemini'ye verilen istem
- `yz_iddialari.md`: Gemini'nin güvenlik iddiaları
- `siparis.py`: Servisin düzeltilmiş hali (ham hali `9c2bbb9` commit'inde)
- `kirilma_testi.py`: S1-S5 testleri
- `tekrar_testi.py`: S6-S7 testleri

## Çalıştırma

Python 3.10 veya üstü yeterli, ek paket gerekmez.

```bash
python kirilma_testi.py
python tekrar_testi.py
```

Ham YZ kodundaki hataları görmek için:

```bash
git checkout 9c2bbb9 -- siparis.py
python kirilma_testi.py
git checkout main -- siparis.py
```

## Kullanılan YZ araçları

- **Gemini:** Ham servisi ve güvenlik iddialarını üretti.
- **Claude:** Kod incelemesi, testler, düzeltme ve rapor taslağında kullanıldı.
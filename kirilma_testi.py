"""siparis.py icin kirilma testleri. Calistir: python kirilma_testi.py"""
import os
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import siparis

os.environ["no_proxy"] = "127.0.0.1"


# --- Sahte odeme servisi: cekilen her tutari "cekilen" listesine yazar ---
class SahteOdeme(BaseHTTPRequestHandler):
    mod = "normal"
    cekilen = []

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        SahteOdeme.cekilen.append(1)  # para cekildi
        if SahteOdeme.mod == "kopma":
            self.close_connection = True  # cevap gondermeden baglantiyi kapat
            return
        govde = b"OK" if SahteOdeme.mod == "duz_metin" else b'{"durum": "tamam"}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(govde)))
        self.end_headers()
        self.wfile.write(govde)

    def log_message(self, *args):
        pass


class Sunucu(ThreadingHTTPServer):
    request_queue_size = 128


# --- Yardimcilar ---
def hazirla(klasor, ad, fiyat=100.0, stok=10, kampanya=None):
    db = os.path.join(klasor, ad + ".db")
    siparis.veritabani_kur(db)
    with closing(siparis._baglan(db)) as conn:
        conn.execute(
            "INSERT INTO urunler (ad, fiyat, stok, kampanya_bitis) VALUES (?, ?, ?, ?)",
            ("Urun", fiyat, stok, kampanya),
        )
    SahteOdeme.cekilen.clear()
    return db


def durum(db):
    with closing(siparis._baglan(db)) as conn:
        stok = conn.execute("SELECT stok FROM urunler").fetchone()[0]
        adet = conn.execute("SELECT COUNT(*) FROM siparisler").fetchone()[0]
    return f"stok={stok}, siparis={adet}, cekilen odeme={len(SahteOdeme.cekilen)}"


def dene(db, adet, url):
    try:
        return f"siparis id={siparis.siparis_ver(db, 1, adet, url)}"
    except Exception as hata:
        return f"HATA {type(hata).__name__}: {hata}"


# --- Senaryolar ---
def s1_eszamanlilik(klasor, url):
    print("\n[S1] Eszamanlilik: stok 10, ayni anda 50 istek")
    SahteOdeme.mod = "normal"
    db = hazirla(klasor, "s1")
    with ThreadPoolExecutor(50) as havuz:
        sonuc = list(havuz.map(lambda _: dene(db, 1, url), range(50)))
    print("  basarili:", sum(s.startswith("siparis") for s in sonuc))
    print("  beklenen: stok=0, siparis=10, cekilen odeme=10")
    print("  gercek  :", durum(db))


def s2_ag_kopmasi(klasor, url):
    print("\n[S2] Ag kopmasi: odeme alindi, cevap gelmeden baglanti koptu")
    SahteOdeme.mod = "kopma"
    db = hazirla(klasor, "s2")
    print("  1. deneme:", dene(db, 1, url))
    print("  2. deneme:", dene(db, 1, url))
    print("  beklenen: cekilen odeme sayisi = siparis sayisi")
    print("  gercek  :", durum(db))


def s3_duz_metin(klasor, url):
    print("\n[S3] Odeme servisi 200 dondu ama govde JSON degil ('OK')")
    SahteOdeme.mod = "duz_metin"
    db = hazirla(klasor, "s3")
    print("  sonuc   :", dene(db, 1, url))
    print("  beklenen: cekilen odeme sayisi = siparis sayisi")
    print("  gercek  :", durum(db))


def s4_saat_dilimi():
    print("\n[S4] Saat dilimi: kampanya bitisi '2026-12-31T23:59:00' (offset yok)")
    an = datetime(2026, 12, 31, 22, 0, tzinfo=timezone.utc)  # Turkiye'de 01:00

    for ad, fark in (("Istanbul sunucusu", 3), ("UTC sunucusu", 0)):
        class SahteSaat(datetime):
            @classmethod
            def now(cls, tz=None):
                if tz:
                    return an.astimezone(tz)
                return (an + timedelta(hours=fark)).replace(tzinfo=None)

        with patch.object(siparis, "datetime", SahteSaat):
            aktif = siparis._kampanya_aktif_mi("2026-12-31T23:59:00")
        print(f"  {ad}: kampanya aktif mi? {aktif}")
    print("  beklenen: ayni anda iki sunucu da ayni cevabi vermeli")


def s5_sinir_deger(klasor, url):
    print("\n[S5] Sinir degerler")
    SahteOdeme.mod = "normal"
    db = hazirla(klasor, "s5a")
    for adet in (0, -1, 11, 10):
        print(f"  stok 10, adet={adet}:", dene(db, adet, url))

    gelecek = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    db = hazirla(klasor, "s5b", fiyat=0.02, stok=1000, kampanya=gelecek)
    dene(db, 1000, url)
    with closing(siparis._baglan(db)) as conn:
        tutar = conn.execute("SELECT toplam_tutar FROM siparisler").fetchone()[0]
    print(f"  fiyat 0.02 x 1000, %20 indirim: beklenen 16.0, gercek {tutar}")


if __name__ == "__main__":
    sunucu = Sunucu(("127.0.0.1", 0), SahteOdeme)
    threading.Thread(target=sunucu.serve_forever, daemon=True).start()
    adres = f"http://127.0.0.1:{sunucu.server_port}/odeme"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as gecici:
        s1_eszamanlilik(gecici, adres)
        s2_ag_kopmasi(gecici, adres)
        s3_duz_metin(gecici, adres)
        s4_saat_dilimi()
        s5_sinir_deger(gecici, adres)
    sunucu.shutdown()
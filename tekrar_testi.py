"""Duzeltme sonrasi ek testler. Calistir: python tekrar_testi.py"""
import tempfile
import threading
from contextlib import closing

import siparis
from kirilma_testi import SahteOdeme, Sunucu, dene, durum, hazirla


class AnahtarliOdeme(SahteOdeme):
    """Ayni Idempotency-Key ikinci kez gelirse parayi tekrar cekmez."""
    gorulen = set()

    def do_POST(self):
        if SahteOdeme.mod == "red":
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(402)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        anahtar = self.headers["Idempotency-Key"]
        tekrar = anahtar in self.gorulen
        self.gorulen.add(anahtar)
        super().do_POST()
        if tekrar:
            SahteOdeme.cekilen.pop()


def odeme_durumlari(db):
    with closing(siparis._baglan(db)) as conn:
        return [s[0] for s in conn.execute("SELECT odeme_durumu FROM siparisler")]


def s6_ayni_anahtar(klasor, url):
    print("\n[S6] Baglanti koptu, musteri ayni anahtarla tekrar denedi")
    db = hazirla(klasor, "s6")
    for mod in ("kopma", "normal"):
        SahteOdeme.mod = mod
        try:
            sonuc = f"siparis id={siparis.siparis_ver(db, 1, 1, url, 'sepet-42')}"
        except Exception as hata:
            sonuc = f"HATA {type(hata).__name__}"
        print(f"  {mod}: {sonuc}, durum={odeme_durumlari(db)}")
    print("  beklenen: stok=9, siparis=1, cekilen odeme=1")
    print("  gercek  :", durum(db))


def s7_kart_reddi(klasor, url):
    print("\n[S7] Kart reddedildi (HTTP 402)")
    SahteOdeme.mod = "red"
    db = hazirla(klasor, "s7")
    print("  sonuc   :", dene(db, 1, url), odeme_durumlari(db))
    print("  beklenen: stok=10 (iade), cekilen odeme=0")
    print("  gercek  :", durum(db))


if __name__ == "__main__":
    sunucu = Sunucu(("127.0.0.1", 0), AnahtarliOdeme)
    threading.Thread(target=sunucu.serve_forever, daemon=True).start()
    adres = f"http://127.0.0.1:{sunucu.server_port}/odeme"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as gecici:
        s6_ayni_anahtar(gecici, adres)
        s7_kart_reddi(gecici, adres)
    sunucu.shutdown()
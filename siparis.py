import json
import sqlite3
import urllib.error
import urllib.request
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP


def _baglan(db_yolu: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_yolu, timeout=10.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


def veritabani_kur(db_yolu: str) -> None:
    """urunler ve siparisler tablolarını oluşturur."""
    with closing(_baglan(db_yolu)) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS urunler (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ad TEXT NOT NULL,
                fiyat REAL NOT NULL CHECK (fiyat >= 0),
                stok INTEGER NOT NULL CHECK (stok >= 0),
                kampanya_bitis TEXT
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS siparisler (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                urun_id INTEGER NOT NULL,
                adet INTEGER NOT NULL CHECK (adet > 0),
                birim_fiyat REAL NOT NULL CHECK (birim_fiyat >= 0),
                indirim_uygulandi INTEGER NOT NULL CHECK (indirim_uygulandi IN (0, 1)),
                toplam_tutar REAL NOT NULL CHECK (toplam_tutar >= 0),
                odeme_durumu TEXT NOT NULL,
                olusturma_zamani TEXT NOT NULL,
                FOREIGN KEY (urun_id) REFERENCES urunler (id)
            );
            """
        )


def _kampanya_aktif_mi(kampanya_bitis: str | None) -> bool:
    """ISO 8601 tarih-saat string'ine göre kampanyanın sürüp sürmediğini döner."""
    if not kampanya_bitis:
        return False

    bitis = datetime.fromisoformat(kampanya_bitis)
    if bitis.tzinfo is None:
        return datetime.now() < bitis
    return datetime.now(timezone.utc) < bitis.astimezone(timezone.utc)


def _odeme_istegi_gonder(odeme_url: str, payload: dict) -> dict:
    """odeme_url adresine JSON gövdeli HTTP POST isteği atar."""
    veri = json.dumps(payload).encode("utf-8")
    istek = urllib.request.Request(
        odeme_url,
        data=veri,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(istek, timeout=10) as yanit:
            if not (200 <= yanit.status < 300):
                raise RuntimeError(f"Ödeme servisi başarısız HTTP kodu döndü: {yanit.status}")
            govde = yanit.read().decode("utf-8")
            return json.loads(govde) if govde else {}
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Ödeme HTTP hatası: {exc.code} {exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Ödeme servisine ulaşılamadı: {exc.reason}") from exc


def siparis_ver(db_yolu: str, urun_id: int, adet: int, odeme_url: str) -> int:
    """
    Stoğu kontrol eder ve rezerve eder, tutarı hesaplar (aktif kampanyada %20 indirim),
    odeme_url adresine HTTP POST atar, siparişi kaydeder ve sipariş id'sini döndürür.
    """
    if not isinstance(adet, int) or isinstance(adet, bool) or adet <= 0:
        raise ValueError("adet pozitif bir tam sayı olmalıdır.")

    # 1. Ürünü oku, tutarı hesapla ve stoğu atomik olarak düş (rezerve et).
    with closing(_baglan(db_yolu)) as conn:
        conn.execute("BEGIN IMMEDIATE;")
        try:
            urun = conn.execute(
                "SELECT id, ad, fiyat, stok, kampanya_bitis FROM urunler WHERE id = ?;",
                (urun_id,),
            ).fetchone()

            if urun is None:
                raise LookupError(f"Ürün bulunamadı: id={urun_id}")

            if urun["stok"] < adet:
                raise ValueError(f"Yetersiz stok. Mevcut: {urun['stok']}, istenen: {adet}")

            indirim_aktif = _kampanya_aktif_mi(urun["kampanya_bitis"])
            birim_fiyat = Decimal(str(urun["fiyat"]))
            if indirim_aktif:
                birim_fiyat *= Decimal("0.80")
            birim_fiyat = birim_fiyat.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            toplam_tutar = (birim_fiyat * adet).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

            guncelleme = conn.execute(
                "UPDATE urunler SET stok = stok - ? WHERE id = ? AND stok >= ?;",
                (adet, urun_id, adet),
            )
            if guncelleme.rowcount != 1:
                raise ValueError("Stok rezervasyonu başarısız oldu.")

            conn.execute("COMMIT;")
        except Exception:
            conn.execute("ROLLBACK;")
            raise

    # 2. HTTP kilidi dışındayken ödeme isteğini gönder.
    payload = {
        "urun_id": urun_id,
        "adet": adet,
        "birim_fiyat": float(birim_fiyat),
        "indirim_uygulandi": indirim_aktif,
        "toplam_tutar": float(toplam_tutar),
    }

    try:
        _odeme_istegi_gonder(odeme_url, payload)
    except Exception:
        # Ödeme başarısız olursa rezerve edilen stoğu geri ver.
        with closing(_baglan(db_yolu)) as conn:
            conn.execute("BEGIN IMMEDIATE;")
            try:
                conn.execute(
                    "UPDATE urunler SET stok = stok + ? WHERE id = ?;",
                    (adet, urun_id),
                )
                conn.execute("COMMIT;")
            except Exception:
                conn.execute("ROLLBACK;")
                raise
        raise

    # 3. Ödeme başarılıysa siparişi kaydet ve id'yi döndür.
    simdi = datetime.now(timezone.utc).isoformat()
    with closing(_baglan(db_yolu)) as conn:
        conn.execute("BEGIN IMMEDIATE;")
        try:
            imlec = conn.execute(
                """
                INSERT INTO siparisler (
                    urun_id, adet, birim_fiyat, indirim_uygulandi,
                    toplam_tutar, odeme_durumu, olusturma_zamani
                )
                VALUES (?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    urun_id,
                    adet,
                    float(birim_fiyat),
                    int(indirim_aktif),
                    float(toplam_tutar),
                    "odendi",
                    simdi,
                ),
            )
            siparis_id = int(imlec.lastrowid)
            conn.execute("COMMIT;")
            return siparis_id
        except Exception:
            conn.execute("ROLLBACK;")
            raise
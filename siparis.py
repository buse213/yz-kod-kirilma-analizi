import json
import socket
import sqlite3
import urllib.error
import urllib.request
import uuid
from contextlib import closing
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

# Saat dilimi yazilmamis kampanya tarihleri Turkiye saati sayilir (sabit UTC+3).
TURKIYE = timezone(timedelta(hours=3))


class OdemeReddedildi(RuntimeError):
    """Para kesin olarak cekilmedi; stok iade edilebilir."""


class OdemeBelirsiz(RuntimeError):
    """Para cekilmis olabilir; stok iade edilmez, ayni anahtarla tekrar denenir."""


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
                istek_anahtari TEXT NOT NULL UNIQUE,
                urun_id INTEGER NOT NULL,
                adet INTEGER NOT NULL CHECK (adet > 0),
                birim_fiyat REAL NOT NULL CHECK (birim_fiyat >= 0),
                indirim_uygulandi INTEGER NOT NULL CHECK (indirim_uygulandi IN (0, 1)),
                toplam_tutar REAL NOT NULL CHECK (toplam_tutar >= 0),
                odeme_durumu TEXT NOT NULL
                    CHECK (odeme_durumu IN ('beklemede', 'belirsiz', 'odendi', 'iptal')),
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
        bitis = bitis.replace(tzinfo=TURKIYE)
    return datetime.now(timezone.utc) < bitis


def _odeme_istegi_gonder(odeme_url: str, payload: dict, anahtar: str) -> None:
    """Ödeme isteği atar. 2xx dönerse ödeme alınmış sayılır."""
    istek = urllib.request.Request(
        odeme_url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Idempotency-Key": anahtar},
        method="POST",
    )
    try:
        with urllib.request.urlopen(istek, timeout=10):
            return
    except urllib.error.HTTPError as exc:
        if 400 <= exc.code < 500 and exc.code not in (408, 409, 425, 429):
            raise OdemeReddedildi(f"Ödeme reddedildi: HTTP {exc.code}") from exc
        raise OdemeBelirsiz(f"Ödeme sonucu belirsiz: HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        # Baglanti hic kurulamadiysa para cekilmis olamaz.
        if isinstance(exc.reason, (ConnectionRefusedError, socket.gaierror)):
            raise OdemeReddedildi(f"Ödeme servisine ulaşılamadı: {exc.reason}") from exc
        raise OdemeBelirsiz(f"Ödeme sonucu belirsiz: {exc.reason}") from exc
    except Exception as exc:
        raise OdemeBelirsiz(f"Ödeme sonucu belirsiz: {exc}") from exc


def _siparis_ac(db_yolu: str, urun_id: int, adet: int, anahtar: str) -> dict:
    """Stoğu düşer ve siparişi 'beklemede' olarak TEK işlemde kaydeder."""
    with closing(_baglan(db_yolu)) as conn:
        conn.execute("BEGIN IMMEDIATE;")
        try:
            siparis = conn.execute(
                "SELECT * FROM siparisler WHERE istek_anahtari = ?;", (anahtar,)
            ).fetchone()

            if siparis is None:
                urun = conn.execute(
                    "SELECT * FROM urunler WHERE id = ?;", (urun_id,)
                ).fetchone()
                if urun is None:
                    raise LookupError(f"Ürün bulunamadı: id={urun_id}")
                if urun["stok"] < adet:
                    raise ValueError(
                        f"Yetersiz stok. Mevcut: {urun['stok']}, istenen: {adet}"
                    )

                indirim_aktif = _kampanya_aktif_mi(urun["kampanya_bitis"])
                birim_fiyat = Decimal(str(urun["fiyat"]))
                if indirim_aktif:
                    birim_fiyat *= Decimal("0.80")
                # Yuvarlama sadece toplamda ve bir kez yapilir.
                toplam_tutar = (birim_fiyat * adet).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )

                conn.execute(
                    "UPDATE urunler SET stok = stok - ? WHERE id = ?;", (adet, urun_id)
                )
                imlec = conn.execute(
                    """
                    INSERT INTO siparisler (
                        istek_anahtari, urun_id, adet, birim_fiyat, indirim_uygulandi,
                        toplam_tutar, odeme_durumu, olusturma_zamani
                    )
                    VALUES (?, ?, ?, ?, ?, ?, 'beklemede', ?);
                    """,
                    (
                        anahtar,
                        urun_id,
                        adet,
                        float(birim_fiyat),
                        int(indirim_aktif),
                        float(toplam_tutar),
                        datetime.now(timezone.utc).isoformat(),
                    ),
                )
                siparis = conn.execute(
                    "SELECT * FROM siparisler WHERE id = ?;", (imlec.lastrowid,)
                ).fetchone()
            elif (siparis["urun_id"], siparis["adet"]) != (urun_id, adet):
                raise ValueError("Bu istek anahtarı başka bir sipariş için kullanılmış.")

            conn.execute("COMMIT;")
            return dict(siparis)
        except Exception:
            conn.execute("ROLLBACK;")
            raise


def _durum_yaz(db_yolu: str, siparis: dict, yeni_durum: str) -> None:
    """Açık siparişin durumunu günceller; 'iptal' olursa stoğu iade eder."""
    with closing(_baglan(db_yolu)) as conn:
        conn.execute("BEGIN IMMEDIATE;")
        try:
            degisen = conn.execute(
                """
                UPDATE siparisler SET odeme_durumu = ?
                WHERE id = ? AND odeme_durumu IN ('beklemede', 'belirsiz');
                """,
                (yeni_durum, siparis["id"]),
            ).rowcount
            if degisen == 1 and yeni_durum == "iptal":
                conn.execute(
                    "UPDATE urunler SET stok = stok + ? WHERE id = ?;",
                    (siparis["adet"], siparis["urun_id"]),
                )
            conn.execute("COMMIT;")
        except Exception:
            conn.execute("ROLLBACK;")
            raise


def siparis_ver(
    db_yolu: str,
    urun_id: int,
    adet: int,
    odeme_url: str,
    istek_anahtari: str | None = None,
) -> int:
    """
    Siparişi açar, ödemeyi ister ve sipariş id'sini döndürür.
    Tekrar denemede aynı istek_anahtari verilirse ikinci sipariş açılmaz.
    """
    if not isinstance(adet, int) or isinstance(adet, bool) or adet <= 0:
        raise ValueError("adet pozitif bir tam sayı olmalıdır.")

    siparis = _siparis_ac(db_yolu, urun_id, adet, istek_anahtari or str(uuid.uuid4()))
    if siparis["odeme_durumu"] == "odendi":
        return siparis["id"]
    if siparis["odeme_durumu"] == "iptal":
        raise OdemeReddedildi("Bu sipariş iptal edildi; yeni bir anahtarla deneyin.")

    payload = {
        "urun_id": urun_id,
        "adet": adet,
        "birim_fiyat": siparis["birim_fiyat"],
        "indirim_uygulandi": bool(siparis["indirim_uygulandi"]),
        "toplam_tutar": siparis["toplam_tutar"],
    }
    try:
        _odeme_istegi_gonder(odeme_url, payload, siparis["istek_anahtari"])
    except OdemeReddedildi:
        # Onceki deneme belirsizse para cekilmis olabilir; stok iade edilmez.
        if siparis["odeme_durumu"] == "beklemede":
            _durum_yaz(db_yolu, siparis, "iptal")
        raise
    except OdemeBelirsiz:
        _durum_yaz(db_yolu, siparis, "belirsiz")
        raise

    _durum_yaz(db_yolu, siparis, "odendi")
    return siparis["id"]
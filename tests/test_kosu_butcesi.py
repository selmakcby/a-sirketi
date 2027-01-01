"""Gerçek sürücü ve günlük kayıtlar, sahte alt süreç; ücretli çağrı yok."""
import io
import tempfile
import unittest
from contextlib import ExitStack, redirect_stdout
from unittest.mock import patch

from test_kos_saglayici import kos, sahte_kok


class KosuButcesiTesti(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.kok = sahte_kok(tmp.name)
        self.takim = self.kok / "takimlar" / "deneme"
        self.kayit = self.takim / "kosu" / "2026-09-11-1230.md"
        stack.enter_context(patch.object(kos, "KOK", self.kok))
        stack.enter_context(patch.object(kos.ayar, "KOK", self.kok))
        stack.enter_context(patch.object(kos.ayar, "simdi_iso", return_value="2026-09-11T12:30:00+03:00"))
        stack.enter_context(patch.object(kos.ayar, "ortam_yukle"))
        stack.enter_context(patch.object(kos.agents_uret, "uret"))
        self.cagir = stack.enter_context(patch.object(kos.subprocess, "run"))
        self.cagir.return_value = kos.subprocess.CompletedProcess([], 0, stdout='{"is_error":true}')
        self.cikti = stack.enter_context(redirect_stdout(io.StringIO()))

    def butce_yaz(self, deger):
        yol = self.takim / "takim.md"
        yol.write_text(yol.read_text().replace("butce_usd: 2", f"butce_usd: {deger}"))

    def komutu_dogrula(self, tutar):
        self.cagir.assert_called_once()
        komut = self.cagir.call_args.args[0]
        self.assertEqual(komut[komut.index("--max-budget-usd") + 1], tutar)
        self.assertIn(f"Bütçe {tutar} USD", komut[komut.index("-p") + 1])
        self.assertIn(f"bütçe: {tutar} USD", self.kayit.read_text())

    def test_takim_genel_tavani_asamaz_kuru_ve_gercek_ayni(self):
        self.butce_yaz("3")
        kos.main(["deneme", "--kuru"])
        self.assertIn("bütçe: 2 USD", self.cikti.getvalue())
        self.assertFalse(self.kayit.exists())
        self.cagir.assert_not_called()
        kos.main(["deneme", "--zorla"])
        self.komutu_dogrula("2")

    def test_daha_dusuk_takim_butcesi_korunur(self):
        self.butce_yaz("0.75")
        kos.main(["deneme", "--zorla"])
        self.komutu_dogrula("0.75")

    def test_diger_takimin_harcamasi_sonraki_kosuyu_sinirlar(self):
        diger = self.kok / "takimlar" / "diger" / "kosu"
        diger.mkdir(parents=True)
        (diger / "2026-09-11-0915.md").write_text("- maliyet: 9.875 USD")
        (diger / "2026-09-10-1430.md").write_text("- maliyet: 10 USD")
        kos.main(["deneme", "--zorla"])
        self.komutu_dogrula("0.125")

    def test_kilit_beklerken_harcanan_tutar_dusulur(self):
        onceki = self.kayit.parent / "2026-09-11-1130.md"
        onceki.write_text("- maliyet: 8.80 USD")
        kos.main(["deneme", "--kuru"])
        self.assertIn("bütçe: 1.2 USD", self.cikti.getvalue())
        # Dağıtım kararından sonra, sürücü kilidi almadan önce kayıt eklenebilir.
        (self.kayit.parent / "2026-09-11-1215.md").write_text("- maliyet: 1.19 USD")
        with patch.object(kos.ayar, "mesaide_mi", return_value=True):
            kos.main(["deneme"])
        self.komutu_dogrula("0.01")

    def test_zorla_sirket_tavanini_gecmez(self):
        (self.kayit.parent / "2026-09-11-0900.md").write_text("- maliyet: 10.00 USD")
        kos.main(["deneme", "--zorla"])
        self.cagir.assert_not_called()
        self.assertIn("günlük bütçe", self.cikti.getvalue())
        self.assertEqual(kos.ayar.durum_oku("deneme")["son_sonuc"], "atlandi")

    def test_zorla_takimin_besinci_kosusunu_baslatmaz(self):
        for dakika in range(4):
            (self.kayit.parent / f"2026-09-11-090{dakika}.md").write_text("- maliyet: 0.01 USD")
        kos.main(["deneme", "--zorla"])
        self.cagir.assert_not_called()
        self.assertIn("günlük koşu", self.cikti.getvalue())

    def test_ayni_dakikada_ilk_kayit_korunur(self):
        self.kayit.write_text("- maliyet: 1.00 USD")
        kos.main(["deneme", "--zorla"])
        self.cagir.assert_not_called()
        self.assertEqual(self.kayit.read_text(), "- maliyet: 1.00 USD")

    def test_gecersiz_tavan_alt_surece_gitmez(self):
        for deger in ("NaN", "0", "-1", "Infinity", "bozuk"):
            with self.subTest(deger=deger):
                with patch.object(kos.ayar, "takim_bilgisi", return_value={"butce_usd": deger}):
                    kos.main(["deneme", "--zorla"])
                self.cagir.assert_not_called()
                self.assertIn("butce_usd", self.cikti.getvalue())

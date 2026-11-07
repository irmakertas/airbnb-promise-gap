# Airbnb Promise Gap

LLM tabanlı bu çalışma, Airbnb ilan açıklamalarındaki açık vaatleri misafir yorumlarında bildirilen deneyimlerle karşılaştırır ve vaat paylarının platform puanlarıyla ilişkisini inceler.

## Pipeline
- Inside Airbnb ilan/yorum verisi hazırlama (`prepare_data.py`).
- Deterministik örneklem ve en fazla beş yorum/ilan retrieval (`compare_pilot.py`).
- LM Studio üzerinde Qwen 3.5 4B ile en fazla dört vaat çıkarımı (`run_continuation_batches.ps1`).
- Strict JSON Schema, alıntı ve review ID doğrulama.
- İnsan denetimi: 100/100 ilan tamamlandı.
- İlan düzeyi istatistiksel analiz ve HC3-robust çok değişkenli regresyon (`run_extended_analysis.py`).
- Etkileşimli BI dashboard: `airbnb_dashboard/airbnb_dashboard.html`.

## Kurulum
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```
LM Studio'da `qwen3.5-4b` modelini yükleyip yerel API'yi başlatın.

## Dokümantasyon (`docs/`)
| Belge | İçerik |
|---|---|
| `01_akademik_rapor.pdf` | Analiz / akademik araştırma raporu |
| `02_musteri_gereksinim_raporu.pdf` | Paydaşlar, müşteri gereksinimleri (MR), kısıtlar, başarı ölçütleri, izlenebilirlik |
| `05_use_case_ve_surec_diyagramlari.pdf` | UML use case diyagramı, UC-01…UC-09 tanımları, süreç akışı, ER diyagramı |
| `06_gereksinimler_kabul_test.pdf` | Fonksiyonel / fonksiyonel olmayan gereksinimler, kabul kriterleri, test senaryoları ve sonuçları |
| `10_human_audit_raporu.pdf` | İnsan denetimi raporu |
| `11_literatur_taramasi_ve_kaynakca.pdf` | Literatür taraması ve APA kaynakça |

02, 05 ve 06 belgelerinin HTML kaynakları `docs/kaynak/` altındadır.

## Testler
Kabul testleri `tests/test_acceptance.py` dosyasındadır (TC-01…TC-28). LM Studio veya ham veri gerektirmez:
```powershell
pip install pytest
python -m pytest tests -v
```

## Veri kaynağı ve literatür
- Inside Airbnb İstanbul ilan ve yorum verileri ekip tarafından 29 Ekim 2026 tarihinde indirilmiştir. Resmî indirme sayfasında İstanbul için listelenen veri sürümü 25 Eylül 2026'dır; indirme tarihi ve snapshot/sürüm tarihi ayrı tutulmuştur.
- Hedefli literatür taraması ve APA biçimli kaynakça: `docs/11_literatur_taramasi_ve_kaynakca.pdf`.
- Veri kaynağı, indirme URL'leri ve SHA-256 değerleri: `DATA_SNAPSHOT_MANIFEST.md`.

## Güncel bulgular
2.000 benzersiz ilan seçilmiş; 72 placeholder çıkarıldıktan sonra 7.907 vaat ve 1.981 tamamlanmış ilan analiz edilmiştir. İnsan denetiminde 100 ilanın %32'sinde vaat kapsamı tam, %68'inde kısmi bulunmuştur. Model negatif vaat payı ile rating arasında negatif ilişki görülmüş; kontrol değişkenli HC3-robust OLS sonuçları da aynı yönde kalmıştır. Bulgular gözlemseldir, nedensellik değildir.

## Sonuç klasörleri hakkında not
Analiz iki ana örneklemi kullanır: `results/batches/qwen35_4b_1000` (ilk 1.000 ilan) ve `results/batches/qwen35_4b_next` (ilk set dışlanarak seçilen sonraki 1.000 ilan). `results/batches/qwen35_4b_1000_sample_02` ek bir korunmuş örneklemdir; ana analizde kullanılmaz ve `qwen35_4b_next` ile 103 ilan ortaktır.

## Veri uyarısı
Ham `data/raw/` dosyaları depoda yoktur; indirme URL'leri ve SHA-256 değerleri `DATA_SNAPSHOT_MANIFEST.md` dosyasındadır. İlan düzeyi toplulaştırma, `analysis_summary.csv`, 08 detaylı analiz raporu ve dashboard'u üreten betikler henüz depoya eklenmemiştir.

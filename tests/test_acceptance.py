"""Otomatik kabul testleri (TC-01 ... TC-28).

Her test fonksiyonunun adı, 06_gereksinimler_kabul_test belgesindeki test ID'sini taşır.
Testler iki türdür:
  * Birim testleri: compare_pilot.py / prepare_data.py / run_extended_analysis.py
    fonksiyonlarını sentetik veriyle çalıştırır (LM Studio veya ham veri gerekmez).
  * Artefakt testleri: depoda saklanan gerçek çıktı dosyalarını (CSV/JSON) denetler.

Çalıştırma:  python -m pytest tests -v
"""
from __future__ import annotations

import gzip
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import compare_pilot as cp
import run_extended_analysis as rea

ROOT = Path(__file__).resolve().parents[1]
BATCHES = ROOT / "results" / "batches"
FIRST = BATCHES / "qwen35_4b_1000"
NEXT = BATCHES / "qwen35_4b_next"
ANALYSIS = ROOT / "analysis_outputs"
ALLOWED_LABELS = {"positive", "negative", "mixed", "insufficient_evidence"}
PLACEHOLDERS = {"short claim", "..."}
RATING_KEYS = {
    "review_scores_rating", "review_scores_accuracy", "review_scores_cleanliness",
    "review_scores_checkin", "review_scores_communication", "review_scores_location",
    "review_scores_value", "rating",
}


# --------------------------------------------------------------------------- helpers
def write_gz_csv(path: Path, frame: pd.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8", newline="") as handle:
        frame.to_csv(handle, index=False)


def run_prepare_data(tmp_path: Path, listings: pd.DataFrame, reviews: pd.DataFrame) -> Path:
    write_gz_csv(tmp_path / "data" / "raw" / "listings.csv.gz", listings)
    write_gz_csv(tmp_path / "data" / "raw" / "reviews.csv.gz", reviews)
    subprocess.run([sys.executable, str(ROOT / "prepare_data.py")], cwd=tmp_path,
                   check=True, capture_output=True)
    return tmp_path / "data" / "processed"


def synthetic_processed_dir(tmp_path: Path, n_listings: int = 30, reviews_per_listing: int = 8) -> Path:
    data_dir = tmp_path / "processed"
    data_dir.mkdir()
    listings = pd.DataFrame({
        "id": [str(1000 + i) for i in range(n_listings)],
        "description": [f"Clean quiet flat near metro station number {i}" for i in range(n_listings)],
    })
    rows = []
    for i in range(n_listings):
        for j in range(reviews_per_listing):
            text = "" if j == 0 else f"Review {j}: very clean place, close to the metro, host was helpful {i}"
            rows.append({"listing_id": str(1000 + i), "id": f"r{i}_{j}",
                         "date": f"2026-0{1 + j % 9}-01", "comments": text})
    listings.to_csv(data_dir / "eligible_listings.csv", index=False)
    pd.DataFrame(rows).to_csv(data_dir / "eligible_reviews.csv", index=False)
    return data_dir


CASE = {
    "listing_id": "L1",
    "description": "Very clean apartment, quiet at night, fast wifi.",
    "reviews": [
        {"id": "r1", "text": "The apartment was very clean and bright."},
        {"id": "r2", "text": "Noisy street at night, it was hard to sleep."},
    ],
}


def result_with(promises: list[dict]) -> dict:
    return {"model": "test", "listing_id": "L1", "parsed": {"promises": promises}}


def promise(label="positive", evidence_for=(), evidence_against=(), ids=()):
    return {"promise": "p", "label": label, "evidence_for": list(evidence_for),
            "evidence_against": list(evidence_against), "evidence_review_ids": list(ids)}


class FakeResponse:
    def __init__(self, content: str):
        self._content = content

    def raise_for_status(self):
        return None

    def json(self):
        return {"choices": [{"message": {"content": self._content}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5}}


class FakeSession:
    def __init__(self, content: str):
        self.content = content
        self.payloads = []

    def post(self, url, json=None, timeout=None):  # noqa: A002 - mirrors requests API
        self.payloads.append(json)
        return FakeResponse(self.content)


def load_all_promises() -> pd.DataFrame:
    files = [FIRST / "promises_all_1000_corrected.csv", *sorted(NEXT.glob("part_*/promises.csv"))]
    frame = pd.concat([pd.read_csv(f, dtype=str, encoding="utf-8-sig") for f in files], ignore_index=True)
    norm = frame["promise"].fillna("").str.casefold().str.strip()
    return frame[~norm.isin(PLACEHOLDERS)].copy()


def listing_ids_of(folder: Path) -> set[str]:
    ids = set()
    for config in folder.glob("**/run_config.json"):
        if "retry" in config.parent.name or "schema_v2" in config.parent.name:
            continue
        ids |= set(json.loads(config.read_text(encoding="utf-8"))["listing_ids"])
    return ids


# --------------------------------------------------------------- FR-01 / FR-02
def test_TC01_bos_aciklamali_ilan_orneklemeye_alinmaz(tmp_path):
    listings = pd.DataFrame({"id": [1, 2], "description": ["", "Nice flat"],
                             "number_of_reviews": [50, 50], "review_scores_rating": [4.8, 4.8]})
    reviews = pd.DataFrame({"listing_id": [1, 2], "id": [11, 22], "comments": ["ok", "ok"]})
    out = run_prepare_data(tmp_path, listings, reviews)
    eligible = pd.read_csv(out / "eligible_listings.csv")
    assert eligible["id"].astype(str).tolist() == ["2"]


def test_TC02_on_yorumdan_az_ilan_orneklemeye_alinmaz(tmp_path):
    listings = pd.DataFrame({"id": [1, 2, 3], "description": ["A", "B", "C"],
                             "number_of_reviews": [9, 10, 25], "review_scores_rating": [4.5, 4.5, 4.5]})
    reviews = pd.DataFrame({"listing_id": [1, 2, 3], "id": [11, 22, 33], "comments": ["x", "y", "z"]})
    out = run_prepare_data(tmp_path, listings, reviews)
    eligible = pd.read_csv(out / "eligible_listings.csv")
    assert sorted(eligible["id"].astype(str)) == ["2", "3"]


def test_TC03_bos_review_metni_llm_girdisine_eklenmez(tmp_path):
    data_dir = synthetic_processed_dir(tmp_path)
    cases = cp.select_sample_streamed(data_dir, batch_size=10, seed=42, max_reviews=5)
    texts = [r["text"] for case in cases for r in case["reviews"]]
    assert texts and all(t.strip() for t in texts)


# --------------------------------------------------------------------- FR-03
def test_TC04_ayni_seed_ayni_orneklemi_uretir(tmp_path):
    data_dir = synthetic_processed_dir(tmp_path)
    first = cp.select_sample_streamed(data_dir, 10, 42, 5, total_listings=20, batch_index=1)
    second = cp.select_sample_streamed(data_dir, 10, 42, 5, total_listings=20, batch_index=1)
    assert [c["listing_id"] for c in first] == [c["listing_id"] for c in second]
    assert first == second


def test_TC05_exclude_listesindeki_idler_yeni_orneklemde_bulunmaz(tmp_path):
    data_dir = synthetic_processed_dir(tmp_path)
    excluded = {str(1000 + i) for i in range(0, 30, 2)}
    cases = cp.select_sample_streamed(data_dir, 10, 42, 5, excluded_listing_ids=excluded)
    assert cases and not ({c["listing_id"] for c in cases} & excluded)


# --------------------------------------------------------------------- FR-04
def test_TC06_alti_veya_daha_fazla_reviewda_en_fazla_bes_gonderilir(tmp_path):
    data_dir = synthetic_processed_dir(tmp_path, reviews_per_listing=9)
    cases = cp.select_sample_streamed(data_dir, 10, 42, 5)
    assert cases and all(len(c["reviews"]) == 5 for c in cases)


def test_TC06b_saklanan_tum_batch_girdilerinde_en_fazla_bes_review():
    files = list(BATCHES.glob("**/selected_inputs.json"))
    assert files
    for path in files:
        for case in json.loads(path.read_text(encoding="utf-8")):
            assert 1 <= len(case["reviews"]) <= 5, path


# --------------------------------------------------------------------- FR-06
def test_TC07_gecerli_json_cagrisi_gecerli_isaretlenir():
    session = FakeSession(json.dumps({"promises": [promise()]}))
    result = cp.run_one(session, "m", CASE, 5, 4, 900, True)
    assert result["json_valid"] and result["schema_valid"] and result["api_error"] is None


def test_TC08_bozuk_json_basarisiz_olarak_kaydedilir():
    session = FakeSession('{"promises": [ {"promise": "x", ')
    result = cp.run_one(session, "m", CASE, 5, 4, 900, True)
    assert result["json_valid"] is False and result["schema_valid"] is False
    assert result["parse_error"]
    assert cp.validate(result, CASE) == []


def test_TC09_izin_disi_label_reddedilir():
    rows = cp.validate(result_with([promise(label="great", evidence_for=["The apartment was very clean"], ids=["r1"])]), CASE)
    assert rows[0]["label_valid"] is False
    enum = cp.PROMISE_RESPONSE_SCHEMA["json_schema"]["schema"]["properties"]["promises"]["items"]["properties"]["label"]["enum"]
    assert set(enum) == ALLOWED_LABELS
    assert cp.PROMISE_RESPONSE_SCHEMA["json_schema"]["strict"] is True


# --------------------------------------------------------------------- FR-07
def test_TC10_birebir_alinti_exact_olarak_isaretlenir():
    row = cp.validate(result_with([promise(evidence_for=["The apartment was very clean"], ids=["r1"])]), CASE)[0]
    assert row["quote_match_methods"] == ["exact"] and row["evidence_valid"] is True


def test_TC11_normalize_esleme_kaynak_substring_ve_yontem_kaydedilir():
    row = cp.validate(result_with([promise(evidence_for=["the APARTMENT was very clean!!"], ids=["r1"])]), CASE)[0]
    assert row["quote_match_methods"] == ["normalized"]
    assert row["evidence_for"] == ["The apartment was very clean"]
    assert row["evidence_for_raw"] == ["the APARTMENT was very clean!!"]


def test_TC12_kaynakta_olmayan_alinti_gecersiz_olur():
    row = cp.validate(result_with([promise(evidence_for=["The rooftop pool was amazing"], ids=["r1"])]), CASE)[0]
    assert row["quote_valid"] is False and row["evidence_valid"] is False
    assert row["quote_match_methods"] == ["unverified"]


def test_TC13_yanlis_review_id_citation_alignment_basarisiz():
    row = cp.validate(result_with([promise(evidence_for=["The apartment was very clean"], ids=["r2"])]), CASE)[0]
    assert row["citation_alignment_valid"] is False
    assert row["model_cited_review_ids"] == ["r2"] and row["evidence_review_ids"] == ["r1"]


def test_TC14_sessizlikten_otomatik_negative_uretilmez():
    prompt = cp.make_prompt(CASE, 4, fast_mode=True)
    assert "Do not infer failure from silence" in prompt
    row = cp.validate(result_with([promise(label="insufficient_evidence")]), CASE)[0]
    assert row["label"] == "insufficient_evidence" and row["evidence_valid"] is True


# --------------------------------------------------------------------- AC-11
def test_TC15_insufficient_evidence_negatif_paydasina_girmez():
    frame = pd.read_csv(ANALYSIS / "listing_level_analysis_2000.csv", dtype={"listing_id": str})
    done = frame[frame["model_completed"]]
    denominator = done["positive_count"] + done["negative_count"] + done["mixed_count"]
    expected = done["negative_count"] / denominator.replace(0, np.nan)
    assert np.allclose(done["negative_promise_share"], expected, equal_nan=True)
    with_insufficient = done[done["insufficient_evidence_count"] > 0]
    assert len(with_insufficient) > 0
    assert (with_insufficient["promise_count"] > denominator.loc[with_insufficient.index]).all()


# --------------------------------------------------------------------- FR-09
def test_TC16_kesilen_batch_checkpointten_devam_eder(tmp_path):
    raw_path = tmp_path / "raw_model.json"
    cp.append_checkpoint_result(raw_path, {"listing_id": "A", "model": "m"})
    cp.append_checkpoint_result(raw_path, {"listing_id": "B", "model": "m"})
    raw_path.write_text('[{"listing_id": "A"', encoding="utf-8")  # kesinti: yarım JSON
    done = {item["listing_id"] for item in cp.load_checkpoint_results(raw_path)}
    assert done == {"A", "B"}


# --------------------------------------------------------------------- FR-10
def test_TC17_promise_aggregation_ilan_basina_tek_satir():
    frame = pd.read_csv(ANALYSIS / "listing_level_analysis_2000.csv", dtype={"listing_id": str})
    assert len(frame) == 2000 and frame["listing_id"].is_unique
    assert int(frame["model_completed"].sum()) == 1981


# --------------------------------------------------------------------- FR-11
def test_TC18_rating_llm_girdisinde_bulunmaz():
    leaky = {**CASE, "review_scores_rating": 4.97}
    session = FakeSession(json.dumps({"promises": []}))
    cp.run_one(session, "m", leaky, 5, 4, 900, True)
    sent = json.dumps(session.payloads[0], ensure_ascii=False)
    assert "4.97" not in sent and "review_scores" not in sent
    for path in BATCHES.glob("**/selected_inputs.json"):
        for case in json.loads(path.read_text(encoding="utf-8")):
            assert not (set(case) & RATING_KEYS), path


def test_TC19_kucuk_alt_gruplar_birlestirilir():
    series = pd.Series(["A"] * 25 + ["B"] * 19 + ["C"] * 3)
    pooled = rea.pool_rare(series)
    assert set(pooled) == {"A", "Other (<20)"}
    assert rea.MIN_CATEGORY_N == 20


# --------------------------------------------------------------------- FR-12
def test_TC20_insan_auditi_uc_boyutu_ayri_raporlar():
    audit = pd.read_csv(ANALYSIS / "human_audit_100_coding.csv", dtype=str)
    assert len(audit) == 100 and audit["listing_id"].is_unique
    allowed = {
        "audit_promise_coverage": {"complete", "partial", "missed"},
        "audit_label_agreement": {"all_agree", "some_disagree", "all_disagree"},
        "audit_evidence_support": {"all_supported", "some_unsupported", "all_unsupported"},
    }
    for column, values in allowed.items():
        assert audit[column].notna().all() and set(audit[column]) <= values
    assert (audit["audit_promise_coverage"] == "complete").sum() == 32
    assert (audit["audit_label_agreement"] == "all_agree").sum() == 76
    assert (audit["audit_evidence_support"] == "all_supported").sum() == 68


# ------------------------------------------------------- ek testler (AC-03 ... AC-20)
def test_TC21_iki_ana_set_arasinda_id_kesisimi_sifirdir():
    first, nxt = listing_ids_of(FIRST), listing_ids_of(NEXT)
    assert len(first) == 1000 and len(nxt) == 1000
    assert not (first & nxt)


def test_TC22_her_ilanda_en_fazla_dort_vaat_ve_izinli_etiket():
    promises = load_all_promises()
    assert promises.groupby("listing_id").size().max() <= 4
    assert set(promises["label"]) <= ALLOWED_LABELS
    assert len(promises) == 7907


def test_TC23_schema_gecerlilik_kapanis_esigi():
    calls = pd.read_csv(FIRST / "calls_all_1000_corrected.csv", dtype=str)
    valid = calls["schema_valid"].str.casefold().eq("true").mean()
    assert len(calls) == 1000 and valid >= 0.98


def test_TC24_regresyon_tam_rank_ve_kaldirac_kontrolu():
    summary = pd.read_csv(ANALYSIS / "multivariable_regression_summary.csv")
    assert (summary["rank"] == summary["n_parameters"]).all()
    assert (summary["rank"] == 24).all()
    assert (summary["max_leverage"] < 1).all()


def test_TC25_holm_duzeltmesi_dogru_uygulanir():
    p = [0.01, 0.04, 0.03, 0.2]
    assert np.allclose(rea.holm_adjust(p), [0.04, 0.09, 0.09, 0.2])
    summary = pd.read_csv(ANALYSIS / "multivariable_regression_summary.csv")
    assert (summary["p_holm_7_outcomes"] >= summary["p_value"]).all()


def test_TC26_ana_regresyon_sonucu_yeniden_uretilebilir():
    listings = pd.read_csv(ANALYSIS / "listing_level_analysis_2000.csv", dtype={"listing_id": str})
    listings = rea.attach_verified_share(listings, rea.read_promise_files())
    done = listings.dropna(subset=["negative_promise_share", "review_scores_rating"]).copy()
    for column in ("room_type", "property_type", "neighbourhood_cleansed"):
        done[column + "_pooled"] = rea.pool_rare(done[column])
    main = rea.fit_hc3(done, "review_scores_rating", "negative_promise_share")
    coef = next(c for c in main["coefficients"] if c["term"] == "negative_promise_share")
    assert main["n"] == 1981 and main["rank"] == 24
    assert coef["estimate"] == pytest.approx(-0.302, abs=0.001)
    verified = done.dropna(subset=["verified_negative_share"])
    sens = rea.fit_hc3(verified, "review_scores_rating", "verified_negative_share")
    sens_coef = next(c for c in sens["coefficients"] if c["term"] == "verified_negative_share")
    assert sens["n"] == 1967
    assert sens_coef["estimate"] == pytest.approx(-0.254, abs=0.001)


def test_TC27_dashboard_metrikleri_analiz_ciktilariyla_tutarli():
    html = (ROOT / "airbnb_dashboard" / "airbnb_dashboard.html").read_text(encoding="utf-8")
    summary = pd.read_csv(ANALYSIS / "analysis_summary.csv").set_index("metric")["value"]
    assert int(summary["completed_listings"]) == 1981 and int(summary["analyzed_promise_rows"]) == 7907
    for token in ("1.981", "7.907", "2.000"):
        assert token in html
    assert "<script" in html.lower()


def test_TC28_placeholder_ve_eksik_ilanlar_ayristirilir():
    summary = pd.read_csv(ANALYSIS / "analysis_summary.csv").set_index("metric")["value"]
    assert int(summary["placeholder_rows_removed"]) == 72
    assert int(summary["failed_or_missing_listings"]) == 19
    assert int(summary["raw_promise_rows"]) - 72 == int(summary["analyzed_promise_rows"])

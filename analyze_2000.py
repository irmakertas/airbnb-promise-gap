from __future__ import annotations

import ast
import csv
import math
import statistics
from collections import Counter, defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = Path(__file__).resolve().parent / "analysis_outputs"
FIRST_PROMISES = ROOT / "results" / "batches" / "qwen35_4b_1000" / "promises_all_1000_corrected.csv"
FIRST_CALLS = ROOT / "results" / "batches" / "qwen35_4b_1000" / "calls_all_1000_corrected.csv"
NEXT_BATCHES = ROOT / "results" / "batches" / "qwen35_4b_next"
LISTINGS = ROOT / "data" / "processed" / "eligible_listings.csv"
FAILED_ID = "1213746390246091858"
INVALID_PROMISES = {"short claim", "..."}

CATEGORY_TERMS = {
    "cleanliness": ("clean", "dirty", "dust", "dirt", "mould", "mold", "temiz", "kirli", "toz"),
    "location": ("location", "located", "central", "close", "near", "neighborhood", "konum", "merkezi", "yakın"),
    "comfort": ("comfortable", "comfort", "bed", "mattress", "quiet", "noise", "noisy", "rahat", "yatak", "sessiz"),
    "amenities": ("wifi", "wi-fi", "internet", "kitchen", "shower", "water", "heating", "air conditioning", "amenit", "mutfak"),
    "host_communication": ("host", "responsive", "helpful", "communication", "check-in", "check in", "ev sahibi", "iletişim"),
    "access": ("walk", "metro", "station", "parking", "stairs", "elevator", "accessible", "yürü", "otopark", "asansör"),
    "accuracy": ("photo", "pictured", "described", "exact", "same", "accurate", "fotoğraf", "aynı", "tanıml"),
    "value": ("value", "price", "worth", "expensive", "cheap", "fiyat", "değer"),
    "safety_privacy": ("safe", "security", "privacy", "secure", "güven", "mahremiyet"),
}


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def as_bool(value: str) -> bool:
    return value.strip().casefold() == "true"


def number(value: str) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def mean(values: list[float]) -> float | None:
    return statistics.mean(values) if values else None


def sample_sd(values: list[float]) -> float | None:
    return statistics.stdev(values) if len(values) > 1 else None


def percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * q
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def wilson(successes: int, total: int, z: float = 1.96) -> tuple[float, float] | None:
    if not total:
        return None
    p = successes / total
    denominator = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denominator
    margin = z * math.sqrt((p * (1 - p) + z * z / (4 * total)) / total) / denominator
    return centre - margin, centre + margin


def rank(values: list[float]) -> list[float]:
    result = [0.0] * len(values)
    for index, value in enumerate(sorted(enumerate(values), key=lambda pair: pair[1])):
        result[value[0]] = index + 1
    return result


def spearman(x: list[float], y: list[float]) -> float | None:
    if len(x) != len(y) or len(x) < 3:
        return None
    xr, yr = rank(x), rank(y)
    x_mean, y_mean = mean(xr), mean(yr)
    numerator = sum((a - x_mean) * (b - y_mean) for a, b in zip(xr, yr))
    denominator = math.sqrt(
        sum((a - x_mean) ** 2 for a in xr) * sum((b - y_mean) ** 2 for b in yr)
    )
    return numerator / denominator if denominator else None


def ols_slope(x: list[float], y: list[float]) -> float | None:
    if len(x) != len(y) or len(x) < 2:
        return None
    x_mean, y_mean = mean(x), mean(y)
    denominator = sum((value - x_mean) ** 2 for value in x)
    return sum((a - x_mean) * (b - y_mean) for a, b in zip(x, y)) / denominator if denominator else None


def fmt(value: float | None, digits: int = 3) -> str:
    return "NA" if value is None else f"{value:.{digits}f}"


def classify(promise: str) -> str:
    text = promise.casefold()
    matches = [category for category, terms in CATEGORY_TERMS.items() if any(term in text for term in terms)]
    return matches[0] if matches else "other"


def normalize_promise(value: str) -> str:
    return " ".join(value.casefold().split())


def parse_list(value: str) -> list:
    try:
        parsed = ast.literal_eval(value)
        return parsed if isinstance(parsed, list) else []
    except (ValueError, SyntaxError):
        return []


def load_promises() -> list[dict[str, str]]:
    rows = read_csv(FIRST_PROMISES)
    for batch_file in sorted(NEXT_BATCHES.glob("part_*/promises.csv")):
        rows.extend(read_csv(batch_file))
    return rows


def load_selected_listing_ids() -> set[str]:
    ids = {row["listing_id"] for row in read_csv(FIRST_CALLS)}
    for batch_file in sorted(NEXT_BATCHES.glob("part_*/calls.csv")):
        ids.update(row["listing_id"] for row in read_csv(batch_file))
    return ids


def write_csv(path: Path, rows: list[dict[str, object]], fields: list[str]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    promise_rows = load_promises()
    raw_promise_count = len(promise_rows)
    promise_rows = [row for row in promise_rows if normalize_promise(row.get("promise", "")) not in INVALID_PROMISES]
    listing_rows = read_csv(LISTINGS)
    selected_ids = load_selected_listing_ids()
    listing_map = {row["id"]: row for row in listing_rows if row["id"] in selected_ids}

    grouped: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in promise_rows:
        row["category"] = classify(row.get("promise", ""))
        row["evidence_verified"] = str(as_bool(row.get("evidence_valid", "")))
        grouped[row["listing_id"]].append(row)

    listing_analysis = []
    for listing_id, listing in listing_map.items():
        rows = grouped.get(listing_id, [])
        valid_labels = [row["label"] for row in rows if row["label"] in {"positive", "negative", "mixed"}]
        negative = sum(label == "negative" for label in valid_labels)
        positive = sum(label == "positive" for label in valid_labels)
        mixed = sum(label == "mixed" for label in valid_labels)
        insufficient = sum(row["label"] == "insufficient_evidence" for row in rows)
        denominator = positive + negative + mixed
        ratings = {key: number(listing.get(key, "")) for key in (
            "review_scores_rating", "review_scores_accuracy", "review_scores_cleanliness",
            "review_scores_checkin", "review_scores_communication", "review_scores_location",
            "review_scores_value", "number_of_reviews",
        )}
        listing_analysis.append({
            "listing_id": listing_id,
            "model_completed": str(bool(rows)),
            "promise_count": len(rows),
            "positive_count": positive,
            "negative_count": negative,
            "mixed_count": mixed,
            "insufficient_evidence_count": insufficient,
            "negative_promise_share": negative / denominator if denominator else None,
            "has_negative_promise": int(negative > 0),
            "evidence_valid_count": sum(row["evidence_verified"] == "True" for row in rows),
            "review_scores_rating": ratings["review_scores_rating"],
            "review_scores_accuracy": ratings["review_scores_accuracy"],
            "review_scores_cleanliness": ratings["review_scores_cleanliness"],
            "review_scores_checkin": ratings["review_scores_checkin"],
            "review_scores_communication": ratings["review_scores_communication"],
            "review_scores_location": ratings["review_scores_location"],
            "review_scores_value": ratings["review_scores_value"],
            "number_of_reviews": ratings["number_of_reviews"],
            "room_type": listing.get("room_type", ""),
            "property_type": listing.get("property_type", ""),
            "neighbourhood_cleansed": listing.get("neighbourhood_cleansed", ""),
        })

    completed = [row for row in listing_analysis if row["listing_id"] != FAILED_ID and row["promise_count"] > 0]
    ratings = [row["review_scores_rating"] for row in completed if row["review_scores_rating"] is not None]
    shares = [row["negative_promise_share"] for row in completed if row["negative_promise_share"] is not None]
    paired = [
        (row["review_scores_rating"], row["negative_promise_share"])
        for row in completed
        if row["review_scores_rating"] is not None and row["negative_promise_share"] is not None
    ]

    category_stats = []
    for category in sorted({row["category"] for row in promise_rows}):
        rows = [row for row in promise_rows if row["category"] == category]
        labels = Counter(row["label"] for row in rows)
        observed = labels["positive"] + labels["negative"] + labels["mixed"]
        category_stats.append({
            "category": category,
            "promise_count": len(rows),
            "positive_count": labels["positive"],
            "negative_count": labels["negative"],
            "mixed_count": labels["mixed"],
            "insufficient_count": labels["insufficient_evidence"],
            "negative_share_observed": labels["negative"] / observed if observed else None,
            "evidence_valid_share": sum(as_bool(row["evidence_valid"]) for row in rows) / len(rows) if rows else None,
        })

    promise_groups: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in promise_rows:
        promise_groups[normalize_promise(row.get("promise", ""))].append(row)
    promise_stats = []
    for normalized, rows in promise_groups.items():
        labels = Counter(row["label"] for row in rows)
        observed = labels["positive"] + labels["negative"] + labels["mixed"]
        if len(rows) >= 5:
            promise_stats.append({
                "promise_normalized": normalized,
                "example_promise": rows[0].get("promise", ""),
                "promise_count": len(rows),
                "positive_count": labels["positive"],
                "negative_count": labels["negative"],
                "mixed_count": labels["mixed"],
                "insufficient_count": labels["insufficient_evidence"],
                "negative_share_observed": labels["negative"] / observed if observed else None,
            })

    label_counts = Counter(row["label"] for row in promise_rows)
    verified_quotes = sum(int(number(row.get("verified_quote_count", "0")) or 0) for row in promise_rows)
    quote_count = sum(int(number(row.get("evidence_quote_count", "0")) or 0) for row in promise_rows)
    summary = {
        "promise_rows": len(promise_rows),
        "unique_listings_in_listing_file": len(listing_map),
        "completed_listings_with_promises": len(completed),
        "failed_or_missing_listing_count": len(listing_map) - len(completed),
        "labels": dict(label_counts),
        "evidence_valid_promise_share": sum(as_bool(row["evidence_valid"]) for row in promise_rows) / len(promise_rows),
        "quote_source_match_share": verified_quotes / quote_count if quote_count else None,
        "rating_mean": mean(ratings),
        "rating_sd": sample_sd(ratings),
        "rating_median": percentile(ratings, 0.5),
        "negative_share_mean": mean(shares),
        "negative_share_sd": sample_sd(shares),
        "negative_share_median": percentile(shares, 0.5),
        "negative_share_q1": percentile(shares, 0.25),
        "negative_share_q3": percentile(shares, 0.75),
        "spearman_rating_negative_share": spearman([pair[0] for pair in paired], [pair[1] for pair in paired]),
        "rating_mean_with_negative": mean([row["review_scores_rating"] for row in completed if row["has_negative_promise"] and row["review_scores_rating"] is not None]),
        "rating_mean_without_negative": mean([row["review_scores_rating"] for row in completed if not row["has_negative_promise"] and row["review_scores_rating"] is not None]),
        "rating_sd_with_negative": sample_sd([row["review_scores_rating"] for row in completed if row["has_negative_promise"] and row["review_scores_rating"] is not None]),
        "rating_sd_without_negative": sample_sd([row["review_scores_rating"] for row in completed if not row["has_negative_promise"] and row["review_scores_rating"] is not None]),
        "negative_share_rating_slope": ols_slope(
            [pair[1] for pair in paired],
            [pair[0] for pair in paired],
        ),
        "any_negative_count": sum(row["has_negative_promise"] for row in completed),
        "any_negative_ci95": wilson(sum(row["has_negative_promise"] for row in completed), len(completed)),
    }

    fields = list(listing_analysis[0])
    write_csv(OUTPUT_DIR / "listing_level_analysis_2000.csv", listing_analysis, fields)
    write_csv(OUTPUT_DIR / "category_analysis_2000.csv", category_stats, list(category_stats[0]))
    write_csv(OUTPUT_DIR / "promise_analysis_2000.csv", promise_stats, list(promise_stats[0]))

    report = [
        "# 2.000 İlan Detaylı Veri Analizi",
        "",
        "Bu rapor `analyze_2000.py` tarafından mevcut LLM promise çıktılarından üretilmiştir.",
        "Ana proje dosyaları ve ham sonuçlar değiştirilmemiştir.",
        "",
        "## 1. Veri kapsamı",
        "",
        f"- Promise satırı: **{summary['promise_rows']:,}**",
        f"- Placeholder/ölçüm artefaktı olarak dışlanan satır: **{raw_promise_count - summary['promise_rows']:,}** (`short claim`)",
        f"- Promise içeren tamamlanmış ilan: **{summary['completed_listings_with_promises']:,}**",
        f"- Analiz dışında kalan/eksik ilan: **{summary['failed_or_missing_listing_count']}** (`{FAILED_ID}`)",
        f"- Kanıt geçerli promise oranı: **{fmt(summary['evidence_valid_promise_share'] * 100, 2)}%**",
        f"- Kaynak review ile eşleşen alıntı oranı: **{fmt(summary['quote_source_match_share'] * 100, 2)}%**",
        "",
        "## 2. Promise etiketleri",
        "",
        "| Etiket | Sayı | Oran |",
        "|---|---:|---:|",
    ]
    for label in ("positive", "negative", "mixed", "insufficient_evidence"):
        count = label_counts[label]
        report.append(f"| {label} | {count:,} | {count / len(promise_rows) * 100:.2f}% |")
    report += [
        "",
        "Negative, kanıtla desteklenen vaat-gerçekleşme farkı olarak yorumlanmalıdır.",
        "Mixed ayrı tutulmuştur; insufficient evidence başarısız vaat değildir.",
        "",
        "## 3. En çok uyulmayan vaat kategorileri",
        "",
        "| Kategori | Promise | Negative | Gözlenen negative oranı | Evidence valid |",
        "|---|---:|---:|---:|---:|",
    ]
    for row in sorted(category_stats, key=lambda item: (item["negative_count"], item["promise_count"]), reverse=True):
        report.append(
            f"| {row['category']} | {row['promise_count']:,} | {row['negative_count']:,} | "
            f"{fmt(row['negative_share_observed'] * 100 if row['negative_share_observed'] is not None else None, 2)}% | "
            f"{fmt(row['evidence_valid_share'] * 100, 2)}% |"
        )
    report += [
        "",
        "Kategori eşleştirmesi promise metinleri üzerinde şeffaf keyword kurallarıyla yapılmıştır.",
        "Bu sınıflandırma keşifseldir; belirsiz veya çok kategorili vaatler manuel olarak kontrol edilmelidir.",
        "",
        "### Tekrarlanan vaat ifadeleri",
        "",
        "Aşağıdaki tablo en az 5 kez görülen normalize edilmiş ifadeler arasında",
        "negative sayısı en yüksek olanları gösterir. Tekil ifadeler ayrıca CSV'de korunmuştur.",
        "",
        "| Vaat ifadesi | Toplam | Negative | Gözlenen negative oranı |",
        "|---|---:|---:|---:|",
    ]
    for row in sorted(promise_stats, key=lambda item: (item["negative_count"], item["promise_count"]), reverse=True)[:20]:
        report.append(
            f"| {row['example_promise'].replace('|', '/')} | {row['promise_count']:,} | "
            f"{row['negative_count']:,} | {fmt(row['negative_share_observed'] * 100 if row['negative_share_observed'] is not None else None, 2)}% |"
        )
    report += [
        "",
        "## 4. İlan düzeyi dağılımlar",
        "",
        f"- Platform rating ortalaması: **{fmt(summary['rating_mean'])}**, SD: **{fmt(summary['rating_sd'])}**, medyan: **{fmt(summary['rating_median'])}**.",
        f"- İlan negative promise share ortalaması: **{fmt(summary['negative_share_mean'])}**, SD: **{fmt(summary['negative_share_sd'])}**, medyan: **{fmt(summary['negative_share_median'])}**.",
        f"- Negative share Q1-Q3: **{fmt(summary['negative_share_q1'])}-{fmt(summary['negative_share_q3'])}**.",
        f"- En az bir negative promise bulunan ilan: **{summary['any_negative_count']:,}/{summary['completed_listings_with_promises']:,}** "
        f"(%{summary['any_negative_count'] / summary['completed_listings_with_promises'] * 100:.2f}; yaklaşık %95 Wilson aralığı: "
        f"{fmt(summary['any_negative_ci95'][0] * 100, 2)}-{fmt(summary['any_negative_ci95'][1] * 100, 2)}%).",
        "",
        "## 5. Puanla ilişki",
        "",
        f"- Negative promise bulunan ilanların rating ortalaması: **{fmt(summary['rating_mean_with_negative'])}**.",
        f"  Bu grubun rating SD'si: **{fmt(summary['rating_sd_with_negative'])}**.",
        f"- Negative promise bulunmayan ilanların rating ortalaması: **{fmt(summary['rating_mean_without_negative'])}**.",
        f"  Bu grubun rating SD'si: **{fmt(summary['rating_sd_without_negative'])}**.",
        f"- Ortalama fark (negative olan - olmayan): **{fmt(summary['rating_mean_with_negative'] - summary['rating_mean_without_negative'])}** puan.",
        f"- Spearman korelasyonu (rating, negative promise share): **rho={fmt(summary['spearman_rating_negative_share'])}**.",
        f"- Basit OLS eğimi: negative share 1,00 arttığında rating değişimi **{fmt(summary['negative_share_rating_slope'])}** puan.",
        "",
        "Bu fark ilişki gösterir; nedensellik göstermez. Rating, yorum sayısı, oda tipi,",
        "mülk tipi ve mahalle gibi değişkenlerle karıştırılabilir. İleri aşamada robust",
        "regresyon ve grup büyüklüğü yeterli alt grup analizleri yapılmalıdır.",
        "",
        "## 6. Kalite ve ölçüm hatası",
        "",
        "- Her ilan için en fazla beş review kullanılmıştır; tüm review evreni kullanılmamıştır.",
        "- Model en fazla dört promise üretmiştir; sonuçlar tüm vaatlerin tam envanteri değildir.",
        "- Bir API/schema başarısızlığı ana analiz dışında bırakılmıştır.",
        "- Quote doğrulama oranı model doğruluğunun yerine geçmez; insan audit gerekir.",
        "- Keyword kategorileri manuel doğrulama olmadan kesin ölçüm kabul edilmemelidir.",
        "- Promise düzeyi sayımlar tanımlayıcıdır; rating ilişkisi ilan düzeyinde değerlendirilmiştir.",
        "",
        "## 7. Üretilen dosyalar",
        "",
        "- `analysis_outputs/listing_level_analysis_2000.csv`: ilan başına tek satır.",
        "- `analysis_outputs/category_analysis_2000.csv`: kategori ve etiket özeti.",
        "- `analysis_outputs/promise_analysis_2000.csv`: en az 5 kez görülen tekrar eden vaat ifadeleri.",
        "- `analysis_outputs/dashboard_2000/dashboard_2000.html`: kategori filtreli BI dashboard.",
        "- `analysis_outputs/dashboard_2000/charts/`: rapora eklenebilir dört SVG grafik.",
        "- Dashboard ve grafikler için `python project/generate_dashboard.py` çalıştırılmalıdır.",
        "- Bu rapor: hesapların yorumlu özeti.",
    ]
    (OUTPUT_DIR / "08_2000_ilan_detayli_analiz.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    (OUTPUT_DIR / "analysis_summary.csv").write_text(
        "metric,value\n" + "\n".join(f"{key},{value}" for key, value in summary.items() if not isinstance(value, (dict, tuple))) + "\n",
        encoding="utf-8",
    )
    print(f"Analiz tamamlandı: {OUTPUT_DIR}")


if __name__ == "__main__":
    main()

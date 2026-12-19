from typing import List, Dict, Any
from config import LLM_MODEL
from agent_pipeline import analyze_contract
from knowledge_base import OFFICIAL_LEGAL_CHUNKS

GOLD_DATASET: List[Dict[str, Any]] = [
    {
        "case_id": "CASE_01_CLEAN",
        "category": "no_issue",
        "text": (
            "住宅租賃契約書\n"
            "本契約於簽訂前已提供承租人契約審閱期5日。\n"
            "出租人：王大明（身分證字號：A123456789，電話：0912-345-678）\n"
            "承租人：陳小華（身分證字號：B223456789，電話：0922-111-222）\n"
            "租賃標的：新竹市東區光復路二段101號3樓\n"
            "租賃期間：2027-01-01 至 2027-12-31。\n"
            "租金：每月新台幣 18,000 元，每月 5 日前支付。\n"
            "押金：新台幣 36,000 元（相當於二個月租金）。\n"
            "修繕責任：租賃住宅及附屬設備損壞時，除可歸責於承租人外，由出租人負責修繕。\n"
            "提前終止：任一方得提前一個月書面通知終止租約，違約金不得超過一個月租金。"
        ),
        "expected_rules": [],
    },
    {
        "case_id": "CASE_02_DEPOSIT_OVER",
        "category": "numeric_violation",
        "text": (
            "住宅租賃契約書\n"
            "契約審閱期3日。\n"
            "出租人：林先生\n承租人：張小姐\n"
            "租賃標的：台北市大安區和平東路一段50號\n"
            "租賃期間：2027-02-01 至 2028-01-31。\n"
            "租金：每月 20,000 元，每月 1 日繳納。\n"
            "押金：60,000 元。\n"
            "修繕責任：自然損壞由出租人修繕。\n"
            "提前終止：需提前一個月通知。"
        ),
        "expected_rules": ["DEPOSIT_LIMIT_EXCEEDED"],
    },
    {
        "case_id": "CASE_03_PROHIBITED_REG",
        "category": "prohibited_clause",
        "text": (
            "住宅租賃契約書\n"
            "契約審閱期3日。\n"
            "出租人：黃先生\n承租人：李同學\n"
            "租賃標的：新竹市東區建功一路20號\n"
            "租賃期間：2027-03-01 至 2028-02-28。\n"
            "租金：每月 12,000 元，每月 5 日繳納。\n"
            "押金：24,000 元。\n"
            "修繕責任：設備損壞由出租人修繕。\n"
            "提前終止：提前一個月書面通知。\n"
            "特別約定：承租人不得將戶籍遷入本租賃住宅。"
        ),
        "expected_rules": ["PROHIBITED_HOUSEHOLD_REG"],
    },
    {
        "case_id": "CASE_04_DATE_AND_MISSING",
        "category": "text_contradiction_and_missing",
        "text": (
            "住宅租賃契約書\n"
            "出租人：周先生\n承租人：吳同學\n"
            "租賃標的：台南市東區大學路1號\n"
            "租賃期間：2028-05-01 至 2027-05-01。\n"
            "租金：每月 15,000 元。\n"
            "押金：30,000 元。"
        ),
        "expected_rules": [
            "INVALID_DATE_ORDER",
            "MISSING_REVIEW_PERIOD",
            "MISSING_REPAIR_CLAUSE",
            "MISSING_TERMINATION_CLAUSE",
        ],
    },
    {
        "case_id": "CASE_05_MULTI_VIOLATION",
        "category": "multi_issue",
        "text": (
            "住宅租賃契約書\n"
            "承租人自願拋棄契約審閱期間。\n"
            "出租人：趙先生\n承租人：孫同學\n"
            "租賃標的：台中市西屯區台灣大道三段99號\n"
            "租賃期間：2027-07-01 至 2028-06-30。\n"
            "租金：每月 10,000 元，每月 10 日支付。\n"
            "押金：25,000 元。\n"
            "房屋設備如有損壞，一律由承租人負責修繕。\n"
            "提前終止：雙方得提前一個月通知。"
        ),
        "expected_rules": [
            "PROHIBITED_WAIVE_REVIEW",
            "DEPOSIT_LIMIT_EXCEEDED",
            "ONE_SIDED_REPAIR_RISK",
        ],
    },
]


def evaluate_all_modes():
    modes = ["single_llm", "llm_rag", "llm_rag_validator", "full_agent"]
    valid_source_ids = {s["source_id"] for s in OFFICIAL_LEGAL_CHUNKS}

    print(f"Running ContractGuard AI Ablation Study on OpenAI Model: {LLM_MODEL}\n")
    print(
        f"{'Architecture':<20} | {'Recall':<8} | {'FPR':<8} | {'CiteAcc':<8} | {'JSONAcc':<8} | {'Repairs':<7} | {'AvgLat(s)':<9}"
    )
    print("-" * 86)

    for mode in modes:
        tp = fp = fn = tn = 0
        total_citations = 0
        valid_citations = 0
        json_valid_count = 0
        total_repairs = 0
        latencies = []

        for case in GOLD_DATASET:
            res = analyze_contract(case["text"], mode=mode)
            latencies.append(res["latency_sec"])
            total_repairs += res["total_retries"]
            if res["json_valid"]:
                json_valid_count += 1

            findings = res["review"]["findings"]
            pred_rules = {f["rule"] for f in findings}
            exp_rules = set(case["expected_rules"])

            if not exp_rules:
                if not pred_rules:
                    tn += 1
                else:
                    fp += len(pred_rules)
            else:
                tp += len(pred_rules & exp_rules)
                fn += len(exp_rules - pred_rules)
                fp += len(pred_rules - exp_rules)

            for f in findings:
                if f.get("source_id"):
                    total_citations += 1
                    if f["source_id"] in valid_source_ids:
                        valid_citations += 1

        recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        fpr = fp / (fp + tn) if (fp + tn) > 0 else 0.0
        cite_acc = valid_citations / total_citations if total_citations > 0 else 0.0
        json_acc = json_valid_count / len(GOLD_DATASET)
        avg_lat = sum(latencies) / len(latencies)

        print(
            f"{mode:<20} | {recall:<8.2%} | {fpr:<8.2%} | {cite_acc:<8.2%} | {json_acc:<8.2%} | {total_repairs:<7} | {avg_lat:<9.2f}"
        )


if __name__ == "__main__":
    evaluate_all_modes()
import re
from datetime import datetime
from typing import List, Dict, Any, Set
from schemas import ExtractedContract, ReviewOutput


def run_deterministic_rules(contract: ExtractedContract, raw_masked_text: str) -> List[Dict[str, Any]]:
    violations: List[Dict[str, Any]] = []

    # 1. 必填當事人與標的檢查
    if not contract.parties.landlord.name:
        violations.append({
            "rule": "MISSING_LANDLORD_NAME",
            "type": "OBJECTIVE_MISSING_ITEM",
            "severity": "high",
            "source_id": "MOI_RENTAL_2025_REQ_01",
            "message": "缺少出租人姓名或相關資訊。",
        })
    if not contract.parties.tenant.name:
        violations.append({
            "rule": "MISSING_TENANT_NAME",
            "type": "OBJECTIVE_MISSING_ITEM",
            "severity": "high",
            "source_id": "MOI_RENTAL_2025_REQ_01",
            "message": "缺少承租人姓名或相關資訊。",
        })
    if not contract.property_info.address:
        violations.append({
            "rule": "MISSING_PROPERTY_ADDRESS",
            "type": "OBJECTIVE_MISSING_ITEM",
            "severity": "high",
            "source_id": "MOI_RENTAL_2025_REQ_01",
            "message": "缺少租賃住宅坐落地址。",
        })

    # 2. 租賃期間與日期順序檢查
    start = contract.lease_period.start_date
    end = contract.lease_period.end_date
    if not start or not end:
        violations.append({
            "rule": "MISSING_LEASE_PERIOD",
            "type": "OBJECTIVE_MISSING_ITEM",
            "severity": "high",
            "source_id": "MOI_RENTAL_2025_REQ_03",
            "message": "缺少完整租賃起始日或終止日。",
        })
    else:
        try:
            d_start = datetime.strptime(start, "%Y-%m-%d")
            d_end = datetime.strptime(end, "%Y-%m-%d")
            if d_start >= d_end:
                violations.append({
                    "rule": "INVALID_DATE_ORDER",
                    "type": "TEXT_CONTRADICTION",
                    "severity": "high",
                    "source_id": "MOI_RENTAL_2025_REQ_03",
                    "message": f"租賃終止日 ({end}) 早於或等於起始日 ({start})。",
                })
        except ValueError:
            violations.append({
                "rule": "INVALID_DATE_FORMAT",
                "type": "OBJECTIVE_RULE_VIOLATION",
                "severity": "medium",
                "source_id": "MOI_RENTAL_2025_REQ_03",
                "message": f"日期格式無法解析：{start} ~ {end}。",
            })

    # 3. 租金與押金上限檢查（租賃條例第7條：押金 <= 2個月租金）
    rent = contract.payment.monthly_rent
    deposit = contract.payment.deposit
    if rent is None:
        violations.append({
            "rule": "MISSING_MONTHLY_RENT",
            "type": "OBJECTIVE_MISSING_ITEM",
            "severity": "high",
            "source_id": "MOI_RENTAL_2025_REQ_04",
            "message": "缺少每月租金金額。",
        })
    if rent is not None and deposit is not None:
        if deposit > 2 * rent:
            violations.append({
                "rule": "DEPOSIT_LIMIT_EXCEEDED",
                "type": "OBJECTIVE_RULE_VIOLATION",
                "severity": "high",
                "source_id": "LAW_RENTAL_ART_07",
                "message": f"押金 {deposit:,.0f} 元超過兩個月租金總額上限 ({2 * rent:,.0f} 元)。",
            })

    # 4. 契約審閱期檢查（至少 3 日）
    if contract.review_period_days is None:
        violations.append({
            "rule": "MISSING_REVIEW_PERIOD",
            "type": "OBJECTIVE_MISSING_ITEM",
            "severity": "medium",
            "source_id": "MOI_RENTAL_2025_REQ_01",
            "message": "未載明契約審閱期間（應提供至少 3 日審閱期）。",
        })
    elif contract.review_period_days < 3:
        violations.append({
            "rule": "INSUFFICIENT_REVIEW_PERIOD",
            "type": "OBJECTIVE_RULE_VIOLATION",
            "severity": "high",
            "source_id": "MOI_RENTAL_2025_REQ_01",
            "message": f"契約審閱期僅 {contract.review_period_days} 日，低於法定至少 3 日規定。",
        })

    # 5. 必備條款存在性檢查（修繕責任、提前終止）
    if not contract.repair_responsibility_present:
        violations.append({
            "rule": "MISSING_REPAIR_CLAUSE",
            "type": "OBJECTIVE_MISSING_ITEM",
            "severity": "medium",
            "source_id": "MOI_RENTAL_2025_REQ_08",
            "message": "契約缺少房屋與設備修繕責任歸屬條款。",
        })
    if not contract.termination_clause_present:
        violations.append({
            "rule": "MISSING_TERMINATION_CLAUSE",
            "type": "OBJECTIVE_MISSING_ITEM",
            "severity": "medium",
            "source_id": "MOI_RENTAL_2025_REQ_11",
            "message": "契約缺少提前終止租約與通知期限條款。",
        })

    # 6. 不得記載事項高精準關鍵語意規則
    prohibited_patterns = [
        (
            r"不得.*遷入戶籍|禁止.*設籍|不可.*入戶籍",
            "PROHIBITED_HOUSEHOLD_REG",
            "MOI_RENTAL_2025_PROHIB_03",
            "出現「不得遷入戶籍」約定，違反內政部住宅租賃定型化契約不得記載事項。",
        ),
        (
            r"拋棄.*審閱期|放棄.*審閱期",
            "PROHIBITED_WAIVE_REVIEW",
            "MOI_RENTAL_2025_PROHIB_01",
            "出現「拋棄契約審閱期」約定，違反內政部住宅租賃定型化契約不得記載事項。",
        ),
        # (
        #     r"(房屋稅|地價稅).*增加.*由承租人負擔|稅賦.*轉嫁.*承租人",
        #     "PROHIBITED_TAX_SHIFTING",
        #     "MOI_RENTAL_2025_PROHIB_04",
        #     "出現將出租人應負擔之稅賦增加部分轉嫁承租人之約定，違反不得記載事項。",
        # ),
        (
        r"(?<!不得將)(?<!不得)(?:房屋稅|地價稅|稅賦)(?:(?!不得|不可|禁止).){0,30}(?:由承租人負擔|轉嫁(?:給|由)?承租人)",
        "PROHIBITED_TAX_SHIFTING",
        "MOI_RENTAL_2025_PROHIB_04",
        "出現將出租人應負擔之稅賦增加部分轉嫁承租人之約定，違反不得記載事項。",
        ),
    ]
    for pat, rule_code, src_id, msg in prohibited_patterns:
        if re.search(pat, raw_masked_text):
            violations.append({
                "rule": rule_code,
                "type": "PROHIBITED_CLAUSE",
                "severity": "high",
                "source_id": src_id,
                "message": msg,
            })

    # 7. 高風險片面修繕條款預警（需法律專業判斷）
    if re.search(r"(一律|全部|均)由承租人負責修繕", raw_masked_text):
        violations.append({
            "rule": "ONE_SIDED_REPAIR_RISK",
            "type": "POSSIBLE_LEGAL_RISK",
            "severity": "medium",
            "source_id": "MOI_RENTAL_2025_REQ_08",
            "message": "約定所有設備損壞「一律由承租人負責修繕」，可能與定型化契約修繕原則衝突，建議尋求法律專業確認。",
        })

    return violations


def validate_review_consistency(
    review: ReviewOutput,
    det_violations: List[Dict[str, Any]],
    allowed_source_ids: Set[str],
) -> List[str]:
    """檢查 LLM 審查報告是否遺漏確定性規則異常，或引用了不存在的 source_id"""
    errors: List[str] = []
    reported_rules = {f.rule for f in review.findings}

    # 1. 確保所有 Python 確定性規則違規都被納入 findings
    for v in det_violations:
        if v["rule"] not in reported_rules:
            errors.append(
                f"遺漏確定性驗證違規規則 `{v['rule']}`（{v['message']}），必須列入 findings。"
            )

    # 2. 確保每項 citation 都來自本輪 RAG 檢索結果，杜絕幻覺法條
    for f in review.findings:
        if f.source_id and f.source_id not in allowed_source_ids:
            errors.append(
                f"Finding `{f.id}` 引用了不存在或未檢索到的 source_id `{f.source_id}`。"
                f"僅允許使用：{sorted(list(allowed_source_ids))}，若無依據請設 insufficient_evidence=true 且 source_id=null。"
            )

    return errors
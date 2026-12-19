import json
import re
import time
from typing import Dict, Any, List, Tuple
from pydantic import ValidationError

from config import get_llm_client, LLM_MODEL, MAX_REPAIR_RETRIES
from schemas import ExtractedContract, ReviewOutput, RevisedContractOutput
from pii_masker import mask_pii, unmask_pii
from knowledge_base import retrieve_legal_sources, OFFICIAL_LEGAL_CHUNKS
from validator import run_deterministic_rules, validate_review_consistency


def _extract_json_block(raw_text: str) -> str:
    match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw_text, re.DOTALL)
    if match:
        return match.group(1)
    start = raw_text.find("{")
    end = raw_text.rfind("}")
    if start != -1 and end != -1 and end > start:
        return raw_text[start : end + 1]
    return raw_text


def _call_chat_json(system_prompt: str, user_prompt: str) -> str:
    """透過 OpenAI 官方 API 呼叫模型並啟用 JSON Mode"""
    client = get_llm_client()
    resp = client.chat.completions.create(
        model=LLM_MODEL,
        temperature=0.0,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    )
    return resp.choices[0].message.content or "{}"


def extract_contract_with_repair(
    masked_text: str, enable_repair: bool = True
) -> Tuple[ExtractedContract, int, List[str], bool]:
    """階段一：將去識別化合約抽成符合 JSON Schema 的結構化資料（含 bounded repair）"""
    schema_hint = json.dumps(ExtractedContract.model_json_schema(), ensure_ascii=False)
    sys_prompt = (
        "你是台灣住宅租賃契約結構化抽取助手。請嚴格依照指定的 JSON Schema 抽取合約欄位，"
        "不可編造合約中不存在的數值。若合約未提及某欄位，請填 null 或 false。"
        "請特別注意：parties.landlord.name 與 parties.tenant.name 可填入去識別化代碼如 [PERSON_001]；"
        "property_info.address 可填入 [ADDRESS_001]；"
        "若合約有提及審閱期天數請填入 review_period_days 整數；"
        "若有提及修繕責任請將 repair_responsibility_present 設為 true；"
        "若有提及提前終止租約請將 termination_clause_present 設為 true。"
        "只輸出合法 JSON 物件，不要輸出任何多餘說明文字。"
    )
    user_prompt = f"JSON Schema:\n{schema_hint}\n\n合約內容：\n{masked_text}"

    repair_logs: List[str] = []
    retries = 0
    max_attempts = (MAX_REPAIR_RETRIES + 1) if enable_repair else 1

    last_raw = ""
    for attempt in range(max_attempts):
        last_raw = _call_chat_json(sys_prompt, user_prompt)
        try:
            parsed = json.loads(_extract_json_block(last_raw))
            extracted = ExtractedContract.model_validate(parsed)
            return extracted, retries, repair_logs, True
        except (json.JSONDecodeError, ValidationError) as e:
            if attempt < max_attempts - 1:
                retries += 1
                err_msg = str(e)
                repair_logs.append(f"[Extraction Repair #{retries}] JSON Schema 驗證失敗：{err_msg[:180]}")
                user_prompt = (
                    f"你上一次輸出的 JSON 未通過 Schema 驗證。\n錯誤訊息：\n{err_msg}\n"
                    f"上一次輸出：\n{last_raw}\n"
                    "請修正格式錯誤並僅輸出合法 JSON，嚴禁修改原始合約數值。"
                )
            else:
                repair_logs.append(f"[Extraction Failed] 達最大重試上限仍格式錯誤：{str(e)[:120]}")

    return ExtractedContract(), retries, repair_logs, False


def analyze_contract(
    raw_text: str,
    mode: str = "full_agent",  # "single_llm" | "llm_rag" | "llm_rag_validator" | "full_agent"
) -> Dict[str, Any]:
    t0 = time.perf_counter()
    masked_text, pii_map = mask_pii(raw_text)

    use_rag = mode in ("llm_rag", "llm_rag_validator", "full_agent")
    use_validator = mode in ("llm_rag_validator", "full_agent")
    use_repair = mode == "full_agent"

    # Step 1: 結構化條款擷取
    extracted, extract_retries, repair_logs, extract_json_ok = extract_contract_with_repair(
        masked_text, enable_repair=use_repair
    )

    # Step 2: 確定性 Python 規則驗證
    det_violations = run_deterministic_rules(extracted, masked_text) if use_validator else []

    # Step 3: 官方法規 RAG 檢索
    retrieved_sources = retrieve_legal_sources(masked_text, top_k=6) if use_rag else []
    allowed_ids = {s["source_id"] for s in retrieved_sources}

    # Step 4: LLM Legal Reviewer + Bounded Generate-Validate-Repair
    review_schema_hint = json.dumps(ReviewOutput.model_json_schema(), ensure_ascii=False)
    sys_prompt = (
        "你是台灣住宅租賃契約審查助手（ContractGuard AI）。你的任務是協助使用者檢查契約缺漏、矛盾與風險，"
        "絕不扮演律師，也不斷言契約最終法律效力。\n"
        "嚴格規則：\n"
        "1. 僅輸出符合 ReviewOutput Schema 的合法 JSON 物件。\n"
        "2. 每項 finding 的 source_id 必須完全來自提供的『官方法規檢索結果』，絕不可自行編造法條編號。\n"
        "3. 若無對應法規來源（例如未提供檢索結果），請將 source_id 設為 null 並將 insufficient_evidence 設為 true。\n"
        "4. 若有提供『Python 確定性規則異常』，必須全數納入 findings 中（保留相同的 rule 代碼），且不可篡改原始合約數值。\n"
        "5. 若合約完全正常無異常，findings 請回傳空陣列 []，completeness_score 給 10。"
    )

    base_user_prompt = (
        f"輸出 JSON Schema：\n{review_schema_hint}\n\n"
        f"【合約原文（已去識別化）】\n{masked_text}\n\n"
        f"【結構化抽取結果】\n{extracted.model_dump_json(ensure_ascii=False)}\n\n"
        f"【Python 確定性規則異常】\n{json.dumps(det_violations, ensure_ascii=False)}\n\n"
        f"【官方法規檢索結果】\n{json.dumps(retrieved_sources, ensure_ascii=False)}"
    )

    review_retries = 0
    max_attempts = (MAX_REPAIR_RETRIES + 1) if use_repair else 1
    final_review: ReviewOutput | None = None
    unresolved_errors: List[str] = []
    review_json_ok = False
    current_prompt = base_user_prompt

    for attempt in range(max_attempts):
        raw_out = _call_chat_json(sys_prompt, current_prompt)
        try:
            parsed = json.loads(_extract_json_block(raw_out))
            candidate = ReviewOutput.model_validate(parsed)
            review_json_ok = True

            if use_validator:
                consistency_errors = validate_review_consistency(
                    candidate, det_violations, allowed_ids
                )
            else:
                consistency_errors = []

            if not consistency_errors:
                final_review = candidate
                unresolved_errors = []
                break

            unresolved_errors = consistency_errors
            if attempt < max_attempts - 1:
                review_retries += 1
                repair_logs.append(
                    f"[Review Repair #{review_retries}] 規則或引用核對未通過：{'; '.join(consistency_errors)}"
                )
                current_prompt = (
                    f"你的上一次審查輸出未通過驗證器檢查，請修正以下錯誤：\n"
                    f"{json.dumps(consistency_errors, ensure_ascii=False)}\n\n"
                    f"【原始請求資訊】\n{base_user_prompt}\n\n"
                    f"【你上一次的輸出】\n{raw_out}\n\n"
                    "注意：嚴禁修改原始合約數值，僅修正遺漏的規則或錯誤的 source_id 引用，並只輸出合法 JSON。"
                )
            else:
                final_review = candidate
                repair_logs.append(
                    f"[Review Incomplete] 達最大重試上限 ({MAX_REPAIR_RETRIES} 次)，尚有未解決項目。"
                )
        except (json.JSONDecodeError, ValidationError) as e:
            unresolved_errors = [f"JSON Schema 格式錯誤：{str(e)}"]
            if attempt < max_attempts - 1:
                review_retries += 1
                repair_logs.append(f"[Review Repair #{review_retries}] JSON 格式錯誤：{str(e)[:150]}")
                current_prompt = (
                    f"你上一次的輸出不是合法的 ReviewOutput JSON：{str(e)}\n"
                    f"請重新輸出合法 JSON。\n\n{base_user_prompt}"
                )

    if final_review is None:
        fallback_findings = [
            {
                "id": f"F{i+1:02d}",
                "type": v["type"],
                "rule": v["rule"],
                "severity": v["severity"],
                "clause_text": "（由確定性規則引擎自動偵測）",
                "explanation": v["message"],
                "source_id": v["source_id"],
                "insufficient_evidence": False,
                "requires_professional_review": v["type"] == "POSSIBLE_LEGAL_RISK",
            }
            for i, v in enumerate(det_violations)
        ]
        final_review = ReviewOutput(
            completeness_score=max(0, 10 - len(fallback_findings) * 2),
            findings=fallback_findings,
            summary="LLM 輸出格式未通過驗證上限，以下為確定性規則引擎客觀檢出之項目。",
        )

    elapsed_sec = round(time.perf_counter() - t0, 2)
    source_lookup = {s["source_id"]: s for s in OFFICIAL_LEGAL_CHUNKS}

    return {
        "status": "complete" if not unresolved_errors else "incomplete",
        "mode": mode,
        "latency_sec": elapsed_sec,
        "json_valid": extract_json_ok and review_json_ok,
        "pii_masked_count": len(pii_map),
        "pii_mapping": pii_map,
        "masked_text": masked_text,
        "extracted_contract": extracted.model_dump(),
        "deterministic_violations": det_violations,
        "retrieved_sources": retrieved_sources,
        "review": final_review.model_dump(),
        "source_lookup": source_lookup,
        "total_retries": extract_retries + review_retries,
        "repair_logs": repair_logs,
        "unresolved_errors": unresolved_errors,
    }


def generate_revised_contract(analysis_result: Dict[str, Any]) -> Dict[str, Any]:
    """依據審查發現與內政部住宅租賃定型化契約範本，生成合規修正版合約並於本地還原個資"""
    masked_text = analysis_result["masked_text"]
    pii_mapping = analysis_result["pii_mapping"]
    extracted = analysis_result["extracted_contract"]
    findings = analysis_result["review"]["findings"]
    retrieved_sources = analysis_result["retrieved_sources"]

    schema_hint = json.dumps(RevisedContractOutput.model_json_schema(), ensure_ascii=False)
    sys_prompt = (
        "你是台灣住宅租賃契約法遵修訂助手。請根據原始去識別化合約、審查異常清單與內政部『住宅租賃定型化契約應記載及不得記載事項（2025年4月18日修正版）』，"
        "生成一份結構完整、符合官方定型化契約範本格式的修正版合約。\n"
        "嚴格修訂原則：\n"
        "1. 必須完整保留原有的去識別化代號（如 [PERSON_001]、[ID_001]、[PHONE_001]、[EMAIL_001]、[ADDRESS_001]），不可改寫、翻譯或刪除括號代號。\n"
        "2. 採用內政部官方標準條次結構排版，包含：契約審閱權（至少3日）、立契約書人、第一條 租賃標的、第二條 租賃期間、"
        "第三條 租金約定及支付、第四條 押金約定及返還、第五條 相關費用之支付、第六條 稅費負擔之約定、第七條 使用租賃住宅之限制、"
        "第八條 修繕、第九條 提前終止租約之約定、第十條 租賃住宅之返還、第十一條 爭議處理及立契約書人簽章欄。\n"
        "3. 自動修正所有客觀違規與不得記載事項：\n"
        "   - 若押金超過 2 個月租金，自動調降為『2 個月租金總額』，並在 revision_notes 說明依據《租賃住宅市場發展及管理條例》第7條修正。\n"
        "   - 刪除『不得遷入戶籍』、『拋棄審閱期』、『稅賦轉嫁承租人』等違法禁止約定。\n"
        "   - 若原合約約定『所有損壞一律由承租人修繕』，改寫為官方標準條款（除可歸責於承租人之事由外，原則上由出租人負責修繕）。\n"
        "   - 補齊原合約缺漏之契約審閱期（預設 3 日）與提前終止條款（提前一個月通知，違約金最高不超過一個月租金）。\n"
        "4. 若原合約存在無法自動推斷的矛盾或缺漏（例如起訖日期顛倒、缺少租金金額或地址），請在合約對應位置標註『【待雙方確認補填：原因】』，"
        "並將該項目列入 unresolved_placeholders，嚴禁自行捏造日期或金額。\n"
        "5. 僅輸出符合 RevisedContractOutput Schema 的合法 JSON 物件。"
    )

    user_prompt = (
        f"輸出 JSON Schema：\n{schema_hint}\n\n"
        f"【原始合約（已去識別化）】\n{masked_text}\n\n"
        f"【結構化抽取資料】\n{json.dumps(extracted, ensure_ascii=False)}\n\n"
        f"【系統檢出之異常與風險清單】\n{json.dumps(findings, ensure_ascii=False)}\n\n"
        f"【官方法規依據】\n{json.dumps(retrieved_sources, ensure_ascii=False)}"
    )

    raw_out = _call_chat_json(sys_prompt, user_prompt)
    parsed = json.loads(_extract_json_block(raw_out))
    revised_obj = RevisedContractOutput.model_validate(parsed)

    # 對修正後的合約（去識別化狀態）再次執行確定性規則複檢，驗證違規是否已消除
    re_extracted, _, _, _ = extract_contract_with_repair(
        revised_obj.revised_contract_text, enable_repair=False
    )
    remaining_violations = run_deterministic_rules(
        re_extracted, revised_obj.revised_contract_text
    )

    # 在本地端將 [PERSON_001] 等代號還原為原始個資
    final_unmasked_contract = unmask_pii(revised_obj.revised_contract_text, pii_mapping)

    return {
        "revised_contract_text": final_unmasked_contract,
        "revision_notes": revised_obj.revision_notes,
        "unresolved_placeholders": revised_obj.unresolved_placeholders,
        "remaining_violations": remaining_violations,
    }
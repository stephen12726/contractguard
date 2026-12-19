import streamlit as st
from config import LLM_MODEL
from agent_pipeline import analyze_contract, generate_revised_contract

st.set_page_config(page_title="ContractGuard AI", layout="wide")

st.title("ContractGuard AI：結合 RAG 與 Generate-Validate-Repair 的契約缺漏檢查 Agent")
st.info(
    "⚠️ **免責聲明**：本系統為契約資訊整理與缺漏篩查工具，結果與自動修正草稿僅供參考，不構成法律意見，"
    "亦不取代律師或其他專業法律服務。正式簽約前請雙方逐條確認，必要時尋求合格法律專業人士協助。"
)

SAMPLE_FLAWED = """住宅租賃契約書
出租人：王小明（身分證字號：A123456789，電話：0912-345-678）
承租人：陳小華（身分證字號：B223456789，電話：0987-654-321）
租賃標的：新竹市東區光復路二段101號5樓
租賃期間：2027-01-01 至 2027-12-31。
租金：每月新台幣 20,000 元，每月 5 日前支付。
押金：新台幣 60,000 元。
房屋設備如有損壞，一律由承租人負責修繕。
特別約定：承租人不得將戶籍遷入本租賃住宅。"""

SAMPLE_CLEAN = """住宅租賃契約書
本契約於簽訂前已提供承租人契約審閱期5日。
出租人：林志明（身分證字號：A123456789，電話：0912-111-222）
承租人：李雅婷（身分證字號：F223456789，電話：0933-444-555）
租賃標的：新竹市東區建功一路10號2樓
租賃期間：2027-01-01 至 2027-12-31。
租金：每月新台幣 16,000 元，每月 5 日前支付。
押金：新台幣 32,000 元。
修繕責任：租賃住宅及附屬設備損壞時，除可歸責於承租人之事由外，由出租人負責修繕。
提前終止：任一方得提前一個月書面通知終止租約，違約金最高不超過一個月租金。"""

# 初始化輸入框狀態（僅首次載入頁面時執行）
if "contract_input" not in st.session_state:
    st.session_state["contract_input"] = SAMPLE_FLAWED


def on_upload_txt():
    """僅在使用者重新選擇 .txt 檔案時觸發，避免每次 rerun 蓋掉按鈕範例"""
    uploaded = st.session_state.get("txt_uploader")
    if uploaded is not None:
        raw_bytes = uploaded.getvalue()
        try:
            content = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            content = raw_bytes.decode("cp950", errors="ignore")
        st.session_state["contract_input"] = content
        st.session_state.pop("last_result", None)
        st.session_state.pop("revised_result", None)


def load_sample(sample_text: str):
    """點擊範例按鈕時，於重繪前直接更新輸入框狀態"""
    st.session_state["contract_input"] = sample_text
    st.session_state.pop("last_result", None)
    st.session_state.pop("revised_result", None)


with st.sidebar:
    st.header("系統設定與範例")
    st.caption(f"目前連線模型：`{LLM_MODEL}`")
    mode = st.selectbox(
        "執行架構模式（消融實驗對照）",
        ["full_agent", "llm_rag_validator", "llm_rag", "single_llm"],
        index=0,
    )
    st.file_uploader(
        "上傳純文字合約 (.txt)",
        type=["txt"],
        key="txt_uploader",
        on_change=on_upload_txt,
    )
    col_b1, col_b2 = st.columns(2)
    col_b1.button("載入問題租約", on_click=load_sample, args=(SAMPLE_FLAWED,))
    col_b2.button("載入合規範本", on_click=load_sample, args=(SAMPLE_CLEAN,))

# 直接綁定 key="contract_input"，移除 value 參數讓 callback 可即時刷新文字框
contract_text = st.text_area(
    "請貼上契約全文或由左側載入範例：",
    key="contract_input",
    height=220,
)

if st.button("開始執行契約檢查", type="primary"):
    if not contract_text.strip():
        st.warning("請先輸入或上傳合約內容。")
    else:
        try:
            with st.spinner("正在執行本地個資脫敏、RAG 法規檢索與 Generate-Validate-Repair 驗證..."):
                res = analyze_contract(contract_text, mode=mode)
                res["original_text"] = contract_text
                st.session_state["last_result"] = res
                st.session_state.pop("revised_result", None)
        except Exception as e:
            st.error(f"執行失敗，請檢查 .env 中的 OPENAI_API_KEY 或網路連線：{e}")
            st.stop()

# 渲染審查報告與「生成修正版合約」功能
if "last_result" in st.session_state:
    result = st.session_state["last_result"]
    review = result["review"]
    findings = review["findings"]

    # 1. 頂部統計儀表板
    obj_count = sum(
        1
        for f in findings
        if f["type"]
        in (
            "OBJECTIVE_MISSING_ITEM",
            "OBJECTIVE_RULE_VIOLATION",
            "PROHIBITED_CLAUSE",
            "TEXT_CONTRADICTION",
        )
    )
    risk_count = sum(1 for f in findings if f["type"] == "POSSIBLE_LEGAL_RISK")
    manual_count = sum(
        1
        for f in findings
        if f.get("requires_professional_review") or f.get("insufficient_evidence")
    )

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("契約完整度", f"{review['completeness_score']} / 10")
    c2.metric("確定性/禁止規則異常", obj_count)
    c3.metric("可能法律風險", risk_count)
    c4.metric("需人工/律師確認", manual_count)
    c5.metric("GVR 修復次數 / 耗時", f"{result['total_retries']} 次 / {result['latency_sec']}s")

    # 2. 本地個資遮蔽展示
    with st.expander(
        f"🔒 本地端個資脫敏保護（已遮蔽 {result['pii_masked_count']} 筆敏感資訊）", expanded=False
    ):
        st.json(result["pii_mapping"])
        st.text(result["masked_text"])

    # 3. 檢查結果明細
    st.subheader("📋 契約審查發現明細")
    if not findings:
        st.success("通過本系統目前已實作之機械規則與定型化契約基本檢核（仍建議簽約前自行核對細節）。")
    else:
        for f in findings:
            badge = (
                "🔴 客觀規則/禁止約定異常"
                if f["severity"] == "high"
                else "🟡 缺漏或潛在法律風險"
            )
            with st.expander(f"{badge}｜[{f['rule']}] {f['explanation']}", expanded=True):
                st.write(f"**問題分類**：`{f['type']}`")
                st.write(f"**相關條文原文**：{f['clause_text']}")
                src_id = f.get("source_id")
                if src_id and src_id in result["source_lookup"]:
                    src = result["source_lookup"][src_id]
                    st.write(
                        f"**官方依據**：`{src_id}` — {src['source_title']}（{src['authority']}，生效日：{src['effective_date']}）"
                    )
                    st.caption(f"條文摘錄：{src['text']}")
                else:
                    st.warning("本項無對應之檢索法規依據，已自動降級為「需人工確認」。")

    # 4. Bounded GVR 修復歷程與結構化 JSON
    with st.expander("🛠️ Generate-Validate-Repair 驗證日誌與結構化 JSON", expanded=False):
        if result["repair_logs"]:
            for log in result["repair_logs"]:
                st.write(f"- {log}")
        else:
            st.write("首次生成即通過所有 Schema 與確定性規則驗證（0 次修復）。")
        st.json(result["extracted_contract"])

    # 5. 生成符合內政部官方定型化契約格式之修正版合約
    st.divider()
    st.subheader("✨ 生成符合內政部官方格式之修正版合約")
    st.caption(
        "依據內政部《住宅租賃定型化契約應記載及不得記載事項（2025/04/18 修正版）》自動修訂異常條款、補齊應記載事項，並於本地還原當事人資訊。"
    )

    if st.button("產生官方標準格式修正版合約"):
        try:
            with st.spinner("正在套用內政部定型化契約範本生成修正版本，並執行規則複檢..."):
                rev_data = generate_revised_contract(result)
                st.session_state["revised_result"] = rev_data
                st.session_state["revised_contract_editor"] = rev_data["revised_contract_text"]
        except Exception as e:
            st.error(f"生成修正版合約失敗：{e}")

    if "revised_result" in st.session_state:
        rev = st.session_state["revised_result"]
        rem_count = len(rev["remaining_violations"])

        if rem_count == 0:
            st.success("✅ 修正版合約已通過 Python 確定性規則複檢（剩餘客觀違規數：0）")
        else:
            st.warning(f"⚠️ 修正版合約仍有 {rem_count} 項需人工確認或補填之欄位（例如原合約缺少必要資訊）。")

        if rev["revision_notes"]:
            with st.expander("📝 本次自動修訂明細與法規依據", expanded=True):
                for note in rev["revision_notes"]:
                    st.write(f"- {note}")

        if rev["unresolved_placeholders"]:
            with st.expander("📌 需由租賃雙方自行確認或補填之欄位", expanded=True):
                for item in rev["unresolved_placeholders"]:
                    st.write(f"- {item}")

        col_before, col_after = st.columns(2)
        with col_before:
            st.markdown("**修改前（原始輸入合約）**")
            st.text_area(
                "原始合約內容",
                value=result["original_text"],
                height=420,
                disabled=True,
                label_visibility="collapsed",
            )
        with col_after:
            st.markdown("**修改後（內政部定型化契約標準格式，可直接微調）**")
            edited_contract = st.text_area(
                "修正後合約內容",
                key="revised_contract_editor",
                height=420,
                label_visibility="collapsed",
            )

        st.download_button(
            label="📥 下載修正版合約 (.txt)",
            data=edited_contract,
            file_name="revised_residential_lease_contract.txt",
            mime="text/plain",
        )
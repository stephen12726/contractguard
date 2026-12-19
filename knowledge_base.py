import math
import re
from typing import List, Dict

OFFICIAL_LEGAL_CHUNKS: List[Dict[str, str]] = [
    {
        "source_id": "LAW_RENTAL_ART_07",
        "source_title": "租賃住宅市場發展及管理條例 第7條",
        "authority": "全國法規資料庫",
        "effective_date": "2023-02-08",
        "section": "押金上限規定",
        "text": "租賃住宅之押金，不得逾二個月之租金總額。已交付之押金超過前項限度者，承租人得以超過之部分抵付房租。",
        "url": "https://law.moj.gov.tw/LawClass/LawAll.aspx?pcode=D0060125",
    },
    {
        "source_id": "MOI_RENTAL_2025_REQ_01",
        "source_title": "住宅租賃定型化契約應記載及不得記載事項（應記載事項第1點）",
        "authority": "內政部",
        "effective_date": "2025-04-18",
        "section": "契約審閱期間",
        "text": "本契約於簽訂前，應提供承租人至少三日之契約審閱期間。不得約定承租人拋棄契約審閱期間。",
        "url": "https://pip.moi.gov.tw/Publicize/Info/G1020",
    },
    {
        "source_id": "MOI_RENTAL_2025_REQ_03",
        "source_title": "住宅租賃定型化契約應記載及不得記載事項（應記載事項第3點）",
        "authority": "內政部",
        "effective_date": "2025-04-18",
        "section": "租賃期間",
        "text": "契約應明確記載租賃起始日與終止日，租賃終止日不得早於或等於起始日。",
        "url": "https://pip.moi.gov.tw/Publicize/Info/G1020",
    },
    {
        "source_id": "MOI_RENTAL_2025_REQ_04",
        "source_title": "住宅租賃定型化契約應記載及不得記載事項（應記載事項第4點）",
        "authority": "內政部",
        "effective_date": "2025-04-18",
        "section": "租金約定及支付",
        "text": "契約應記載每月租金金額、繳納期限及支付方式，出租人於租賃期間不得藉任何理由要求調漲租金。",
        "url": "https://pip.moi.gov.tw/Publicize/Info/G1020",
    },
    {
        "source_id": "MOI_RENTAL_2025_REQ_08",
        "source_title": "住宅租賃定型化契約應記載及不得記載事項（應記載事項第8點）",
        "authority": "內政部",
        "effective_date": "2025-04-18",
        "section": "修繕責任",
        "text": "租賃住宅或附屬設備損壞時，除契約另有約定或可歸責於承租人之事由外，原則上由出租人負責修繕。",
        "url": "https://pip.moi.gov.tw/Publicize/Info/G1020",
    },
    {
        "source_id": "MOI_RENTAL_2025_REQ_11",
        "source_title": "住宅租賃定型化契約應記載及不得記載事項（應記載事項第11點）",
        "authority": "內政部",
        "effective_date": "2025-04-18",
        "section": "提前終止租約",
        "text": "契約應約定得否提前終止租約，以及提前通知期間與違約金上限（最高不得超過一個月租金）。",
        "url": "https://pip.moi.gov.tw/Publicize/Info/G1020",
    },
    {
        "source_id": "MOI_RENTAL_2025_PROHIB_01",
        "source_title": "住宅租賃定型化契約應記載及不得記載事項（不得記載事項第1點）",
        "authority": "內政部",
        "effective_date": "2025-04-18",
        "section": "不得拋棄審閱期",
        "text": "不得約定拋棄審閱期間。",
        "url": "https://pip.moi.gov.tw/Publicize/Info/G1020",
    },
    {
        "source_id": "MOI_RENTAL_2025_PROHIB_03",
        "source_title": "住宅租賃定型化契約應記載及不得記載事項（不得記載事項第3點）",
        "authority": "內政部",
        "effective_date": "2025-04-18",
        "section": "不得限制遷入戶籍",
        "text": "不得約定承租人不得遷入戶籍。",
        "url": "https://pip.moi.gov.tw/Publicize/Info/G1020",
    },
    {
        "source_id": "MOI_RENTAL_2025_PROHIB_04",
        "source_title": "住宅租賃定型化契約應記載及不得記載事項（不得記載事項第4點）",
        "authority": "內政部",
        "effective_date": "2025-04-18",
        "section": "不得轉嫁稅賦",
        "text": "不得約定應由出租人負擔之稅賦（如房屋稅、地價稅），若較出租前增加時，其增加部分由承租人負擔。",
        "url": "https://pip.moi.gov.tw/Publicize/Info/G1020",
    },
    {
        "source_id": "LAW_CPA_ART_17",
        "source_title": "消費者保護法 第17條",
        "authority": "全國法規資料庫",
        "effective_date": "2015-06-17",
        "section": "定型化契約記載事項效力",
        "text": "違反中央主管機關公告之定型化契約應記載或不得記載事項者，其定型化契約條款無效；應記載事項未記載於定型化契約者，仍構成契約之內容。",
        "url": "https://law.moj.gov.tw/LawClass/LawAll.aspx?PCode=J0170001",
    },
]


def _tokenize(text: str) -> List[str]:
    clean = re.sub(r"[^\w\u4e00-\u9fa5]", "", text.lower())
    cjk_bigrams = [clean[i : i + 2] for i in range(len(clean) - 1)]
    words = re.findall(r"[a-z0-9_]+", text.lower())
    return cjk_bigrams + words


def retrieve_legal_sources(query: str, top_k: int = 6) -> List[Dict[str, str]]:
    q_tokens = set(_tokenize(query))
    if not q_tokens:
        return OFFICIAL_LEGAL_CHUNKS[:top_k]

    scored = []
    for chunk in OFFICIAL_LEGAL_CHUNKS:
        doc_text = f"{chunk['section']} {chunk['text']} {chunk['source_title']}"
        d_tokens = _tokenize(doc_text)
        overlap = sum(1 for t in d_tokens if t in q_tokens)
        score = overlap / math.sqrt(len(d_tokens) + 1)
        scored.append((score, chunk))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [item[1] for item in scored[:top_k]]
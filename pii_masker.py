import re
from typing import Dict, Tuple


def mask_pii(text: str) -> Tuple[str, Dict[str, str]]:
    """本地端 Regex 個資偵測與脫敏，確保真實個資不會傳送至外部 OpenAI API"""
    mapping: Dict[str, str] = {}
    masked_text = text

    def _replace_pattern(pattern: str, prefix: str, src: str, flags: int = 0) -> str:
        counter = 1

        def repl(match: re.Match) -> str:
            nonlocal counter
            val = match.group(0)
            for k, v in mapping.items():
                if v == val:
                    return k
            token = f"[{prefix}_{counter:03d}]"
            mapping[token] = val
            counter += 1
            return token

        return re.sub(pattern, repl, src, flags=flags)

    # 1. 台灣身分證字號
    masked_text = _replace_pattern(r"\b[A-Z][12]\d{8}\b", "ID", masked_text)

    # 2. Email
    masked_text = _replace_pattern(
        r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+", "EMAIL", masked_text
    )

    # 3. 手機與市話
    masked_text = _replace_pattern(
        r"\b09\d{2}-?\d{3}-?\d{3}\b|\b0\d-\d{6,8}\b", "PHONE", masked_text
    )

    # 4. 出租人 / 承租人姓名
    def mask_party(match: re.Match) -> str:
        role = match.group(1)
        name = match.group(2).strip()
        if not name or name.startswith("[PERSON_"):
            return match.group(0)
        idx = sum(1 for k in mapping if k.startswith("[PERSON_")) + 1
        token = f"[PERSON_{idx:03d}]"
        mapping[token] = name
        return f"{role}：{token}"

    masked_text = re.sub(
        r"(出租人|承租人|立契約書人)[：:]\s*([^\s，,。；;\n（(]{2,5})",
        mask_party,
        masked_text,
    )

    # 5. 台灣地址
    masked_text = _replace_pattern(
        r"[\u4e00-\u9fa5]{2,3}[縣市][\u4e00-\u9fa5]{1,3}[鄉鎮市區][\u4e00-\u9fa50-9路街段巷弄號樓之\-]+",
        "ADDRESS",
        masked_text,
    )

    return masked_text, mapping


def unmask_pii(text: str, mapping: Dict[str, str]) -> str:
    """在本地端將佔位符還原為原始個資，確保真實個資全程未傳送至外部 API"""
    restored = text
    for token, original_val in mapping.items():
        restored = restored.replace(token, original_val)
    return restored
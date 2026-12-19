"""Nanjing University. No programmatic campus login or subscription downloads."""

from pathlib import Path
from urllib.parse import quote

from ..config import nju_home
from ..models import Paper
from ..sources import crossref, unpaywall


CARSI_URL = "https://lib.nju.edu.cn/info/1012/2764.htm"
VPN_URL = "https://itsc.nju.edu.cn/96/40/c21521a628288/pagem.htm"
RULES_URL = "https://lib.nju.edu.cn/info/1066/3113.htm"
BLOCKED_DOMAINS = ("nju.edu.cn", "carsi.edu.cn")


def imports_dir() -> Path:
    return nju_home() / "imports"


def lookup(paper: Paper, email: str) -> unpaywall.OAResult:
    """Do not mistake access granted by a campus IP for an open license."""
    oa = unpaywall.check_oa(paper.doi, email=email) if email else unpaywall.OAResult()
    if oa.is_oa and (oa.html_url or oa.pdf_url):
        paper.oa_evidence = "unpaywall"
        return oa
    try:
        record = crossref.check_oa(paper.doi)
    except RuntimeError:
        paper.access_issue = "oa_lookup_failed"
        return oa
    if record.is_oa:
        paper.oa_evidence = "crossref"
    else:
        paper.access_issue = "no_verified_open_access"
    return record if record.title or record.is_oa else oa


def handoff(paper: Paper) -> dict[str, str]:
    """Provide links for the reader. Never include tokens from submitted URLs."""
    if paper.full_text or paper.access_issue == "invalid_identifier" or paper.source == "arxiv":
        return {}
    intro = "请提供论文 DOI 以核对开放获取版本。" if not paper.doi else ""
    return {
        "article_url": "https://doi.org/" + quote(paper.doi, safe="/") if paper.doi else "",
        "carsi_url": CARSI_URL,
        "vpn_url": VPN_URL,
        "rules_url": RULES_URL,
        "instructions": intro + (
            "请本人通过南京大学 CARSI 机构登录或学校 VPN 访问，按许可手动获取单篇 PDF。"
            "可用 nju-import 在本机核对文件。请勿向 Agent 提供登录信息。"
        ),
    }


def describe(access: dict[str, str]) -> str:
    return "\n".join(filter(None, (
        access["instructions"], access["article_url"],
        f'CARSI 说明 {access["carsi_url"]}', f'VPN 说明 {access["vpn_url"]}',
        f'使用规定 {access["rules_url"]}',
    )))

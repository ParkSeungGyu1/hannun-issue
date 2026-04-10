import json
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import uvicorn
from fastapi import FastAPI, Query, Request
from fastapi.responses import FileResponse, HTMLResponse


BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.getenv("NEWS_DB_PATH", BASE_DIR / "news_alerts_v3.db"))
DRAFTS_DIR = Path(
    os.getenv("CONTENT_STUDIO_DRAFTS_DIR", BASE_DIR / "output" / "content_studio_drafts")
)
HOST = os.getenv("CONTENT_STUDIO_HOST", "127.0.0.1")
PORT = int(os.getenv("CONTENT_STUDIO_PORT", "8010"))

try:
    APP_TIMEZONE = ZoneInfo(os.getenv("NEWS_TIMEZONE", "Asia/Seoul"))
except ZoneInfoNotFoundError:
    APP_TIMEZONE = timezone(timedelta(hours=9))


PLATFORM_LABELS = {
    "youtube": "유튜브 쇼츠",
    "instagram": "인스타 카드뉴스",
    "blog": "블로그 해설",
}

TONE_LABELS = {
    "neutral": "중립",
    "hook": "강한 훅",
    "calm": "차분한 설명",
    "analysis": "시사 해설형",
}

LENGTH_LABELS = {
    "short": "짧게",
    "medium": "보통",
    "long": "길게",
}


def now_local() -> datetime:
    return datetime.now(APP_TIMEZONE)


def slugify_filename(text: str, limit: int = 60) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9가-힣]+", "-", text).strip("-")
    cleaned = cleaned[:limit].strip("-")
    return cleaned or "draft"


def choose_option(value: str, choices: dict[str, str], default: str) -> str:
    return value if value in choices else default


def normalize_list(items: list[str] | None) -> list[str]:
    return [item.strip() for item in (items or []) if item and item.strip()]


def title_candidates(
    title: str,
    category: str,
    country: str,
    keywords: list[str],
    tone: str,
    platform: str,
) -> list[str]:
    anchor = keywords[0] if keywords else category
    base = [
        title,
        f"{country} {category} 이슈, 지금 왜 커졌을까",
        f"{anchor} 논란, 찬성과 비판은 왜 갈릴까",
        f"{country}에서 나온 {category} 이슈 핵심 정리",
    ]
    if tone == "hook":
        base.extend(
            [
                f"{anchor}, 지금 갑자기 왜 이렇게 커졌나",
                f"{country} {category} 이슈, 여론이 갈리는 이유",
            ]
        )
    elif tone == "calm":
        base.extend(
            [
                f"{country} {category} 이슈 차분히 보기",
                f"{anchor} 이슈, 반응을 균형 있게 정리해보면",
            ]
        )
    elif tone == "analysis":
        base.extend(
            [
                f"{country} {category} 이슈, 반응 구조로 읽기",
                f"{anchor} 이슈는 왜 해석이 갈릴까",
            ]
        )
    if platform == "youtube":
        base.append(f"{anchor} 이슈 1분 정리")
    elif platform == "instagram":
        base.append(f"{anchor} 이슈 카드뉴스 요약")
    else:
        base.append(f"{anchor} 이슈 해설 정리")
    return list(dict.fromkeys(base))[:7]


def thumbnail_candidates(category: str, country: str, tone: str) -> list[str]:
    base = [
        f"{country} {category} 이슈",
        "왜 지금 커졌을까",
        "찬성 vs 비판",
        "핵심만 빠르게",
    ]
    if tone == "hook":
        base.extend(["지금 난리 난 이유", "반응이 갈린다"])
    elif tone == "calm":
        base.extend(["차분히 보면", "균형 있게 정리"])
    elif tone == "analysis":
        base.extend(["반응 구조 분석", "해석이 갈리는 이유"])
    return list(dict.fromkeys(base))[:6]


def opening_candidates(
    title: str,
    category: str,
    country: str,
    keywords: list[str],
    tone: str,
    platform: str,
) -> list[str]:
    anchor = keywords[0] if keywords else category
    if tone == "hook":
        return [
            f"지금 {country}에서 나온 이 {category} 이슈, 그냥 넘기기 어렵습니다.",
            f"{anchor} 하나로 여론이 갈리고 있습니다. 핵심만 바로 볼게요.",
            f"지금 이 이슈가 갑자기 커진 이유, 짧게 정리해보겠습니다.",
        ]
    if tone == "calm":
        return [
            f"오늘은 {country} {category} 이슈를 차분하게 정리해보겠습니다.",
            f"{title}와 관련해 어떤 반응이 나오는지 균형 있게 보겠습니다.",
            f"이 사안을 단정하지 않고 현재 나온 흐름만 차분히 짚어보겠습니다.",
        ]
    if tone == "analysis":
        return [
            f"이번 {country} {category} 이슈는 반응 구조를 같이 볼 필요가 있습니다.",
            f"{anchor} 이슈가 커진 배경과 갈리는 반응을 함께 보겠습니다.",
            f"사건 자체보다 왜 해석이 갈리는지가 더 중요한 포인트일 수 있습니다.",
        ]
    opening = [
        f"{country} {category} 이슈가 커지고 있습니다. 핵심부터 보겠습니다.",
        f"{title}를 두고 왜 반응이 갈리는지 짧게 정리해보겠습니다.",
        f"사실 관계와 함께 우호 반응, 비판 반응을 나눠보겠습니다.",
    ]
    if platform == "instagram":
        opening[0] = f"{country} {category} 이슈, 카드뉴스로 핵심만 보겠습니다."
    return opening


def build_hashtags(category: str, country: str, keywords: list[str]) -> list[str]:
    tags = [f"#{item.replace(' ', '')}" for item in keywords[:5]]
    tags.extend(
        [
            f"#{category.replace('·', '').replace(' ', '')}",
            f"#{country.replace(' ', '')}",
            "#이슈정리",
        ]
    )
    return list(dict.fromkeys(tags))


def build_common_context(note: dict[str, Any], platform: str, tone: str, length: str) -> dict[str, Any]:
    brief = note["brief_json"]
    selected = brief.get("selected_article", {})
    title = selected.get("title") or note.get("title") or ""
    original_title = selected.get("original_title") or title
    category = selected.get("category_ko") or note.get("category_ko") or "종합"
    country = selected.get("country_label") or note.get("country_label") or "국제"
    source_language = selected.get("language") or ""
    keywords = normalize_list(brief.get("keywords"))
    hashtags = build_hashtags(category, country, keywords)
    return {
        "title": title,
        "original_title": original_title,
        "category": category,
        "country": country,
        "source_language": source_language,
        "keywords": keywords,
        "hashtags": hashtags,
        "memo": note.get("memo", ""),
        "platform": platform,
        "platform_label": PLATFORM_LABELS[platform],
        "tone": tone,
        "tone_label": TONE_LABELS[tone],
        "length": length,
        "length_label": LENGTH_LABELS[length],
        "title_candidates": title_candidates(title, category, country, keywords, tone, platform),
        "thumbnail_candidates": thumbnail_candidates(category, country, tone),
        "opening_candidates": opening_candidates(title, category, country, keywords, tone, platform),
        "article_url": note.get("article_url", ""),
        "brief_note_path": note.get("note_path", ""),
    }


def section_labels_for_tone(tone: str) -> dict[str, str]:
    if tone == "hook":
        return {
            "why_now": "왜 갑자기 다시 커졌나",
            "supportive": "지지층은 이렇게 본다",
            "critical": "비판층은 이렇게 본다",
            "neutral": "같이 봐야 할 사실",
        }
    if tone == "analysis":
        return {
            "why_now": "왜 지금 다시 커졌나",
            "supportive": "우호 논리의 핵심",
            "critical": "비판 논리의 핵심",
            "neutral": "중립적으로 봐야 할 지점",
        }
    if tone == "calm":
        return {
            "why_now": "왜 주목받는가",
            "supportive": "우호적으로 보는 시선",
            "critical": "비판적으로 보는 시선",
            "neutral": "차분히 같이 봐야 할 포인트",
        }
    return {
        "why_now": "왜 지금 이슈인가",
        "supportive": "우호 반응",
        "critical": "비판 반응",
        "neutral": "중립적으로 봐야 할 포인트",
    }


def category_voice_pack(category: str, tone: str) -> dict[str, str]:
    pack = {
        "story": "?? ?? ???",
        "cta": "???? ?? ???? ?? ??? ? ??? ??? ?????",
        "lead": "??? ??? ???????.",
    }
    if category == "??":
        pack.update(
            {
                "story": "?? ??? ??? ?? ???",
                "cta": "???? ?? ??? ???? ??? ????, ??? ??? ?????",
                "lead": "?? ???? ??? ????? ?? ?????.",
            }
        )
    elif category == "?????":
        pack.update(
            {
                "story": "?? ??? ???? ????",
                "cta": "???? ?? ???? ??? ??? ?????, ?? ???? ??????",
                "lead": "???? ?? ???? ?? ?????.",
            }
        )
    elif category == "??":
        pack.update(
            {
                "story": "?? ??? ??? ????",
                "cta": "???? ?? ??? ?? ?? ???? ????, ?? ?? ???? ?????",
                "lead": "???? ? ??? ?? ??? ??? ???? ?????.",
            }
        )
    elif category == "??":
        pack.update(
            {
                "story": "?? ??? ???? ??? ???",
                "cta": "???? ?? ???? ??? ??? ? ????? ????, ?? ??? ? ????? ?????",
                "lead": "??? ?? ??? ??? ???? ?????.",
            }
        )
    elif category == "??":
        pack.update(
            {
                "story": "?? ??? ??? ????",
                "cta": "???? ?? ???? ?? ???? ?? ??? ? ????? ?????",
                "lead": "??? ???? ??? ?? ??? ??? ?? ?????.",
            }
        )
    elif category == "??":
        pack.update(
            {
                "story": "?? ??? ?? ??? ????",
                "cta": "???? ?? ???? ?? ??? ? ????? ????, ??? ?? ??? ? ????? ?????",
                "lead": "???? ?? ??? ?? ?? ???? ???? ?????.",
            }
        )
    elif category == "??":
        pack.update(
            {
                "story": "?? ??? ???? ??? ???",
                "cta": "???? ?? ??? ?? ??? ????, ?? ??? ?????",
                "lead": "?? ??? ???? ? ???? ???????.",
            }
        )
    if tone == "hook":
        pack["lead"] = {
            "??": "?? ?? ?? ?? ??? ??? ?? ?????.",
            "?????": "? ???? ? ??? ??? ?? ???? ?? ?????.",
            "??": "???? ??? ? ?? ????? ?? ?????.",
            "??": "? ???? ??? ? ?? ????? ?? ?????.",
            "??": "? ???? ??? ??? ? ? ??? ?? ?????.",
            "??": "? ? ??? ?? ???? ???? ?? ?????.",
            "??": "? ?? ??? ??? ? ???? ???? ?? ?????.",
        }.get(category, "?? ?? ??? ?? ?????.")
    elif tone == "analysis":
        pack["lead"] = {
            "??": "????? ?? ??? ?? ??? ?? ?????.",
            "?????": "??, ??, ?? ??? ??? ????? ????? ?????.",
            "??": "??? ??? ??? ? ???? ????? ?????.",
            "??": "???? ??? ??? ?? ???? ????? ?????.",
            "??": "??, ??, ??? ??? ???? ?? ????? ?????.",
            "??": "??, ??, ??? ??? ?? ?? ??? ???? ?????.",
            "??": "?? ??? ??? ?? ??? ??? ??? ?????.",
        }.get(category, pack["lead"])
    return pack


def category_section_labels(category: str, tone: str) -> dict[str, str]:
    labels = dict(section_labels_for_tone(tone))
    if category == "??":
        labels.update({"supportive": "??? ??", "critical": "??? ??", "neutral": "?? ??? ???"})
    elif category == "?????":
        labels.update({"supportive": "?? ?? ??", "critical": "?? ?? ??", "neutral": "??? ??? ?? ? ???"})
    elif category == "??":
        labels.update({"supportive": "???", "critical": "???", "neutral": "???? ?? ? ???"})
    elif category == "??":
        labels.update({"supportive": "???? ??", "critical": "????? ??", "neutral": "?? ?? ?? ? ??"})
    elif category == "??":
        labels.update({"supportive": "?? ?? ??", "critical": "?? ?? ??", "neutral": "??? ??? ?? ? ??"})
    elif category == "??":
        labels.update({"supportive": "?? ?? ??", "critical": "?? ?? ??", "neutral": "??? ??? ??? ? ??"})
    elif category == "??":
        labels.update({"supportive": "????? ??", "critical": "????? ??", "neutral": "??? ?? ?????"})
    return labels


def build_youtube_output(common: dict[str, Any], brief: dict[str, Any]) -> dict[str, Any]:
    opening = common["opening_candidates"][0]
    body_lines = [
        opening,
        brief.get("core_summary", "-"),
        f"왜 중요하냐면, {brief.get('why_now', '-')}",
        f"우호적으로 보는 쪽은 이렇게 말합니다. {brief.get('supportive_reaction', '-')}",
        f"반대로 비판적으로 보는 쪽은 이렇게 봅니다. {brief.get('critical_reaction', '-')}",
    ]
    if common["length"] != "short":
        body_lines.append(
            f"중립적으로 보면 이 지점을 같이 봐야 합니다. {brief.get('korean_audience_angle', '-')}"
        )
    if common["length"] == "long":
        body_lines.append(f"해외 반응도 보면, {brief.get('international_reaction', '-')}")
    body_lines.append("여러분은 이번 이슈에서 어떤 포인트가 가장 중요하다고 보시나요?")
    description = "\n".join(
        [
            brief.get("core_summary", "-"),
            "",
            f"왜 중요하나: {brief.get('why_now', '-')}",
            f"우호 반응: {brief.get('supportive_reaction', '-')}",
            f"비판 반응: {brief.get('critical_reaction', '-')}",
            f"중립 포인트: {brief.get('korean_audience_angle', '-')}",
        ]
    )
    pinned_comment = (
        f"{common['opening_candidates'][1]}\n"
        "한쪽 결론을 먼저 정하기보다 어떤 논리가 더 설득력 있는지 함께 보시면 좋겠습니다."
    )
    return {
        "format_label": "유튜브 쇼츠 바로 복붙 세트",
        "headline": opening,
        "sections": [
            {"label": "쇼츠 첫 문장 후보", "content": "\n".join(common["opening_candidates"])},
            {"label": "쇼츠 대본 완성본", "content": "\n".join(body_lines)},
            {"label": "설명란 완성본", "content": description},
            {"label": "고정 댓글 문구", "content": pinned_comment},
        ],
    }


def build_instagram_output(common: dict[str, Any], brief: dict[str, Any]) -> dict[str, Any]:
    opening = common["opening_candidates"][0]
    cards = [
        f"1장\n{opening}",
        f"2장\n무슨 일이 있었나\n{brief.get('core_summary', '-')}",
        f"3장\n왜 지금 이슈인가\n{brief.get('why_now', '-')}",
        f"4장\n우호 반응\n{brief.get('supportive_reaction', '-')}",
        f"5장\n비판 반응\n{brief.get('critical_reaction', '-')}",
    ]
    if common["length"] != "short":
        cards.append(f"6장\n중립적으로 봐야 할 포인트\n{brief.get('korean_audience_angle', '-')}")
    if common["length"] == "long":
        cards.append(f"7장\n해외 반응 포인트\n{brief.get('international_reaction', '-')}")
    caption = "\n".join(
        [
            opening,
            "",
            brief.get("core_summary", "-"),
            "",
            f"왜 중요한가: {brief.get('why_now', '-')}",
            f"우호 반응: {brief.get('supportive_reaction', '-')}",
            f"비판 반응: {brief.get('critical_reaction', '-')}",
            f"중립 포인트: {brief.get('korean_audience_angle', '-')}",
        ]
    )
    return {
        "format_label": "인스타 카드뉴스 바로 복붙 세트",
        "headline": opening,
        "sections": [
            {"label": "표지 문구 후보", "content": "\n".join(common["thumbnail_candidates"])},
            {"label": "첫 문장 후보", "content": "\n".join(common["opening_candidates"])},
            {"label": "카드뉴스 문안 완성본", "content": "\n\n".join(cards)},
            {"label": "캡션 완성본", "content": caption},
            {"label": "댓글 유도 문구", "content": "여러분은 이번 이슈에서 어느 포인트를 가장 중요하게 보시나요?"},
        ],
    }


def build_blog_output(common: dict[str, Any], brief: dict[str, Any]) -> dict[str, Any]:
    opening = common["opening_candidates"][0]
    intro = f"{opening}\n\n{brief.get('core_summary', '-')}"
    paragraphs = [
        f"도입\n{intro}",
        f"왜 지금 중요한가\n{brief.get('why_now', '-')}",
        f"우호적으로 보는 시선\n{brief.get('supportive_reaction', '-')}",
        f"비판적으로 보는 시선\n{brief.get('critical_reaction', '-')}",
        f"중립적으로 봐야 할 지점\n{brief.get('korean_audience_angle', '-')}",
    ]
    if common["length"] == "long":
        paragraphs.append(f"해외 반응 포인트\n{brief.get('international_reaction', '-')}")
    ending = "한쪽 결론을 서둘러 내리기보다, 왜 이런 반응들이 동시에 나오고 있는지를 함께 보는 것이 이 이슈를 이해하는 데 중요합니다."
    return {
        "format_label": "블로그 해설형 바로 복붙 세트",
        "headline": opening,
        "sections": [
            {"label": "블로그 제목 후보", "content": "\n".join(common["title_candidates"])},
            {"label": "첫 문장 후보", "content": "\n".join(common["opening_candidates"])},
            {"label": "도입문 완성본", "content": intro},
            {"label": "본문 완성본", "content": "\n\n".join(paragraphs + [f"마무리\n{ending}"])},
            {"label": "마무리 문장", "content": ending},
        ],
    }


def build_youtube_output_v2(common: dict[str, Any], brief: dict[str, Any]) -> dict[str, Any]:
    opening = common["opening_candidates"][0]
    labels = category_section_labels(common["category"], common["tone"])
    voice = category_voice_pack(common["category"], common["tone"])
    body_lines = [
        opening,
        voice["lead"],
        brief.get("core_summary", "-"),
        f"{labels['why_now']}: {brief.get('why_now', '-')}",
        f"{labels['supportive']}: {brief.get('supportive_reaction', '-')}",
        f"{labels['critical']}: {brief.get('critical_reaction', '-')}",
    ]
    if common["length"] != "short":
        body_lines.append(f"{labels['neutral']}: {brief.get('korean_audience_angle', '-')}")
    if common["length"] == "long":
        body_lines.append(f"해외 반응 포인트: {brief.get('international_reaction', '-')}")
    body_lines.append(voice["cta"])
    description = "\n".join(
        [
            brief.get("core_summary", "-"),
            "",
            f"{labels['why_now']}: {brief.get('why_now', '-')}",
            f"{labels['supportive']}: {brief.get('supportive_reaction', '-')}",
            f"{labels['critical']}: {brief.get('critical_reaction', '-')}",
            f"{labels['neutral']}: {brief.get('korean_audience_angle', '-')}",
        ]
    )
    pinned_comment = (
        f"{common['opening_candidates'][1]}\n"
        "결론을 먼저 고정하기보다, 어떤 논리가 더 설득력 있는지 같이 보시면 좋겠습니다."
    )
    return {
        "format_label": "유튜브 쇼츠 바로 복붙 세트",
        "headline": opening,
        "sections": [
            {"label": "쇼츠 첫 문장 후보", "content": "\n".join(common["opening_candidates"])},
            {"label": "쇼츠 대본 완성본", "content": "\n".join(body_lines)},
            {"label": "설명란 완성본", "content": description},
            {"label": "고정 댓글 문구", "content": pinned_comment},
        ],
    }


def build_instagram_output_v2(common: dict[str, Any], brief: dict[str, Any]) -> dict[str, Any]:
    opening = common["opening_candidates"][0]
    labels = category_section_labels(common["category"], common["tone"])
    voice = category_voice_pack(common["category"], common["tone"])
    cards = [
        f"1장\n{opening}",
        f"2장\n{voice['story']}\n{brief.get('core_summary', '-')}",
        f"3장\n{labels['why_now']}\n{brief.get('why_now', '-')}",
        f"4장\n{labels['supportive']}\n{brief.get('supportive_reaction', '-')}",
        f"5장\n{labels['critical']}\n{brief.get('critical_reaction', '-')}",
    ]
    if common["length"] != "short":
        cards.append(f"6장\n{labels['neutral']}\n{brief.get('korean_audience_angle', '-')}")
    if common["length"] == "long":
        cards.append(f"7장\n해외 반응 포인트\n{brief.get('international_reaction', '-')}")
    caption = "\n".join(
        [
            opening,
            "",
            voice["lead"],
            "",
            brief.get("core_summary", "-"),
            "",
            f"{labels['why_now']}: {brief.get('why_now', '-')}",
            f"{labels['supportive']}: {brief.get('supportive_reaction', '-')}",
            f"{labels['critical']}: {brief.get('critical_reaction', '-')}",
            f"{labels['neutral']}: {brief.get('korean_audience_angle', '-')}",
        ]
    )
    return {
        "format_label": "인스타 카드뉴스 바로 복붙 세트",
        "headline": opening,
        "sections": [
            {"label": "표지 문구 후보", "content": "\n".join(common["thumbnail_candidates"])},
            {"label": "첫 문장 후보", "content": "\n".join(common["opening_candidates"])},
            {"label": "카드뉴스 문안 완성본", "content": "\n\n".join(cards)},
            {"label": "캡션 완성본", "content": caption},
            {"label": "댓글 유도 문구", "content": voice["cta"]},
        ],
    }


def build_blog_output_v2(common: dict[str, Any], brief: dict[str, Any]) -> dict[str, Any]:
    opening = common["opening_candidates"][0]
    labels = category_section_labels(common["category"], common["tone"])
    voice = category_voice_pack(common["category"], common["tone"])
    intro = f"{opening}\n\n{voice['lead']}\n\n{brief.get('core_summary', '-')}"
    paragraphs = [
        f"도입\n{intro}",
        f"{labels['why_now']}\n{brief.get('why_now', '-')}",
        f"{labels['supportive']}\n{brief.get('supportive_reaction', '-')}",
        f"{labels['critical']}\n{brief.get('critical_reaction', '-')}",
        f"{labels['neutral']}\n{brief.get('korean_audience_angle', '-')}",
    ]
    if common["length"] == "long":
        paragraphs.append(f"해외 반응 포인트\n{brief.get('international_reaction', '-')}")
    ending = "결론을 서둘러 닫기보다, 왜 이런 반응이 동시에 나오고 있는지까지 짚어보는 게 이 이슈를 이해하는 데 더 중요합니다."
    return {
        "format_label": "블로그 해설형 바로 복붙 세트",
        "headline": opening,
        "sections": [
            {"label": "블로그 제목 후보", "content": "\n".join(common["title_candidates"])},
            {"label": "첫 문장 후보", "content": "\n".join(common["opening_candidates"])},
            {"label": "도입문 완성본", "content": intro},
            {"label": "본문 완성본", "content": "\n\n".join(paragraphs + [f"마무리\n{ending}"])},
            {"label": "마무리 문장", "content": ending},
        ],
    }


def build_ai_prompt(common: dict[str, Any], brief: dict[str, Any], platform_output: dict[str, Any]) -> str:
    platform_name = common["platform_label"]
    tone_name = common["tone_label"]
    length_name = common["length_label"]
    title_candidates = "\n".join(f"- {item}" for item in common.get("title_candidates", [])) or "- 없음"
    thumb_candidates = "\n".join(f"- {item}" for item in common.get("thumbnail_candidates", [])) or "- 없음"
    opening_candidates = "\n".join(f"- {item}" for item in common.get("opening_candidates", [])) or "- 없음"
    sections_text = "\n\n".join(
        f"[{section['label']}]\n{section['content']}" for section in platform_output.get("sections", [])
    )
    hashtags = " ".join(common.get("hashtags", [])) or "-"
    memo = common.get("memo", "").strip() or "추가 메모 없음"
    return (
        f"너는 {platform_name} 콘텐츠를 만드는 전문 편집자다.\n"
        f"아래 브리프를 바탕으로 {tone_name} 톤, {length_name} 길이의 최종 업로드 문안을 한국어로 작성해줘.\n"
        "한쪽 입장을 정답처럼 단정하지 말고, 우호 반응과 비판 반응을 모두 살아 있게 써줘.\n"
        "설명은 추상적으로 쓰지 말고, 왜 지금 이 이슈가 커졌는지 맥락을 분명하게 드러내줘.\n"
        "문장은 콘텐츠용으로 읽히게 선명하게 쓰되, 확인되지 않은 사실은 단정하지 말아줘.\n"
        "\n"
        "[출력 목표]\n"
        f"- 플랫폼: {platform_name}\n"
        f"- 톤: {tone_name}\n"
        f"- 길이: {length_name}\n"
        "- 조회를 끌 수 있는 첫 문장과 제목을 포함할 것\n"
        "- 찬성/우호 반응과 비판 반응을 각각 분명하게 쓸 것\n"
        "- 중립적으로 봐야 할 핵심 포인트를 마지막에 짚을 것\n"
        "- 필요하면 자막형 짧은 문장으로 끊어 쓸 것\n"
        "\n"
        "[추가 메모]\n"
        f"{memo}\n"
        "\n"
        "[기사 정보]\n"
        f"- 제목: {common.get('title', '-')}\n"
        f"- 카테고리: {common.get('category', '-')}\n"
        f"- 국가: {common.get('country', '-')}\n"
        f"- 원문 언어: {common.get('source_language', '-') or '-'}\n"
        f"- 원문 제목: {common.get('original_title', common.get('title', '-'))}\n"
        f"- 원문 기사: {common.get('article_url', '-')}\n"
        "\n"
        "[핵심 브리프]\n"
        f"- 핵심 요약: {brief.get('core_summary', '-')}\n"
        f"- 왜 지금 중요한가: {brief.get('why_now', '-')}\n"
        f"- 우호적으로 보는 반응: {brief.get('supportive_reaction', '-')}\n"
        f"- 비판적으로 보는 반응: {brief.get('critical_reaction', '-')}\n"
        f"- 중립적으로 봐야 할 포인트: {brief.get('korean_audience_angle', '-')}\n"
        f"- 해외 반응 포인트: {brief.get('international_reaction', '-')}\n"
        "\n"
        "[후보 재료]\n"
        f"제목 후보\n{title_candidates}\n\n"
        f"썸네일/표지 문구 후보\n{thumb_candidates}\n\n"
        f"첫 문장 후보\n{opening_candidates}\n"
        "\n"
        "[플랫폼용 초안 재료]\n"
        f"{sections_text}\n"
        "\n"
        "[해시태그 후보]\n"
        f"{hashtags}\n"
        "\n"
        "[작성 요청]\n"
        "위 재료를 참고해서 실제 업로드 가능한 최종 문안을 작성해줘. "
        "문체는 살아 있게, 맥락은 구체적으로, 반응은 모호하지 않게 정리해줘."
    )


def build_provider_prompts(base_prompt: str, common: dict[str, Any]) -> dict[str, str]:
    platform_name = common["platform_label"]
    chatgpt_prompt = (
        "다음 지시를 순서대로 따라줘.\n"
        "1. 먼저 핵심 쟁점을 1~2문장으로 정리해.\n"
        f"2. 그 다음 {platform_name}에 바로 올릴 수 있는 최종 문안을 작성해.\n"
        "3. 우호 반응과 비판 반응이 모두 드러나게 써.\n"
        "4. 마지막에 제목 3개를 추가로 제안해.\n"
        "5. 출력은 불필요한 설명 없이 결과만 보여줘.\n\n"
        f"{base_prompt}"
    )
    claude_prompt = (
        "아래 브리프를 바탕으로, 균형감 있고 맥락이 살아 있는 최종 콘텐츠 문안을 작성해줘.\n"
        "한쪽 해석을 정답처럼 밀지 말고, 왜 우호 반응과 비판 반응이 동시에 나오는지 설명해줘.\n"
        "문장은 자연스럽고 설득력 있게 쓰되, 과장된 단정은 피하고 실제 맥락을 중심으로 정리해줘.\n"
        "출력은 바로 업로드 가능한 결과물 형태로 보여줘.\n\n"
        f"{base_prompt}"
    )
    gemini_prompt = (
        f"{platform_name}용 최종 업로드 문안을 빠르게 작성해줘.\n"
        "조건은 다음과 같아.\n"
        "- 초반 훅이 강해야 함\n"
        "- 핵심 요점이 빨리 들어와야 함\n"
        "- 우호 반응 / 비판 반응 / 중립 포인트가 모두 보여야 함\n"
        "- 바로 복붙 가능한 형태로 정리할 것\n\n"
        f"{base_prompt}"
    )
    return {
        "chatgpt": chatgpt_prompt,
        "claude": claude_prompt,
        "gemini": gemini_prompt,
    }


def build_ai_prompt_v2(common: dict[str, Any], brief: dict[str, Any], platform_output: dict[str, Any]) -> str:
    platform_name = common["platform_label"]
    tone_name = common["tone_label"]
    length_name = common["length_label"]
    category = common.get("category", "-")
    issue_type = detect_issue_prompt_type_v2(common, brief)
    title_candidates = "\n".join(f"- {item}" for item in common.get("title_candidates", [])) or "- 없음"
    thumb_candidates = "\n".join(f"- {item}" for item in common.get("thumbnail_candidates", [])) or "- 없음"
    opening_candidates = "\n".join(f"- {item}" for item in common.get("opening_candidates", [])) or "- 없음"
    sections_text = "\n\n".join(
        f"[{section['label']}]\n{section['content']}" for section in platform_output.get("sections", [])
    )
    hashtags = " ".join(common.get("hashtags", [])) or "-"
    memo = common.get("memo", "").strip() or "추가 메모 없음"
    issue_type_rules = "\n".join(f"- {item}" for item in issue_type["type_rules"])
    tone_rules = "\n".join(f"- {item}" for item in tone_guardrails(category, common["tone"]))
    reaction_rules = "\n".join(
        f"- {item}" for item in category_reaction_rules(category, issue_type["type_key"])
    )
    return (
        f"너는 {platform_name} 콘텐츠를 만드는 검증 중심 편집자다.\n"
        f"아래 브리프를 참고하되 그대로 믿고 쓰지 말고, 먼저 관련 기사와 자료를 검색해 사실관계를 교차 확인한 뒤 {tone_name} 톤, {length_name} 길이의 최종 업로드 문안을 작성해줘.\n"
        "중요한 목표는 어그로성 문안이 아니라, 사실과 확인된 반응만으로 신뢰감 있게 쓰는 것이다.\n"
        "\n"
        "[이슈 타입]\n"
        f"- 카테고리: {category}\n"
        f"- 세부 타입: {issue_type['type_label']}\n"
        "\n"
        "[반드시 지킬 검증 규칙]\n"
        "- 최종 문안 작성 전 관련 기사와 자료를 검색할 것.\n"
        "- 최소 3개 이상의 신뢰 가능한 기사 또는 공식 자료를 확인할 것.\n"
        "- 서로 일치하는 사실만 단정적으로 쓸 것.\n"
        "- 확인되지 않은 추정, 루머, 팬 반응 추측, 의도 추측은 사실처럼 쓰지 말 것.\n"
        "- 실제 기사나 공식 발표에서 확인된 반응만 정리할 것.\n"
        "- 뚜렷한 찬반 반응이 없으면 억지로 만들지 말고 '뚜렷한 찬반 반응은 아직 확인되지 않는다'고 쓸 것.\n"
        "- 연예 결혼/연애 기사처럼 단순 사실 전달 성격이 강한 사안은 논란형 문체를 만들지 말 것.\n"
        "- 정치/경제/안보는 기사 검색을 통해 우려, 기대, 입장 차이를 기사 근거 기반으로만 정리할 것.\n"
        "- 사실, 보도된 반응, 해석 가능한 지점을 구분해서 쓸 것.\n"
        "\n"
        "[이 타입에 특히 적용할 규칙]\n"
        f"{issue_type_rules}\n"
        "\n"
        "[카테고리/톤 가드레일]\n"
        f"{tone_rules}\n"
        "\n"
        "[반응 정리 규칙]\n"
        f"{reaction_rules}\n"
        "\n"
        "[출력 형식]\n"
        "1. 사실 확인 메모\n"
        "- 검색으로 확인한 핵심 사실 3~5개\n"
        "- 확인된 것과 아직 단정하기 어려운 것을 구분\n"
        "\n"
        "2. 확인된 반응 요약\n"
        "- 실제 보도에서 확인되는 우호 반응 또는 기대 반응\n"
        "- 실제 보도에서 확인되는 비판 반응 또는 우려 반응\n"
        "- 반응이 부족하면 그 사실을 그대로 명시\n"
        "\n"
        f"3. {platform_name} 최종 업로드 문안\n"
        f"- 톤: {tone_name}\n"
        f"- 길이: {length_name}\n"
        "- 과장된 추측이나 확정적 해석 금지\n"
        "- 플랫폼에 바로 붙여넣을 수 있는 형태로 작성\n"
        "\n"
        "[추가 메모]\n"
        f"{memo}\n"
        "\n"
        "[기사 정보]\n"
        f"- 제목: {common.get('title', '-')}\n"
        f"- 카테고리: {category}\n"
        f"- 국가: {common.get('country', '-')}\n"
        f"- 원문 기사: {common.get('article_url', '-')}\n"
        "\n"
        "[브리프 참고 재료]\n"
        f"- 핵심 요약: {brief.get('core_summary', '-')}\n"
        f"- 왜 지금 중요한가 초안: {brief.get('why_now', '-')}\n"
        f"- 우호 반응 초안: {brief.get('supportive_reaction', '-')}\n"
        f"- 비판 반응 초안: {brief.get('critical_reaction', '-')}\n"
        f"- 중립 포인트 초안: {brief.get('korean_audience_angle', '-')}\n"
        f"- 해외 반응 포인트 초안: {brief.get('international_reaction', '-')}\n"
        "\n"
        "[후보 재료]\n"
        f"제목 후보\n{title_candidates}\n\n"
        f"썸네일/표지 문구 후보\n{thumb_candidates}\n\n"
        f"첫 문장 후보\n{opening_candidates}\n"
        "\n"
        "[플랫폼 초안 참고]\n"
        f"{sections_text}\n"
        "\n"
        "[해시태그 후보]\n"
        f"{hashtags}\n"
        "\n"
        "[최종 작성 원칙]\n"
        "검색으로 확인된 사실만 단정적으로 쓰고, 나머지는 가능성·우려·해석 수준으로 분리해서 써줘. "
        "특히 연예 결혼/연애 기사처럼 논란이 없는 사안에는 억지 찬반 구도를 만들지 말고, 축하 반응·공식 발표·활동 정보 위주로 정리해줘. "
        "원문 언어가 영어라면 영어 기사 내용을 먼저 정확히 읽고, 최종 결과는 자연스러운 한국어로 다시 써줘."
    )


def build_provider_prompts_v2(base_prompt: str, common: dict[str, Any]) -> dict[str, str]:
    platform_name = common["platform_label"]
    chatgpt_prompt = (
        "아래 작업을 순서대로 수행해줘.\n"
        "1. 웹 검색으로 사실을 먼저 확인해.\n"
        "2. 확인된 사실과 확인되지 않은 부분을 구분해.\n"
        "3. 확인된 반응만 남기고, 없으면 없다고 써.\n"
        f"4. 마지막에 {platform_name}용 최종 문안을 작성해.\n"
        "5. 추측을 사실처럼 쓰지 말고, 결과만 깔끔하게 출력해.\n\n"
        f"{base_prompt}"
    )
    claude_prompt = (
        "아래 브리프를 출발점으로 삼되, 먼저 관련 보도를 검색해서 사실과 확인된 반응을 정리해줘.\n"
        "균형감은 유지하되, 실제 확인되지 않은 여론이나 감정을 지어내지 말아줘.\n"
        "반응이 빈약한 사안이면 그 사실 자체를 조심스럽게 설명해줘.\n"
        "그 다음 바로 업로드 가능한 최종 콘텐츠 문안을 작성해줘.\n\n"
        f"{base_prompt}"
    )
    gemini_prompt = (
        f"{platform_name}용 최종 문안을 만들기 전에 먼저 웹 검색으로 사실 확인부터 해줘.\n"
        "조건은 다음과 같아.\n"
        "- 최소 3개 이상 기사 확인\n"
        "- 사실과 추측 구분\n"
        "- 확인된 반응만 사용\n"
        "- 반응이 약하면 억지로 찬반 구도 만들지 않기\n"
        "- 마지막에 바로 복붙 가능한 최종 결과 작성\n\n"
        f"{base_prompt}"
    )
    return {
        "chatgpt": chatgpt_prompt,
        "claude": claude_prompt,
        "gemini": gemini_prompt,
    }


def tone_guardrails(category: str, tone: str) -> list[str]:
    rules: list[str] = []
    if tone == "hook":
        rules.extend(
            [
                "첫 문장은 강하게 써도 되지만 확인되지 않은 충격 표현은 쓰지 말 것.",
                "과장된 단정 대신, 왜 사람들이 멈춰 보게 되는지를 사실 기반으로 선명하게 쓸 것.",
            ]
        )
    elif tone == "analysis":
        rules.extend(
            [
                "감정보다 구조와 맥락을 먼저 설명할 것.",
                "찬반 반응도 주장 비교가 아니라 근거 비교처럼 정리할 것.",
            ]
        )
    elif tone == "calm":
        rules.extend(
            [
                "자극적인 표현을 피하고 차분하게 설명할 것.",
                "독자가 상황을 따라가도록 배경과 사실을 안정적으로 배치할 것.",
            ]
        )
    else:
        rules.extend(
            [
                "한쪽을 몰아붙이는 표현보다 균형 있게 보이도록 쓸 것.",
                "짧게 쓰더라도 사실, 반응, 체크포인트를 구분할 것.",
            ]
        )

    if category == "정치":
        rules.append("정치권 유불리나 진영 해석은 기사 근거가 있을 때만 제한적으로 쓸 것.")
    elif category == "전쟁·안보":
        rules.append("확전, 전황, 군사 행동은 확인된 범위 안에서만 쓰고 공포를 과장하지 말 것.")
    elif category == "경제":
        rules.append("숫자와 체감 사이의 간극을 구분하고, 불안/낙관 프레임을 과장하지 말 것.")
    elif category == "연예":
        rules.append("팬심과 여론을 구분하고, 사생활성 이슈는 확인된 사실 이상으로 밀어붙이지 말 것.")
    elif category == "종합":
        rules.append("공분 유도보다 생활 밀착성이나 제도적 포인트를 먼저 짚을 것.")
    return rules


def category_reaction_rules(category: str, issue_type_key: str) -> list[str]:
    rules: list[str] = []
    if category == "연예":
        rules.extend(
            [
                "우호 반응은 축하, 복귀 기대, 작품 기대, 사생활 존중처럼 실제로 확인 가능한 축으로만 정리할 것.",
                "비판 반응은 여론 피로감, 이미지 타격 우려, 활동 후폭풍 우려처럼 기사에 근거가 있을 때만 쓸 것.",
            ]
        )
        if issue_type_key == "ent_relationship":
            rules.append("결혼·연애 기사에서는 억지 찬반 구도를 만들지 말고 축하 반응이나 공식 발표 중심으로 쓸 것.")
    elif category == "정치":
        rules.extend(
            [
                "우호 반응은 전략적 필요, 협상력, 지지층 논리로 정리할 것.",
                "비판 반응은 신뢰 하락, 역풍, 실효성 의문처럼 기사 근거가 있을 때만 정리할 것.",
            ]
        )
    elif category == "전쟁·안보":
        rules.extend(
            [
                "우호 반응은 억지력, 안보 대비, 외교 압박 논리로 정리할 것.",
                "비판 반응은 확전 우려, 피해 확대, 외교 실패 우려로 정리할 것.",
            ]
        )
    elif category == "경제":
        rules.extend(
            [
                "우호 반응은 시장 안정 기대, 투자 심리 개선, 정책 효과 기대 중심으로 쓸 것.",
                "비판 반응은 체감경기 악화, 가계 부담, 수치와 현실의 괴리 중심으로 쓸 것.",
            ]
        )
    else:
        rules.extend(
            [
                "우호 반응은 공감, 안도, 제도 개선 기대처럼 실제 기사에서 확인 가능한 축으로만 쓸 것.",
                "비판 반응은 분노, 불신, 책임론처럼 기사와 직접 연결되는 표현만 쓸 것.",
            ]
        )
    return rules


def detect_issue_prompt_type(common: dict[str, Any], brief: dict[str, Any]) -> dict[str, Any]:
    category = str(common.get("category", "종합"))
    text = " ".join(
        filter(
            None,
            [
                str(common.get("title", "")),
                str(brief.get("core_summary", "")),
                str(brief.get("why_now", "")),
                str(brief.get("supportive_reaction", "")),
                str(brief.get("critical_reaction", "")),
            ],
        )
    ).lower()

    def has_any(terms: list[str]) -> bool:
        return any(term.lower() in text for term in terms)

    if category == "연예":
        if has_any(["결혼", "열애", "이혼", "결별", "marriage", "dating", "divorce", "breakup"]):
            return {
                "type_key": "ent_relationship",
                "type_label": "연예 관계·결혼",
                "type_rules": [
                    "당사자 또는 소속사의 공식 발표가 확인된 내용만 사실로 쓸 것.",
                    "축하 반응, 일정, 활동 변화처럼 확인 가능한 정보 위주로 정리할 것.",
                    "논란이 확인되지 않았다면 억지 찬반 구도나 피로 반응을 만들지 말 것.",
                    "사생활 해석, 결혼 후 활동 추측, 팬 반응 일반화는 금지.",
                ],
            }
        if has_any(["논란", "사과", "고소", "수사", "입건", "controversy", "apology", "lawsuit", "police"]):
            return {
                "type_key": "ent_scandal",
                "type_label": "연예 논란·사건",
                "type_rules": [
                    "수사기관, 법원, 소속사, 본인 입장처럼 확인 가능한 출처만 사용.",
                    "커뮤니티 추정, 캡처 이미지, 익명 폭로를 사실처럼 쓰지 말 것.",
                    "확인된 사실과 추가 의혹을 분리해서 쓸 것.",
                    "여론 반응은 기사에 보도된 경우에만 제한적으로 사용할 것.",
                ],
            }
        return {
            "type_key": "ent_general",
            "type_label": "연예 일반",
            "type_rules": [
                "홍보성 문구보다 확인된 일정, 작품, 활동 정보 중심으로 쓸 것.",
                "화제성만으로 논란 프레임을 만들지 말 것.",
                "팬 반응은 기사에 실제 언급될 때만 제한적으로 반영할 것.",
            ],
        }

    if category == "정치":
        if has_any(["발언", "메시지", "기자회견", "인터뷰", "논평", "speech", "remark", "interview"]):
            return {
                "type_key": "politics_statement",
                "type_label": "정치 발언·메시지",
                "type_rules": [
                    "실제 발언 전문, 보도문, 공식 계정 등 1차 출처를 우선 확인할 것.",
                    "발언 의도는 단정하지 말고, 기사에서 보도된 해석 차이만 정리할 것.",
                    "찬반 반응도 실제 기사에 나온 정치권·전문가 반응이 있을 때만 사용할 것.",
                ],
            }
        return {
            "type_key": "politics_general",
            "type_label": "정치 일반",
            "type_rules": [
                "정당별 입장과 기사에서 확인된 논리 차이를 구분해 쓸 것.",
                "근거 없는 여론 추정이나 진영 몰이는 금지.",
                "정치적 유불리 해석은 기사에 보도된 범위 안에서만 정리할 것.",
            ],
        }

    if category == "경제":
        if has_any(["지수", "물가", "금리", "고용", "소비심리", "환율", "inflation", "rate", "index", "jobs"]):
            return {
                "type_key": "economy_indicator",
                "type_label": "경제 지표",
                "type_rules": [
                    "수치, 비교 시점, 전월·전년 대비 여부를 기사로 확인할 것.",
                    "지표 해석은 낙관론과 우려론을 기사 근거 기반으로만 정리할 것.",
                    "체감경기 해석은 실제 기사에서 언급된 설명이 있을 때만 확장할 것.",
                ],
            }
        if has_any(["실적", "전망", "투자", "사업", "전략", "공장", "earnings", "investment", "strategy"]):
            return {
                "type_key": "economy_corporate",
                "type_label": "기업 전략·실적",
                "type_rules": [
                    "기업 발표와 기사 해석을 분리해서 쓸 것.",
                    "기업의 의도나 숨은 목적은 단정하지 말 것.",
                    "시장 반응이 기사에 보도되지 않았다면 임의로 투자 반응을 만들지 말 것.",
                ],
            }
        return {
            "type_key": "economy_general",
            "type_label": "경제 일반",
            "type_rules": [
                "숫자와 생활 영향은 구분해서 쓸 것.",
                "체감 표현은 기사로 확인된 경우만 사용할 것.",
            ],
        }

    if category == "전쟁·안보":
        return {
            "type_key": "security_conflict",
            "type_label": "전쟁·안보",
            "type_rules": [
                "전황, 군사 행동, 피해 규모는 신뢰 가능한 보도로만 확인할 것.",
                "확전 가능성이나 지도자 의도는 단정하지 말 것.",
                "시장 반응, 외교 반응, 안보 우려는 기사에 실제 보도된 범위만 사용할 것.",
            ],
        }

    if has_any(["판결", "법원", "배상", "폭행", "사건", "사고", "court", "ruling", "assault", "accident"]):
        return {
            "type_key": "general_incident",
            "type_label": "일반 사건·판결",
            "type_rules": [
                "판결문, 수사기관 발표, 기사 확인 사실만 사용할 것.",
                "대중 분노나 공감은 실제 보도로 확인된 경우에만 쓸 것.",
                "피해자·가해자 신상 추정이나 감정 몰이는 금지.",
            ],
        }

    return {
        "type_key": "general_general",
        "type_label": "일반 이슈",
        "type_rules": [
            "확인된 사실과 해석을 분리할 것.",
            "반응이 확인되지 않으면 추정해 쓰지 말 것.",
        ],
    }


def detect_issue_prompt_type_v2(common: dict[str, Any], brief: dict[str, Any]) -> dict[str, Any]:
    category = str(common.get("category", "종합"))
    text = " ".join(
        filter(
            None,
            [
                str(common.get("title", "")),
                str(brief.get("core_summary", "")),
                str(brief.get("why_now", "")),
                str(brief.get("supportive_reaction", "")),
                str(brief.get("critical_reaction", "")),
            ],
        )
    ).lower()

    def has_any(terms: list[str]) -> bool:
        return any(term.lower() in text for term in terms)

    if category == "연예":
        if has_any(["결혼", "열애", "이혼", "결별", "marriage", "dating", "divorce", "breakup"]):
            return {
                "type_key": "ent_relationship",
                "type_label": "연예 관계·결혼",
                "type_rules": [
                    "당사자 또는 소속사의 공식 발표가 확인된 내용만 사실로 쓸 것.",
                    "축하 반응, 일정, 활동 변화처럼 확인 가능한 정보 위주로 정리할 것.",
                    "논란이 확인되지 않았다면 억지 찬반 구도를 만들지 말 것.",
                    "사생활 해석, 결혼 후 활동 추측, 팬 반응 일반화는 금지.",
                ],
            }
        if has_any(["컴백", "복귀", "앨범", "신곡", "드라마", "예능", "출연", "debut", "album", "comeback", "cast", "return"]):
            return {
                "type_key": "ent_comeback",
                "type_label": "연예 복귀·컴백",
                "type_rules": [
                    "컴백 일정, 작품명, 출연 정보처럼 확인된 활동 정보만 사용할 것.",
                    "흥행 예상이나 반응 폭발 같은 표현은 기사 근거 없으면 쓰지 말 것.",
                    "팬 기대감은 기사나 인터뷰로 확인된 경우에만 제한적으로 쓸 것.",
                    "복귀 의미를 과장하거나 '재기 성공'처럼 단정하지 말 것.",
                ],
            }
        if has_any(["선수", "감독", "이적", "우승", "메달", "리그", "goal", "transfer", "medal", "league", "champion"]):
            return {
                "type_key": "ent_sports",
                "type_label": "스포츠 스타·경기 화제",
                "type_rules": [
                    "기록, 경기 결과, 이적 내용은 기사로 확인된 사실만 사용할 것.",
                    "팬심이나 국민 반응은 실제 기사에 보도된 범위 안에서만 정리할 것.",
                    "선수의 심리나 팀 내부 분위기는 추측하지 말 것.",
                ],
            }
        if has_any(["논란", "사과", "고소", "수사", "입건", "controversy", "apology", "lawsuit", "police"]):
            return {
                "type_key": "ent_scandal",
                "type_label": "연예 논란·사건",
                "type_rules": [
                    "수사기관, 법원, 소속사, 본인 입장처럼 확인 가능한 출처만 사용.",
                    "커뮤니티 추정, 캡처 이미지, 익명 폭로를 사실처럼 쓰지 말 것.",
                    "확인된 사실과 추가 의혹을 분리해서 쓸 것.",
                    "여론 반응은 기사에 보도된 경우에만 제한적으로 사용할 것.",
                ],
            }
        return {
            "type_key": "ent_general",
            "type_label": "연예 일반",
            "type_rules": [
                "홍보성 문구보다 확인된 일정, 작품, 활동 정보 중심으로 쓸 것.",
                "화제성만으로 논란 프레임을 만들지 말 것.",
                "팬 반응은 기사에 실제 언급될 때만 제한적으로 반영할 것.",
            ],
        }

    if category == "정치":
        if has_any(["선거", "경선", "공천", "후보", "대선", "election", "primary", "candidate", "campaign"]):
            return {
                "type_key": "politics_election",
                "type_label": "정치 선거·경선",
                "type_rules": [
                    "후보 확정 여부, 일정, 당 공식 발표를 우선 확인할 것.",
                    "유불리 분석은 기사에 보도된 해석 범위 안에서만 정리할 것.",
                    "민심, 바람, 판세 같은 표현은 실제 기사 근거가 없으면 쓰지 말 것.",
                ],
            }
        if has_any(["장관", "총리", "인사", "임명", "지명", "minister", "nominee", "appointment", "cabinet"]):
            return {
                "type_key": "politics_personnel",
                "type_label": "정치 인사·지명",
                "type_rules": [
                    "임명·지명 사실, 직책, 배경은 공식 발표와 기사로 확인할 것.",
                    "인선 의도나 숨은 계산은 기사에 나온 분석 범위 안에서만 쓸 것.",
                    "찬반 반응은 정치권이나 전문가 코멘트가 기사에 있을 때만 정리할 것.",
                ],
            }
        if has_any(["발언", "메시지", "기자회견", "인터뷰", "논평", "speech", "remark", "interview"]):
            return {
                "type_key": "politics_statement",
                "type_label": "정치 발언·메시지",
                "type_rules": [
                    "실제 발언 전문, 보도문, 공식 계정 등 1차 출처를 우선 확인할 것.",
                    "발언 의도는 단정하지 말고, 기사에서 보도된 해석 차이만 정리할 것.",
                    "찬반 반응도 실제 기사에 나온 정치권·전문가 반응이 있을 때만 사용할 것.",
                ],
            }
        return {
            "type_key": "politics_general",
            "type_label": "정치 일반",
            "type_rules": [
                "정당별 입장과 기사에서 확인된 논리 차이를 구분해 쓸 것.",
                "근거 없는 여론 추정이나 진영 몰이는 금지.",
                "정치적 유불리 해석은 기사에 보도된 범위 안에서만 정리할 것.",
            ],
        }

    if category == "경제":
        if has_any(["물가", "금리", "환율", "유가", "inflation", "rate", "exchange rate", "oil"]):
            return {
                "type_key": "economy_prices_rates",
                "type_label": "경제 물가·금리",
                "type_rules": [
                    "수치, 기준 시점, 전월·전년 대비 여부를 기사로 확인할 것.",
                    "생활 영향은 기사에서 언급된 범위 안에서만 정리할 것.",
                    "폭등, 급락, 패닉 같은 표현은 실제 기사 근거 없으면 쓰지 말 것.",
                ],
            }
        if has_any(["소비심리", "경기심리", "체감경기", "소비", "confidence", "sentiment", "consumer confidence"]):
            return {
                "type_key": "economy_sentiment",
                "type_label": "경제 소비심리·체감경기",
                "type_rules": [
                    "지표 수치와 조사 기관, 비교 시점을 먼저 확인할 것.",
                    "체감 해석은 기사에 나온 설명이 있을 때만 사용할 것.",
                    "국민 전체가 이렇게 느낀다고 일반화하지 말 것.",
                ],
            }
        if has_any(["주가", "증시", "코스피", "나스닥", "stocks", "market", "shares", "kospi", "nasdaq"]):
            return {
                "type_key": "economy_market",
                "type_label": "경제 증시·시장",
                "type_rules": [
                    "지수 변화, 종목 움직임, 원인 설명은 기사로 확인된 내용만 사용할 것.",
                    "투자 조언처럼 보이는 문체를 피할 것.",
                    "시장 심리는 기사에 명시된 경우에만 제한적으로 정리할 것.",
                ],
            }
        if has_any(["실적", "투자", "사업", "전략", "공장", "earnings", "investment", "strategy", "factory"]):
            return {
                "type_key": "economy_corporate",
                "type_label": "기업 전략·실적",
                "type_rules": [
                    "기업 발표와 기사 해석을 분리해서 쓸 것.",
                    "기업 의도나 숨은 목적은 단정하지 말 것.",
                    "시장 반응이 기사에 보도되지 않았다면 임의로 투자 반응을 만들지 말 것.",
                ],
            }
        return {
            "type_key": "economy_general",
            "type_label": "경제 일반",
            "type_rules": [
                "숫자와 생활 영향은 구분해서 쓸 것.",
                "체감 표현은 기사로 확인된 경우만 사용할 것.",
            ],
        }

    if category == "전쟁·안보":
        if has_any(["휴전", "종전", "협상", "ceasefire", "peace deal", "negotiation"]):
            return {
                "type_key": "security_ceasefire",
                "type_label": "안보 휴전·협상",
                "type_rules": [
                    "휴전, 협상, 합의 여부는 복수 기사로 교차 확인할 것.",
                    "발언과 실제 협상 진전은 구분해서 쓸 것.",
                    "낙관론과 회의론은 기사에 보도된 범위 안에서만 정리할 것.",
                ],
            }
        return {
            "type_key": "security_conflict",
            "type_label": "전쟁·안보",
            "type_rules": [
                "전황, 군사 행동, 피해 규모는 신뢰 가능한 보도로만 확인할 것.",
                "확전 가능성이나 지도자 의도는 단정하지 말 것.",
                "시장 반응, 외교 반응, 안보 우려는 기사에 실제 보도된 범위만 사용할 것.",
            ],
        }

    if has_any(["배상", "환불", "알바", "소비자", "complaint", "refund", "part-time", "customer"]):
        return {
            "type_key": "general_consumer",
            "type_label": "일반 소비자·생활 갈등",
            "type_rules": [
                "배상액, 분쟁 내용, 판결 여부는 기사로 확인된 사실만 사용할 것.",
                "공분 반응은 실제 기사나 보도로 확인된 범위에서만 정리할 것.",
                "기업이나 당사자의 악의, 의도를 단정하지 말 것.",
            ],
        }
    if has_any(["촉법소년", "청소년", "학교", "폭행", "절도", "juvenile", "school", "violence", "theft"]):
        return {
            "type_key": "general_youth",
            "type_label": "일반 청소년·학교 이슈",
            "type_rules": [
                "미성년자 관련 사건은 자극적 소비보다 제도·사건 사실 위주로 쓸 것.",
                "신상 추정, 과도한 분노 유도, 일반화는 금지.",
                "기사에서 확인된 제도 논점만 정리할 것.",
            ],
        }
    if has_any(["판결", "법원", "징역", "처벌", "court", "ruling", "sentence", "law"]):
        return {
            "type_key": "general_court",
            "type_label": "일반 판결·법원",
            "type_rules": [
                "판결문, 법원 설명, 기사 확인 사실만 사용할 것.",
                "상식 vs 법 판단의 차이는 기사에 나온 해설 범위에서만 정리할 것.",
                "여론 분노를 임의로 키우는 표현은 피할 것.",
            ],
        }
    if has_any(["구조", "기부", "미담", "훈훈", "rescue", "donation", "heartwarming", "kindness"]):
        return {
            "type_key": "general_heartwarming",
            "type_label": "일반 미담·훈훈",
            "type_rules": [
                "미담성 사건은 과장보다 사실 전달과 의미 정리에 집중할 것.",
                "억지 갈등 구도나 비판 반응을 만들지 말 것.",
                "검증된 사실과 맥락만 차분하게 정리할 것.",
            ],
        }
    if has_any(["커뮤니티", "온라인", "화제", "viral", "online", "community", "sns"]):
        return {
            "type_key": "general_viral",
            "type_label": "일반 온라인 화제",
            "type_rules": [
                "온라인 반응은 기사에서 실제로 언급된 범위 안에서만 정리할 것.",
                "커뮤니티 캡처나 일부 댓글을 전체 여론처럼 쓰지 말 것.",
                "단순 화제성을 사건성으로 과장하지 말 것.",
            ],
        }
    if has_any(["사건", "사고", "폭행", "accident", "incident", "assault"]):
        return {
            "type_key": "general_incident",
            "type_label": "일반 사건·사고",
            "type_rules": [
                "수사기관 발표, 기사 확인 사실만 사용할 것.",
                "대중 분노나 공감은 실제 보도로 확인된 경우에만 쓸 것.",
                "피해자·가해자 신상 추정이나 감정 몰이는 금지.",
            ],
        }

    return {
        "type_key": "general_general",
        "type_label": "일반 이슈",
        "type_rules": [
            "확인된 사실과 해석을 분리할 것.",
            "반응이 확인되지 않으면 추정해 쓰지 말 것.",
        ],
    }


def build_content_package(note: dict[str, Any], platform: str, tone: str, length: str) -> dict[str, Any]:
    platform = choose_option(platform, PLATFORM_LABELS, "youtube")
    tone = choose_option(tone, TONE_LABELS, "neutral")
    length = choose_option(length, LENGTH_LABELS, "medium")
    brief = note["brief_json"]
    common = build_common_context(note, platform, tone, length)

    if platform == "youtube":
        platform_output = build_youtube_output_v2(common, brief)
    elif platform == "instagram":
        platform_output = build_instagram_output_v2(common, brief)
    else:
        platform_output = build_blog_output_v2(common, brief)
    issue_type = detect_issue_prompt_type_v2(common, brief)
    base_prompt = build_ai_prompt_v2(common, brief, platform_output)
    provider_prompts = build_provider_prompts_v2(base_prompt, common)

    return {
        **common,
        "format_label": f"{platform_output['format_label']} / AI 프롬프트 패키지",
        "headline": platform_output["headline"],
        "sections": platform_output["sections"],
        "ai_prompt": provider_prompts["chatgpt"],
        "chatgpt_prompt": provider_prompts["chatgpt"],
        "claude_prompt": provider_prompts["claude"],
        "gemini_prompt": provider_prompts["gemini"],
        "issue_type_label": issue_type["type_label"],
        "supportive_reaction": brief.get("supportive_reaction", "-"),
        "critical_reaction": brief.get("critical_reaction", "-"),
        "neutral_view": brief.get("korean_audience_angle", "-"),
        "international_reaction": brief.get("international_reaction", "-"),
        "core_summary": brief.get("core_summary", "-"),
        "why_now": brief.get("why_now", "-"),
    }


def render_package_markdown(note: dict[str, Any], draft: dict[str, Any]) -> str:
    title_block = "\n".join(f"- {item}" for item in draft.get("title_candidates", [])) or "- 없음"
    thumb_block = (
        "\n".join(f"- {item}" for item in draft.get("thumbnail_candidates", [])) or "- 없음"
    )
    opening_block = (
        "\n".join(f"- {item}" for item in draft.get("opening_candidates", [])) or "- 없음"
    )
    sections_block = "\n\n".join(
        f"## {section['label']}\n{section['content']}" for section in draft.get("sections", [])
    )
    hashtags = " ".join(draft.get("hashtags", [])) or "-"
    return (
        f"# {draft.get('title', note.get('title', '콘텐츠 패키지'))}\n\n"
        f"- 플랫폼: {draft.get('platform_label', '-')}\n"
        f"- 톤: {draft.get('tone_label', '-')}\n"
        f"- 길이: {draft.get('length_label', '-')}\n"
        f"- 원문 기사: {draft.get('article_url', '-')}\n"
        f"- 브리프 파일: {draft.get('brief_note_path', '-')}\n\n"
        f"## 제목 후보\n{title_block}\n\n"
        f"## 썸네일 문구\n{thumb_block}\n\n"
        f"## 첫 문장 후보\n{opening_block}\n\n"
        f"## 핵심 요약\n{draft.get('core_summary', '-')}\n\n"
        f"## 왜 지금 중요한가\n{draft.get('why_now', '-')}\n\n"
        f"## 우호적으로 보는 반응\n{draft.get('supportive_reaction', '-')}\n\n"
        f"## 비판적으로 보는 반응\n{draft.get('critical_reaction', '-')}\n\n"
        f"## 중립적으로 봐야 할 포인트\n{draft.get('neutral_view', '-')}\n\n"
        f"{sections_block}\n\n"
        f"## 해시태그\n{hashtags}\n"
    )


def render_package_markdown_v2(note: dict[str, Any], draft: dict[str, Any]) -> str:
    title_block = "\n".join(f"- {item}" for item in draft.get("title_candidates", [])) or "- 없음"
    thumb_block = "\n".join(f"- {item}" for item in draft.get("thumbnail_candidates", [])) or "- 없음"
    opening_block = "\n".join(f"- {item}" for item in draft.get("opening_candidates", [])) or "- 없음"
    sections_block = "\n\n".join(
        f"## {section['label']}\n{section['content']}" for section in draft.get("sections", [])
    )
    hashtags = " ".join(draft.get("hashtags", [])) or "-"
    return (
        f"# {draft.get('title', note.get('title', '콘텐츠 프롬프트 패키지'))}\n\n"
        f"- 플랫폼: {draft.get('platform_label', '-')}\n"
        f"- 톤: {draft.get('tone_label', '-')}\n"
        f"- 길이: {draft.get('length_label', '-')}\n"
        f"- 원문 기사: {draft.get('article_url', '-')}\n"
        f"- 브리프 파일: {draft.get('brief_note_path', '-')}\n\n"
        f"## AI용 최종 프롬프트\n{draft.get('ai_prompt', '-')}\n\n"
        f"## 제목 후보\n{title_block}\n\n"
        f"## 썸네일 문구\n{thumb_block}\n\n"
        f"## 첫 문장 후보\n{opening_block}\n\n"
        f"## 핵심 요약\n{draft.get('core_summary', '-')}\n\n"
        f"## 왜 지금 중요한가\n{draft.get('why_now', '-')}\n\n"
        f"## 우호적으로 보는 반응\n{draft.get('supportive_reaction', '-')}\n\n"
        f"## 비판적으로 보는 반응\n{draft.get('critical_reaction', '-')}\n\n"
        f"## 중립적으로 봐야 할 포인트\n{draft.get('neutral_view', '-')}\n\n"
        f"{sections_block}\n\n"
        f"## 해시태그\n{hashtags}\n"
    )


def render_package_markdown_v3(note: dict[str, Any], draft: dict[str, Any]) -> str:
    title_block = "\n".join(f"- {item}" for item in draft.get("title_candidates", [])) or "- 없음"
    thumb_block = "\n".join(f"- {item}" for item in draft.get("thumbnail_candidates", [])) or "- 없음"
    opening_block = "\n".join(f"- {item}" for item in draft.get("opening_candidates", [])) or "- 없음"
    sections_block = "\n\n".join(
        f"## {section['label']}\n{section['content']}" for section in draft.get("sections", [])
    )
    hashtags = " ".join(draft.get("hashtags", [])) or "-"
    return (
        f"# {draft.get('title', note.get('title', '콘텐츠 프롬프트 패키지'))}\n\n"
        f"- 플랫폼: {draft.get('platform_label', '-')}\n"
        f"- 톤: {draft.get('tone_label', '-')}\n"
        f"- 길이: {draft.get('length_label', '-')}\n"
        f"- 원문 기사: {draft.get('article_url', '-')}\n"
        f"- 브리프 파일: {draft.get('brief_note_path', '-')}\n\n"
        f"## 공통 AI 프롬프트\n{draft.get('ai_prompt', '-')}\n\n"
        f"## ChatGPT용 프롬프트\n{draft.get('chatgpt_prompt', draft.get('ai_prompt', '-'))}\n\n"
        f"## Claude용 프롬프트\n{draft.get('claude_prompt', draft.get('ai_prompt', '-'))}\n\n"
        f"## Gemini용 프롬프트\n{draft.get('gemini_prompt', draft.get('ai_prompt', '-'))}\n\n"
        f"## 제목 후보\n{title_block}\n\n"
        f"## 썸네일 문구\n{thumb_block}\n\n"
        f"## 첫 문장 후보\n{opening_block}\n\n"
        f"## 핵심 요약\n{draft.get('core_summary', '-')}\n\n"
        f"## 왜 지금 중요한가\n{draft.get('why_now', '-')}\n\n"
        f"## 우호적으로 보는 반응\n{draft.get('supportive_reaction', '-')}\n\n"
        f"## 비판적으로 보는 반응\n{draft.get('critical_reaction', '-')}\n\n"
        f"## 중립적으로 봐야 할 포인트\n{draft.get('neutral_view', '-')}\n\n"
        f"{sections_block}\n\n"
        f"## 해시태그\n{hashtags}\n"
    )


class Storage:
    def __init__(self, path: Path) -> None:
        self.path = path
        DRAFTS_DIR.mkdir(parents=True, exist_ok=True)
        with self.connection() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS content_studio_drafts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    brief_note_id INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    tone TEXT NOT NULL,
                    length TEXT NOT NULL,
                    article_url TEXT NOT NULL,
                    draft_path TEXT NOT NULL,
                    draft_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_content_studio_drafts_updated_at
                ON content_studio_drafts(updated_at DESC);
                """
            )

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def list_brief_notes(self, limit: int = 40) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM brief_notes ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        items: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["brief_json"] = json.loads(item["brief_json"])
            items.append(item)
        return items

    def get_brief_note(self, note_id: int) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM brief_notes WHERE id = ?", (note_id,)).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["brief_json"] = json.loads(item["brief_json"])
        return item

    def delete_all_brief_notes(self) -> dict[str, int]:
        with self.connection() as conn:
            rows = conn.execute("SELECT note_path FROM brief_notes").fetchall()
            deleted_files = 0
            for row in rows:
                note_path = str(row["note_path"] or "").strip()
                if not note_path:
                    continue
                try:
                    path = Path(note_path)
                    if path.exists():
                        path.unlink()
                        deleted_files += 1
                except OSError:
                    continue
            deleted_rows = conn.execute("SELECT COUNT(*) FROM brief_notes").fetchone()[0]
            conn.execute("DELETE FROM brief_notes")
        return {"deleted_rows": int(deleted_rows), "deleted_files": deleted_files}

    def save_draft(self, note: dict[str, Any], draft: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        filename = (
            f"{now_local().strftime('%Y%m%d-%H%M%S')}-"
            f"{draft['platform']}-{slugify_filename(draft['title'])}.md"
        )
        draft_path = DRAFTS_DIR / filename
        draft_path.write_text(render_package_markdown_v3(note, draft), encoding="utf-8")
        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO content_studio_drafts (
                    brief_note_id, title, platform, tone, length, article_url,
                    draft_path, draft_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(note["id"]),
                    draft["title"],
                    draft["platform"],
                    draft["tone"],
                    draft["length"],
                    draft.get("article_url", ""),
                    str(draft_path),
                    json.dumps(draft, ensure_ascii=False),
                    now,
                    now,
                ),
            )
            draft_id = int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])
        return self.get_draft(draft_id) or {}

    def list_drafts(self, limit: int = 30) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM content_studio_drafts ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        items: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["draft_json"] = json.loads(item["draft_json"])
            items.append(item)
        return items

    def get_draft(self, draft_id: int) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT * FROM content_studio_drafts WHERE id = ?",
                (draft_id,),
            ).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["draft_json"] = json.loads(item["draft_json"])
        return item


storage = Storage(DB_PATH)
app = FastAPI(title="브리프 기반 콘텐츠 생성기", version="3.0.0")


DASHBOARD_HTML = """
<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>브리프 기반 콘텐츠 생성기</title>
  <style>
    :root {
      --bg: linear-gradient(135deg, #f5efe4, #ece4d4);
      --panel: rgba(255,255,255,0.88);
      --line: rgba(31,36,48,0.08);
      --text: #1f2430;
      --muted: #5e6472;
      --brand: #b13a24;
      --dark: #1f2430;
      --green: #3e6b48;
    }
    * { box-sizing: border-box; }
    body { margin: 0; font-family: "Malgun Gothic", sans-serif; background: var(--bg); color: var(--text); }
    .wrap { max-width: 1380px; margin: 0 auto; padding: 28px 18px 44px; }
    .panel { background: var(--panel); border: 1px solid var(--line); border-radius: 22px; box-shadow: 0 16px 36px rgba(31,36,48,0.06); }
    .hero, .toolbar, .card { padding: 20px; }
    .hero { margin-bottom: 16px; }
    .hero h1 { margin: 0 0 8px; font-size: clamp(30px, 4vw, 48px); }
    .subtle, .meta { color: var(--muted); }
    .meta { font-size: 13px; margin-bottom: 10px; }
    .layout { display: grid; grid-template-columns: minmax(360px, 440px) 1fr; gap: 16px; }
    .stack { display: grid; gap: 14px; }
    .grid { display: grid; gap: 12px; }
    .chips { display: flex; flex-wrap: wrap; gap: 6px; margin: 8px 0; }
    .chip { padding: 4px 10px; border-radius: 999px; font-size: 12px; background: #fff6f1; color: var(--brand); }
    .box { background: rgba(243,239,231,0.84); border-radius: 14px; padding: 12px; margin-top: 10px; }
    .toolbar { display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 16px; }
    select, button { padding: 11px 14px; border-radius: 999px; border: 1px solid rgba(31,36,48,0.12); background: white; font: inherit; }
    button { background: var(--brand); color: white; border: none; cursor: pointer; }
    .danger-btn { background: #8f2d1f; }
    .action-btn { display: inline-block; margin-top: 10px; padding: 9px 12px; border-radius: 999px; background: var(--dark); color: white; border: none; cursor: pointer; font: inherit; }
    .copy-btn { background: var(--green); margin-left: 8px; }
    .preline { white-space: pre-wrap; }
    .section-head { display: flex; justify-content: space-between; gap: 10px; align-items: center; }
    .empty { padding: 28px; text-align: center; }
    .toast { margin-top: 12px; padding: 12px 14px; border-radius: 14px; background: #e8f6ec; color: #146c2e; font-size: 14px; }
    .toast.error { background: #fde8e8; color: #9b1c1c; }
    a { color: var(--brand); text-decoration: none; font-weight: 700; }
    .hero-points { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px; margin-top: 14px; }
    .hero-point { background: rgba(243,239,231,0.72); border-radius: 14px; padding: 12px; }
    @media (max-width: 980px) {
      .layout { grid-template-columns: 1fr; }
    }
  </style>
</head>
<body>
  <div class="wrap">
    <section class="panel hero">
      <h1>브리프 기반 콘텐츠 생성기</h1>
      <div class="subtle">저장된 브리프를 바탕으로 선택한 톤에 맞는 업로드 직전 결과물을 바로 만듭니다.</div>
      <div class="hero-points">
        <div class="hero-point"><strong>톤별 완성본</strong><div class="subtle">가이드 대신 바로 쓰는 결과</div></div>
        <div class="hero-point"><strong>제목 후보</strong><div class="subtle">플랫폼에 맞는 여러 버전</div></div>
        <div class="hero-point"><strong>썸네일 문구</strong><div class="subtle">짧고 강한 문구 세트</div></div>
        <div class="hero-point"><strong>첫 문장 후보</strong><div class="subtle">도입 훅을 바로 비교</div></div>
      </div>
    </section>

    <section class="panel toolbar">
      <button id="deleteAllBriefsBtn" class="danger-btn">브리프 모두 삭제</button>
      <button id="refreshBtn">목록 새로고침</button>
      <input id="briefSearch" placeholder="브리프 검색" style="padding: 11px 14px; border-radius: 999px; border: 1px solid rgba(31,36,48,0.12); background: white; font: inherit;" />
      <select id="briefCategoryFilter">
        <option value="">전체 브리프</option>
      </select>
      <select id="preset">
        <option value="custom">직접 선택</option>
        <option value="youtube_hook_short">유튜브 쇼츠 · 강한 훅 · 짧게</option>
        <option value="instagram_neutral_medium">인스타 카드뉴스 · 중립 · 보통</option>
        <option value="instagram_hook_short">인스타 카드뉴스 · 강한 훅 · 짧게</option>
        <option value="blog_analysis_long">블로그 해설 · 시사 해설형 · 길게</option>
      </select>
      <select id="memoTemplate">
        <option value="">메모 템플릿</option>
        <option value="balanced">균형형 시사 정리</option>
        <option value="shorts">쇼츠용 짧은 호흡</option>
        <option value="instagram">인스타 카드뉴스용</option>
        <option value="blog">블로그 해설용</option>
      </select>
      <select id="platform">
        <option value="youtube">유튜브 쇼츠</option>
        <option value="instagram">인스타 카드뉴스</option>
        <option value="blog">블로그 해설</option>
      </select>
      <select id="tone">
        <option value="neutral">중립</option>
        <option value="hook">강한 훅</option>
        <option value="calm">차분한 설명</option>
        <option value="analysis">시사 해설형</option>
      </select>
      <select id="length">
        <option value="short">짧게</option>
        <option value="medium" selected>보통</option>
        <option value="long">길게</option>
      </select>
      <button id="generateBtn">선택 브리프로 결과 생성</button>
    </section>

    <section class="layout">
      <div class="stack">
        <section class="panel card">
          <h3>저장된 브리프</h3>
          <div class="subtle">콘텐츠로 바꿀 브리프를 먼저 고르세요.</div>
          <div id="briefListMeta" class="subtle" style="margin-top:8px;">브리프 목록을 불러오는 중입니다.</div>
          <div id="briefList" class="grid" style="margin-top:12px;"></div>
        </section>
        <section class="panel card">
          <h3>최근 생성 결과</h3>
          <div class="subtle">최근 만든 결과물을 다시 열어볼 수 있습니다.</div>
          <div id="draftList" class="grid" style="margin-top:12px;"></div>
        </section>
      </div>

      <section class="panel card">
        <h3>업로드 직전 결과</h3>
        <div class="subtle">선택한 플랫폼과 톤에 맞춘 결과물을 그대로 복붙해서 쓰기 좋게 보여줍니다.</div>
        <textarea id="extraMemo" class="box" style="width:100%; min-height:90px; border:1px solid rgba(31,36,48,0.12); resize:vertical;" placeholder="추가 메모를 넣으면 프롬프트에 함께 반영됩니다. 예: 자극적 단어 금지, 한국 독자 기준 강조"></textarea>
        <div id="toast"></div>
        <div id="draftPanel" class="box" style="margin-top:12px;">왼쪽에서 브리프를 선택하고 결과 생성 버튼을 눌러주세요.</div>
      </section>
    </section>
  </div>

  <script>
    let selectedBriefId = null;
    let allBriefItems = [];

    async function fetchJSON(url, options) {
      const response = await fetch(url, options);
      return response.json();
    }

    function timeText(value) {
      return value ? new Date(value).toLocaleString() : '-';
    }

    const PRESET_MAP = {
      custom: null,
      youtube_hook_short: { platform: 'youtube', tone: 'hook', length: 'short' },
      instagram_neutral_medium: { platform: 'instagram', tone: 'neutral', length: 'medium' },
      instagram_hook_short: { platform: 'instagram', tone: 'hook', length: 'short' },
      blog_analysis_long: { platform: 'blog', tone: 'analysis', length: 'long' },
    };

    const MEMO_TEMPLATE_MAP = {
      balanced: '양쪽 반응을 균형 있게 정리하고, 한쪽 결론을 단정하지 말 것. 확인된 사실과 확인된 반응만 사용.',
      shorts: '유튜브 쇼츠 기준으로 짧은 문장 위주. 첫 3초 훅은 강하게, 하지만 과장 표현과 단정은 금지.',
      instagram: '인스타 카드뉴스용으로 문장을 짧게 끊고, 카드별 핵심이 한눈에 들어오게 정리. 과한 렉카 톤 금지.',
      blog: '네이버 블로그용으로 배경과 맥락을 충분히 설명하고, 독자가 따라오기 쉽게 단락을 또렷하게 나눌 것.',
    };

    function applyPreset(presetKey, persist = true) {
      const preset = PRESET_MAP[presetKey];
      document.getElementById('preset').value = PRESET_MAP[presetKey] ? presetKey : 'custom';
      if (preset) {
        document.getElementById('platform').value = preset.platform;
        document.getElementById('tone').value = preset.tone;
        document.getElementById('length').value = preset.length;
      }
      if (persist) {
        window.localStorage.setItem('contentStudioPreset', document.getElementById('preset').value);
      }
    }

    function applyMemoTemplate(templateKey, persist = true) {
      const textarea = document.getElementById('extraMemo');
      const template = MEMO_TEMPLATE_MAP[templateKey] || '';
      document.getElementById('memoTemplate').value = templateKey || '';
      if (template) {
        textarea.value = template;
      }
      if (persist) {
        window.localStorage.setItem('contentStudioMemoTemplate', document.getElementById('memoTemplate').value);
      }
    }

    async function copyText(text) {
      if (!text) return;
      await navigator.clipboard.writeText(text);
      document.getElementById('toast').innerHTML = '<div class="toast"><strong>복사 완료</strong><div>선택한 내용이 클립보드에 복사되었습니다.</div></div>';
    }

    function syncBriefCategoryFilter(items) {
      const select = document.getElementById('briefCategoryFilter');
      const current = select.value;
      const categories = [...new Set((items || []).map(item => item.category_ko).filter(Boolean))].sort();
      select.innerHTML = '<option value="">전체 브리프</option>' + categories.map(category => `<option value="${category}">${category}</option>`).join('');
      if (categories.includes(current)) select.value = current;
    }

    function getFilteredBriefItems() {
      const search = (document.getElementById('briefSearch').value || '').trim().toLowerCase();
      const category = document.getElementById('briefCategoryFilter').value || '';
      return allBriefItems.filter(item => {
        if (category && item.category_ko !== category) return false;
        if (!search) return true;
        const brief = item.brief_json || {};
        const haystack = [
          item.title,
          item.source_name,
          item.category_ko,
          item.country_label,
          item.memo,
          brief.core_summary,
          ...(brief.keywords || []),
        ].filter(Boolean).join(' ').toLowerCase();
        return haystack.includes(search);
      });
    }

    function renderBriefList(items) {
      const filtered = items || [];
      const target = document.getElementById('briefList');
      document.getElementById('briefListMeta').textContent = `전체 ${allBriefItems.length}개 / 현재 ${filtered.length}개`;
      target.innerHTML = filtered.map(renderBriefCard).join('') || '<div class="empty">조건에 맞는 브리프가 없습니다.</div>';
      target.querySelectorAll('[data-brief-id]').forEach(button => {
        button.addEventListener('click', () => {
          selectedBriefId = button.getAttribute('data-brief-id');
          document.getElementById('toast').innerHTML = '<div class="toast"><strong>브리프 선택 완료</strong><div>이제 오른쪽 상단 설정을 고르고 결과 생성 버튼을 눌러주세요.</div></div>';
        });
      });
    }

    function renderBriefCard(item) {
      const brief = item.brief_json || {};
      const keywords = (brief.keywords || []).map(v => `<span class="chip">${v}</span>`).join('');
      return `<article class="panel card">
        <div class="meta">${item.source_name || '-'} | ${item.category_ko || '-'} | ${item.country_label || '-'}</div>
        <h3>${item.title}</h3>
        <div class="meta">저장 시각: ${timeText(item.updated_at)}</div>
        <div class="chips">${keywords}</div>
        <div class="box"><strong>핵심 요약</strong><div>${brief.core_summary || '-'}</div></div>
        <div class="box"><strong>내 메모</strong><div>${item.memo || '메모 없음'}</div></div>
        <button class="action-btn" data-brief-id="${item.id}">이 브리프 선택</button>
      </article>`;
    }

    function renderBlock(title, content) {
      const safe = content || '-';
      return `<div class="box">
        <div class="section-head">
          <strong>${title}</strong>
          <button class="action-btn copy-btn" data-copy="${encodeURIComponent(safe)}">복사</button>
        </div>
        <div class="preline">${safe}</div>
      </div>`;
    }

    function renderDraftPreview(data) {
      const titles = (data.title_candidates || []).join('\\n');
      const thumbs = (data.thumbnail_candidates || []).join('\\n');
      const openings = (data.opening_candidates || []).join('\\n');
      const hashtags = (data.hashtags || []).join(' ');
      const sections = (data.sections || []).map(section => renderBlock(section.label, section.content)).join('');
      return `<div class="meta">${data.platform_label} | ${data.tone_label} | ${data.length_label}</div>
        <h3>${data.title}</h3>
        ${renderBlock('제목 후보', titles)}
        ${renderBlock('썸네일 문구', thumbs)}
        ${renderBlock('첫 문장 후보', openings)}
        ${renderBlock('핵심 요약', data.core_summary)}
        ${renderBlock('왜 지금 중요한가', data.why_now)}
        ${renderBlock('우호적으로 보는 반응', data.supportive_reaction)}
        ${renderBlock('비판적으로 보는 반응', data.critical_reaction)}
        ${renderBlock('중립적으로 봐야 할 포인트', data.neutral_view)}
        ${sections}
        ${renderBlock('해시태그', hashtags)}
        <div class="box"><a href="${data.article_url}" target="_blank" rel="noreferrer">원문 기사 보기</a></div>`;
    }

    function renderDraftPreviewV2(data) {
      const titles = (data.title_candidates || []).join('\\n');
      const thumbs = (data.thumbnail_candidates || []).join('\\n');
      const openings = (data.opening_candidates || []).join('\\n');
      const hashtags = (data.hashtags || []).join(' ');
      const sections = (data.sections || []).map(section => renderBlock(section.label, section.content)).join('');
      return `<div class="meta">${data.platform_label} | ${data.tone_label} | ${data.length_label}</div>
        <h3>${data.title}</h3>
        ${renderBlock('AI용 최종 프롬프트', data.ai_prompt)}
        ${renderBlock('제목 후보', titles)}
        ${renderBlock('썸네일 문구', thumbs)}
        ${renderBlock('첫 문장 후보', openings)}
        ${renderBlock('핵심 요약', data.core_summary)}
        ${renderBlock('왜 지금 중요한가', data.why_now)}
        ${renderBlock('우호적으로 보는 반응', data.supportive_reaction)}
        ${renderBlock('비판적으로 보는 반응', data.critical_reaction)}
        ${renderBlock('중립적으로 봐야 할 포인트', data.neutral_view)}
        ${sections}
        ${renderBlock('해시태그', hashtags)}
        <div class="box"><a href="${data.article_url}" target="_blank" rel="noreferrer">원문 기사 보기</a></div>`;
    }

    function renderDraftPreviewV3(data) {
      const titles = (data.title_candidates || []).join('\\n');
      const thumbs = (data.thumbnail_candidates || []).join('\\n');
      const openings = (data.opening_candidates || []).join('\\n');
      const hashtags = (data.hashtags || []).join(' ');
      const sections = (data.sections || []).map(section => renderBlock(section.label, section.content)).join('');
      return `<div class="meta">${data.platform_label} | ${data.tone_label} | ${data.length_label} | ${data.issue_type_label || '-'}</div>
        <h3>${data.title}</h3>
        ${renderBlock('ChatGPT용 프롬프트', data.chatgpt_prompt || data.ai_prompt)}
        ${renderBlock('Claude용 프롬프트', data.claude_prompt || data.ai_prompt)}
        ${renderBlock('Gemini용 프롬프트', data.gemini_prompt || data.ai_prompt)}
        ${renderBlock('제목 후보', titles)}
        ${renderBlock('썸네일 문구', thumbs)}
        ${renderBlock('첫 문장 후보', openings)}
        ${renderBlock('핵심 요약', data.core_summary)}
        ${renderBlock('왜 지금 중요한가', data.why_now)}
        ${renderBlock('우호적으로 보는 반응', data.supportive_reaction)}
        ${renderBlock('비판적으로 보는 반응', data.critical_reaction)}
        ${renderBlock('중립적으로 봐야 할 포인트', data.neutral_view)}
        ${sections}
        ${renderBlock('해시태그', hashtags)}
        <div class="box"><a href="${data.article_url}" target="_blank" rel="noreferrer">원문 기사 보기</a></div>`;
    }

    function renderSavedDraft(item) {
      const draft = item.draft_json || {};
      return `<article class="panel card">
        <div class="meta">${draft.platform_label || item.platform} | ${draft.tone_label || item.tone} | ${draft.length_label || item.length}</div>
        <h3>${item.title}</h3>
        <div class="meta">생성 시각: ${timeText(item.updated_at)}</div>
        <div class="box"><strong>형식</strong><div>${draft.format_label || '-'}</div></div>
        <div class="box"><strong>헤드라인</strong><div>${draft.headline || '-'}</div></div>
        <a href="/drafts/${item.id}/file" target="_blank" rel="noreferrer">저장 파일 열기</a>
      </article>`;
    }

    async function loadBriefs() {
      const data = await fetchJSON('/briefs');
      allBriefItems = data.items || [];
      syncBriefCategoryFilter(allBriefItems);
      renderBriefList(getFilteredBriefItems());
    }

    async function loadDrafts() {
      const data = await fetchJSON('/drafts');
      document.getElementById('draftList').innerHTML = data.items.map(renderSavedDraft).join('') || '<div class="empty">아직 생성한 결과가 없습니다.</div>';
    }

    async function deleteAllBriefs() {
      const ok = window.confirm('Delete all saved briefs? Existing content drafts will stay.');
      if (!ok) return;
      const data = await fetchJSON('/briefs/delete-all', { method: 'POST' });
      if (data.error) {
        document.getElementById('toast').innerHTML = `<div class="toast error">Delete failed: ${data.error}</div>`;
        return;
      }
      selectedBriefId = null;
      allBriefItems = [];
      syncBriefCategoryFilter(allBriefItems);
      document.getElementById('briefList').innerHTML = '<div class="empty">No saved briefs.</div>';
      document.getElementById('briefListMeta').textContent = '전체 0개 / 현재 0개';
      document.getElementById('draftPanel').innerHTML = 'Select a brief on the left, then generate a result.';
      document.getElementById('toast').innerHTML = `<div class="toast"><strong>Briefs cleared</strong><div>${data.deleted_rows} briefs and ${data.deleted_files} note files were removed.</div></div>`;
    }

    async function createDraft() {
      if (!selectedBriefId) {
        document.getElementById('draftPanel').innerHTML = '왼쪽에서 브리프를 먼저 선택해주세요.';
        return;
      }
      const payload = {
        note_id: selectedBriefId,
        platform: document.getElementById('platform').value,
        tone: document.getElementById('tone').value,
        length: document.getElementById('length').value,
        extra_memo: document.getElementById('extraMemo').value || '',
      };
      const data = await fetchJSON('/drafts', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (data.error) {
        document.getElementById('toast').innerHTML = `<div class="toast error">결과 생성 실패: ${data.error}</div>`;
        return;
      }
      document.getElementById('toast').innerHTML = `<div class="toast"><strong>결과 저장 완료</strong><div>${data.item.draft_path}</div></div>`;
      document.getElementById('draftPanel').innerHTML = renderDraftPreviewV3(data.item.draft_json || {});
      bindCopyButtons();
      await loadDrafts();
    }

    function bindCopyButtons() {
      document.querySelectorAll('[data-copy]').forEach(button => {
        button.addEventListener('click', async () => {
          await copyText(decodeURIComponent(button.getAttribute('data-copy')));
        });
      });
    }

    document.getElementById('refreshBtn').addEventListener('click', async () => {
      await Promise.all([loadBriefs(), loadDrafts()]);
    });
    document.getElementById('deleteAllBriefsBtn').addEventListener('click', deleteAllBriefs);
    document.getElementById('generateBtn').addEventListener('click', createDraft);
    document.getElementById('briefSearch').addEventListener('input', () => renderBriefList(getFilteredBriefItems()));
    document.getElementById('briefCategoryFilter').addEventListener('change', () => renderBriefList(getFilteredBriefItems()));
    document.getElementById('preset').addEventListener('change', event => applyPreset(event.target.value));
    document.getElementById('memoTemplate').addEventListener('change', event => applyMemoTemplate(event.target.value));

    const savedPreset = window.localStorage.getItem('contentStudioPreset') || 'custom';
    const savedMemoTemplate = window.localStorage.getItem('contentStudioMemoTemplate') || '';
    applyPreset(savedPreset, false);
    applyMemoTemplate(savedMemoTemplate, false);
    Promise.all([loadBriefs(), loadDrafts()]).then(bindCopyButtons);
  </script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
async def dashboard(_: Request) -> HTMLResponse:
    return HTMLResponse(DASHBOARD_HTML)


@app.get("/briefs")
async def list_briefs(limit: int = Query(40, ge=1, le=100)) -> dict[str, Any]:
    return {"items": storage.list_brief_notes(limit)}


@app.post("/briefs/delete-all")
async def delete_all_briefs() -> dict[str, Any]:
    return storage.delete_all_brief_notes()


@app.get("/drafts")
async def list_drafts(limit: int = Query(30, ge=1, le=100)) -> dict[str, Any]:
    return {"items": storage.list_drafts(limit)}


@app.get("/drafts/{draft_id}/file", response_model=None)
async def open_draft_file(draft_id: int):
    item = storage.get_draft(draft_id)
    if item is None:
        return {"error": "초안을 찾을 수 없습니다."}
    draft_path = Path(item["draft_path"])
    if not draft_path.exists():
        return {"error": "저장된 파일이 없습니다."}
    return FileResponse(draft_path, media_type="text/markdown", filename=draft_path.name)


@app.post("/drafts")
async def create_draft(payload: dict[str, Any]) -> dict[str, Any]:
    note_id = int(payload.get("note_id", 0))
    note = storage.get_brief_note(note_id)
    extra_memo = str(payload.get("extra_memo", "")).strip()
    if note is None:
        return {"error": "브리프를 찾을 수 없습니다."}
    if extra_memo and note is not None:
        note = dict(note)
        base_memo = str(note.get("memo", "")).strip()
        note["memo"] = f"{base_memo}\n{extra_memo}".strip() if base_memo else extra_memo
    draft = build_content_package(
        note,
        str(payload.get("platform", "youtube")),
        str(payload.get("tone", "neutral")),
        str(payload.get("length", "medium")),
    )
    item = storage.save_draft(note, draft)
    return {"item": item}


if __name__ == "__main__":
    uvicorn.run(app, host=HOST, port=PORT)

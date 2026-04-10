from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sqlite3
import xml.etree.ElementTree as ET
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha1
from pathlib import Path
from typing import Any, Iterator
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
import uvicorn
from bs4 import BeautifulSoup
from fastapi import FastAPI, Query, Request
from fastapi.responses import HTMLResponse


logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("news-alerts-app")

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.getenv("NEWS_DB_PATH", BASE_DIR / "news_alerts_v3.db"))
SOURCE_PATH = Path(
    os.getenv("NEWS_SOURCES_PATH", BASE_DIR / "news_aggregator" / "sources.example.json")
)
BRIEF_NOTES_DIR = Path(os.getenv("BRIEF_NOTES_DIR", BASE_DIR / "output" / "brief_notes"))
HOST = os.getenv("NEWS_HOST", "127.0.0.1")
PORT = int(os.getenv("NEWS_PORT", "8000"))
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
TELEGRAM_BREAKING_CATEGORIES = {
    item.strip() for item in os.getenv("TELEGRAM_BREAKING_CATEGORIES", "").split(",") if item.strip()
}
TELEGRAM_ISSUE_CATEGORIES = {
    item.strip() for item in os.getenv("TELEGRAM_ISSUE_CATEGORIES", "").split(",") if item.strip()
}
PAPAGO_CLIENT_ID = os.getenv("PAPAGO_CLIENT_ID", "").strip()
PAPAGO_CLIENT_SECRET = os.getenv("PAPAGO_CLIENT_SECRET", "").strip()
PAPAGO_API_URL = "https://papago.apigw.ntruss.com/nmt/v1/translation"
NEWS_TRANSLATION_MODE = os.getenv("NEWS_TRANSLATION_MODE", "papago").strip().lower()
MAX_ITEMS_PER_SOURCE = int(os.getenv("MAX_ITEMS_PER_SOURCE", "15"))
SUMMARY_TRANSLATION_MIN_URGENCY = int(os.getenv("SUMMARY_TRANSLATION_MIN_URGENCY", "0"))
PAPAGO_DAILY_LIMIT = int(os.getenv("PAPAGO_DAILY_LIMIT", "5000000"))
PAPAGO_SAFETY_MARGIN = int(os.getenv("PAPAGO_SAFETY_MARGIN", "50000"))
ISSUE_CANDIDATE_WINDOW_HOURS = int(os.getenv("ISSUE_CANDIDATE_WINDOW_HOURS", "48"))
ISSUE_CANDIDATE_ALERT_THRESHOLD = float(os.getenv("ISSUE_CANDIDATE_ALERT_THRESHOLD", "85"))
ISSUE_CANDIDATE_ALERT_MIN_ARTICLES = int(os.getenv("ISSUE_CANDIDATE_ALERT_MIN_ARTICLES", "2"))
ISSUE_CANDIDATE_ALERT_LIMIT = int(os.getenv("ISSUE_CANDIDATE_ALERT_LIMIT", "3"))
ISSUE_CANDIDATE_ALERT_COOLDOWN_MINUTES = int(
    os.getenv("ISSUE_CANDIDATE_ALERT_COOLDOWN_MINUTES", "360")
)
ISSUE_CANDIDATE_DASHBOARD_LIMIT = int(os.getenv("ISSUE_CANDIDATE_DASHBOARD_LIMIT", "10"))
try:
    APP_TIMEZONE = ZoneInfo(os.getenv("NEWS_TIMEZONE", "Asia/Seoul"))
except ZoneInfoNotFoundError:
    # Fallback for Windows/Python installs without tzdata.
    APP_TIMEZONE = timezone(timedelta(hours=9))

CATEGORY_LABELS = {
    "general": "종합",
    "politics": "정치",
    "war": "전쟁·안보",
    "economy": "경제",
    "entertainment": "연예",
    "disaster": "재난",
    "crime": "범죄",
}

ENTERTAINMENT_STRONG_TERMS = [
    "배우", "가수", "아이돌", "연예", "앨범", "컴백", "신곡", "드라마", "영화", "예능",
    "열애", "결혼", "이혼", "전속계약", "방송인", "운동선수", "감독", "인플루언서",
    "actor", "actress", "singer", "idol", "album", "comeback", "drama", "movie",
    "dating", "marriage", "divorce", "agency", "broadcaster", "athlete", "coach",
]

CIVIC_PUBLIC_TERMS = [
    "시", "군", "구", "시장", "도지사", "시의회", "도의회", "정부", "부처", "공사", "공단",
    "교육청", "경찰", "법원", "검찰", "병원", "학교", "발전시설", "태양광", "사업", "추진",
    "계획", "입장", "행정", "정책", "복구", "대피", "통제",
    "city", "government", "ministry", "police", "court", "hospital", "school", "mayor",
    "governor", "solar", "plant", "facility", "project", "administration", "policy",
]

CATEGORY_RULES = {
    "정치": [
        "president", "election", "parliament", "cabinet", "summit", "sanction", "campaign", "party",
        "minister", "primary", "congress", "senate", "white house", "diplomacy",
        "대통령", "선거", "국회", "정상회담", "정당", "후보", "공천", "경선", "총리", "외교",
        "당선", "출마", "지명", "장관", "청문회", "여야",
    ],
    "전쟁·안보": [
        "war", "missile", "drone", "attack", "troops", "airstrike", "ceasefire", "military", "defense",
        "security", "strike", "terror", "hostage", "border", "nuclear", "military aid", "defense ministry",
        "미사일", "드론", "공습", "휴전", "군사", "국방", "안보", "테러", "국경", "핵", "확전",
        "교전", "폭격", "군대", "전황",
    ],
    "경제": [
        "inflation", "fed", "interest rate", "gdp", "recession", "stocks", "market", "earnings",
        "consumption", "consumer", "price", "rate cut", "consumer sentiment", "retail sales",
        "bond yields", "oil prices", "trade deficit", "exchange rate", "nasdaq", "dow", "factory",
        "bond", "yield", "treasury", "kospi", "kosdaq", "closing bell", "benchmark index", "tariff",
        "물가", "금리", "환율", "증시", "실적", "경제", "소비", "고용", "배당", "주가", "유가",
        "수출", "수입", "무역", "적자", "성장률", "침체", "소비심리", "코스피", "코스닥", "국고채",
        "채권", "국채", "장마감", "마감", "관세",
    ],
    "연예": [
        "actor", "actress", "singer", "idol", "agency", "album", "comeback", "athlete", "coach",
        "broadcaster", "influencer", "lecturer", "dating", "marriage", "divorce", "scandal", "contract",
        "transfer", "retire", "award", "record", "debut", "cast", "return", "lawsuit", "apology",
        "controversy", "wedding", "engagement", "boyfriend", "girlfriend", "tour", "box office",
        "streaming", "fan meeting", "concert", "music video", "drama series", "reality show",
        "variety show", "season premiere", "record deal", "agency statement", "guest appearance",
        "배우", "가수", "아이돌", "소속사", "앨범", "컴백", "선수", "감독", "방송인", "강사",
        "열애", "결혼", "이혼", "논란", "전속계약", "이적", "은퇴", "수상", "기록", "복귀",
        "고소", "사과", "출연", "예능", "드라마", "영화", "팬미팅", "콘서트", "음원",
    ],
    "재난": [
        "wildfire", "fire", "flood", "heavy rain", "downpour", "typhoon", "earthquake", "quake",
        "landslide", "collapse", "sinkhole", "blackout", "outage", "evacuation", "rescue", "disaster",
        "storm", "aftershock", "tsunami", "eruption", "heat wave", "cold wave", "snowstorm",
        "산불", "화재", "홍수", "폭우", "호우", "태풍", "지진", "산사태", "붕괴", "싱크홀",
        "정전", "대피", "구조", "재난", "폭염", "한파", "폭설", "침수", "피해", "복구",
        "통제", "실종", "이재민", "유실", "누출", "연기",
    ],
    "범죄": [
        "murder", "killing", "stabbing", "robbery", "sexual assault", "rape", "drug", "narcotics",
        "fraud", "scam", "theft", "assault", "arrest", "detention", "suspect", "indictment",
        "prosecution", "raid", "police investigation", "charged with", "burglary", "embezzlement",
        "kidnapping", "extortion", "smuggling", "gang", "homicide",
        "살인", "흉기", "강도", "성범죄", "강간", "마약", "사기", "절도", "폭행", "체포",
        "구속", "용의자", "수사", "기소", "압수수색", "횡령", "납치", "협박", "밀수", "조직폭력",
        "방화", "피의자", "송치", "검거", "입건",
    ],
    "종합": [],
}

COUNTRY_RULES = [
    {"code": "KR", "label": "대한민국", "region": "동아시아", "terms": ["south korea", "korea", "seoul", "한국", "서울"]},
    {"code": "KP", "label": "북한", "region": "동아시아", "terms": ["north korea", "pyongyang", "북한", "평양"]},
    {"code": "US", "label": "미국", "region": "북미", "terms": ["united states", "u.s.", "usa", "washington", "new york", "미국"]},
    {"code": "CN", "label": "중국", "region": "동아시아", "terms": ["china", "beijing", "shanghai", "중국", "베이징"]},
    {"code": "JP", "label": "일본", "region": "동아시아", "terms": ["japan", "tokyo", "osaka", "일본", "도쿄"]},
    {"code": "RU", "label": "러시아", "region": "유럽", "terms": ["russia", "moscow", "kremlin", "러시아"]},
    {"code": "UA", "label": "우크라이나", "region": "유럽", "terms": ["ukraine", "kyiv", "ukrainian", "우크라이나"]},
    {"code": "GB", "label": "영국", "region": "유럽", "terms": ["united kingdom", "britain", "england", "london", "영국"]},
    {"code": "FR", "label": "프랑스", "region": "유럽", "terms": ["france", "paris", "프랑스"]},
    {"code": "DE", "label": "독일", "region": "유럽", "terms": ["germany", "berlin", "독일"]},
    {"code": "IL", "label": "이스라엘", "region": "중동", "terms": ["israel", "jerusalem", "이스라엘"]},
    {"code": "PS", "label": "팔레스타인", "region": "중동", "terms": ["palestine", "gaza", "팔레스타인", "가자"]},
    {"code": "WORLD", "label": "국제", "region": "해외", "terms": []},
]

URGENCY_RULES = [
    {"label": "속보 표현", "boost": 6, "terms": ["breaking", "urgent", "exclusive", "속보", "긴급"]},
    {"label": "안보 키워드", "boost": 5, "terms": ["missile", "attack", "airstrike", "ceasefire", "미사일", "공습", "휴전"]},
    {"label": "정치 키워드", "boost": 4, "terms": ["president", "election", "summit", "대통령", "선거", "정상회담"]},
    {"label": "경제 키워드", "boost": 4, "terms": ["interest rate", "inflation", "gdp", "fed", "금리", "물가", "환율", "실적"]},
    {"label": "재난 키워드", "boost": 4, "terms": ["wildfire", "earthquake", "flood", "evacuation", "산불", "지진", "홍수", "대피"]},
    {"label": "범죄 키워드", "boost": 4, "terms": ["murder", "arrest", "investigation", "살인", "체포", "수사", "구속"]},
]

SOURCE_TRUST_SCORES = {
    "Yonhap Latest": 36,
    "The Korea Herald National": 30,
    "Maeil Business Economy": 29,
    "Chosun Entertainment": 22,
    "Reuters World": 39,
    "AP Top News": 38,
    "BBC World": 36,
    "CNBC Economy": 31,
    "The Guardian World": 34,
    "TMZ Entertainment": 18,
}

TRUST_HELP = [
    "출처 기본점수: 통신사·공식기관·주요 언론사가 유리합니다.",
    "직접성 신호: 공식 발표·성명·브리핑·공시·직접 인용이 있으면 가점됩니다.",
    "정보 밀도: 숫자·국가 맥락·요약 분량이 충분하면 가점됩니다.",
    "리스크 신호: 루머·미확인·가십 표현이 있으면 감점됩니다.",
]

URGENCY_HELP = [
    "긴급 기사는 긴급 점수 14점 이상으로 보입니다.",
    "기본 소스 우선순위에 정치·안보·경제·재난·범죄 키워드, 속보 표현을 합산합니다.",
    "화면에는 기사별 긴급 근거를 칩으로 표시합니다.",
    "번역 절약: 기사 전체 대신 핵심 요약 1~2문장만 번역합니다.",
]

ISSUE_CANDIDATE_HELP = [
    f"이슈 후보는 지금 시각 기준 최근 {ISSUE_CANDIDATE_WINDOW_HOURS}시간 기사만 반영합니다.",
    "중복 보도 수, 서로 다른 출처 수, 긴급도, 신뢰도, 최신성을 합산해 후보를 뽑습니다.",
    f"텔레그램 이슈 후보 알림은 점수 {ISSUE_CANDIDATE_ALERT_THRESHOLD}점 이상, 중복 기사 {ISSUE_CANDIDATE_ALERT_MIN_ARTICLES}건 이상일 때 보냅니다.",
]

ISSUE_CATEGORY_OPTIONS = [
    {"value": "정치", "label": "정치"},
    {"value": "전쟁·안보", "label": "전쟁·안보"},
    {"value": "경제", "label": "경제"},
    {"value": "연예", "label": "연예"},
    {"value": "재난", "label": "재난"},
    {"value": "범죄", "label": "범죄"},
    {"value": "종합", "label": "일반 이슈"},
]

ENTERTAINMENT_SIGNAL_RULES = [
    {"label": "신작·복귀", "boost": 14, "terms": ["comeback", "album", "single", "debut", "cast", "return", "복귀", "컴백", "신곡", "앨범", "출연", "활동"]},
    {"label": "관계 변화", "boost": 18, "terms": ["dating", "marriage", "divorce", "breakup", "열애", "결혼", "이혼", "결별"]},
    {"label": "커리어 변화", "boost": 13, "terms": ["contract", "transfer", "agency", "retire", "award", "record", "이적", "전속계약", "은퇴", "수상", "기록"]},
    {"label": "논란·사건", "boost": 20, "terms": ["scandal", "controversy", "apology", "lawsuit", "police", "논란", "고소", "사과", "수사", "법정"]},
    {"label": "화제성 인물", "boost": 9, "terms": ["actor", "actress", "idol", "singer", "athlete", "coach", "broadcaster", "influencer", "lecturer", "배우", "가수", "아이돌", "선수", "감독", "방송인", "강사"]},
    {"label": "스포츠 화제", "boost": 12, "terms": ["goal", "final", "medal", "champion", "league", "transfer fee", "득점", "우승", "메달", "챔피언", "리그", "이적료"]},
    {"label": "방송·예능 화제", "boost": 10, "terms": ["variety", "rating", "host", "episode", "예능", "시청률", "mc", "회차", "특별출연"]},
    {"label": "영문 관계 화제", "boost": 14, "terms": ["wedding", "engagement", "relationship", "boyfriend", "girlfriend"]},
    {"label": "영문 복귀 화제", "boost": 12, "terms": ["tour", "album", "comeback", "box office", "season return"]},
    {"label": "영문 논란 화제", "boost": 16, "terms": ["controversy", "backlash", "lawsuit", "investigation", "agency statement"]},
    {"label": "영문 결혼·열애 보도", "boost": 16, "terms": ["wedding announcement", "engaged", "married", "relationship reveal", "dating rumor"]},
    {"label": "영문 신작·복귀 보도", "boost": 12, "terms": ["music video", "drama series", "season premiere", "concert tour", "fan meeting"]},
    {"label": "영문 방송·출연 화제", "boost": 11, "terms": ["guest appearance", "talk show", "reality show", "variety show", "tv host"]},
    {"label": "영문 스포츠 화제", "boost": 12, "terms": ["match winner", "trade rumor", "draft pick", "injury update", "championship run"]},
    {"label": "영문 이미지·여론 화제", "boost": 13, "terms": ["public apology", "fan backlash", "image hit", "sponsorship", "brand deal"]},
]

GENERAL_SIGNAL_RULES = [
    {"label": "생활 밀착", "boost": 16, "terms": ["consumer", "refund", "part-time", "delivery", "rent", "price", "알바", "배상", "환불", "물가", "주거", "소비자"]},
    {"label": "분노·충격", "boost": 18, "terms": ["violence", "assault", "abuse", "fraud", "theft", "juvenile", "폭행", "폭력", "갑질", "사기", "절도", "촉법소년"]},
    {"label": "판결·제도 논쟁", "boost": 16, "terms": ["court", "sentence", "ruling", "law", "policy", "판결", "징역", "처벌", "법원", "제도", "정책"]},
    {"label": "공감·훈훈", "boost": 12, "terms": ["rescue", "donation", "kindness", "heartwarming", "구조", "기부", "선행", "감동", "훈훈", "미담"]},
    {"label": "황당·화제", "boost": 11, "terms": ["viral", "online", "community", "bizarre", "화제", "온라인", "커뮤니티", "황당", "영상", "sns"]},
    {"label": "소비자 갈등", "boost": 14, "terms": ["complaint", "customer", "boycott", "cancel", "민원", "불만", "불매", "카페", "프랜차이즈", "서비스"]},
    {"label": "청소년·학교 이슈", "boost": 14, "terms": ["student", "school", "teen", "youth", "학생", "학교", "청소년", "지도부", "학폭", "교실"]},
    {"label": "직장·알바 이슈", "boost": 13, "terms": ["workplace", "salary", "wage", "shift", "직장", "월급", "급여", "근무", "알바", "퇴사"]},
    {"label": "사건·범죄 이슈", "boost": 15, "terms": ["police investigation", "arrested", "charged with", "violent incident", "fraud case", "수사", "체포", "입건", "사건", "범죄"]},
    {"label": "판결·배상 이슈", "boost": 15, "terms": ["damages award", "civil ruling", "court compensation", "sentenced to", "legal dispute", "배상금", "민사판결", "법적분쟁", "선고"]},
    {"label": "훈훈·미담 이슈", "boost": 10, "terms": ["rescued", "donated", "heroic act", "community support", "heartwarming story", "구조됐다", "기부했다", "영웅적", "지역사회 지원"]},
    {"label": "영문 생활 갈등", "boost": 12, "terms": ["refund", "complaint", "customer", "delivery", "part-time worker"]},
    {"label": "영문 판결 이슈", "boost": 14, "terms": ["court", "ruling", "sentence", "trial", "compensation"]},
    {"label": "영문 바이럴 화제", "boost": 10, "terms": ["viral", "online backlash", "community post", "social media"]},
    {"label": "영문 소비자 분쟁", "boost": 14, "terms": ["consumer complaint", "refund dispute", "delivery issue", "franchise dispute", "service failure"]},
    {"label": "영문 직장·알바 이슈", "boost": 13, "terms": ["workplace dispute", "wage theft", "labor complaint", "part-time worker", "shift abuse"]},
    {"label": "영문 청소년·학교 이슈", "boost": 13, "terms": ["school violence", "teen suspect", "juvenile case", "school complaint", "student discipline"]},
    {"label": "영문 사건·범죄 이슈", "boost": 15, "terms": ["police investigation", "arrested", "charged with", "violent incident", "fraud case"]},
    {"label": "영문 판결·배상 이슈", "boost": 15, "terms": ["damages award", "civil ruling", "court compensation", "sentenced to", "legal dispute"]},
    {"label": "영문 훈훈·미담 이슈", "boost": 10, "terms": ["rescued", "donated", "heroic act", "community support", "heartwarming story"]},
    {"label": "영문 황당·바이럴 이슈", "boost": 11, "terms": ["bizarre case", "viral clip", "internet uproar", "unexpected scene", "community outrage"]},
]

DISASTER_SIGNAL_RULES = [
    {"label": "자연재난", "boost": 18, "terms": ["wildfire", "flood", "heavy rain", "typhoon", "earthquake", "산불", "홍수", "폭우", "태풍", "지진"]},
    {"label": "사회재난", "boost": 16, "terms": ["fire", "collapse", "blackout", "outage", "chemical leak", "화재", "붕괴", "정전", "누출", "폭발"]},
    {"label": "대피·통제", "boost": 12, "terms": ["evacuation", "shelter", "road closure", "대피", "통제", "대피령", "휴교"]},
    {"label": "복구·피해 확산", "boost": 10, "terms": ["recovery", "damage", "homes destroyed", "복구", "피해", "침수", "주택 피해", "시설 파손"]},
    {"label": "구조·실종", "boost": 11, "terms": ["rescue", "missing", "search operation", "구조", "실종", "수색"]},
]

CRIME_SIGNAL_RULES = [
    {"label": "강력범죄", "boost": 20, "terms": ["murder", "stabbing", "robbery", "sexual assault", "homicide", "살인", "흉기", "강도", "성범죄", "방화"]},
    {"label": "일반범죄", "boost": 15, "terms": ["fraud", "scam", "theft", "assault", "embezzlement", "사기", "절도", "폭행", "횡령", "협박"]},
    {"label": "수사 진행", "boost": 12, "terms": ["arrest", "detention", "investigation", "indictment", "raid", "체포", "구속", "수사", "기소", "압수수색"]},
    {"label": "재판·선고", "boost": 11, "terms": ["trial", "verdict", "sentence", "재판", "판결", "선고", "송치"]},
    {"label": "피해 확산", "boost": 10, "terms": ["victim", "multiple victims", "copycat", "피해자", "추가 피해", "연쇄"]},
]

ISSUE_RISK_TERMS = ["rumor", "unconfirmed", "sources say", "열애설", "루머", "미확인"]



ENTERTAINMENT_SIGNAL_RULES += [
    {"label": "스포츠 화제", "boost": 12, "terms": ["goal", "final", "medal", "champion", "league", "transfer fee", "득점", "우승", "메달", "챔피언", "리그", "이적료"]},
    {"label": "방송·예능 화제", "boost": 10, "terms": ["variety", "rating", "host", "episode", "예능", "시청률", "mc", "회차", "특별출연"]},
]

GENERAL_SIGNAL_RULES += [
    {"label": "소비자 갈등", "boost": 14, "terms": ["complaint", "customer", "boycott", "cancel", "민원", "불만", "불매", "카페", "프랜차이즈", "서비스"]},
    {"label": "청소년·학교 이슈", "boost": 14, "terms": ["student", "school", "teen", "youth", "학생", "학교", "청소년", "선도부", "학폭", "교실"]},
    {"label": "직장·알바 이슈", "boost": 13, "terms": ["workplace", "salary", "wage", "shift", "직장", "시급", "급여", "근무", "알바", "퇴사"]},
]



@dataclass(slots=True)
class SourceConfig:
    id: str
    name: str
    url: str
    kind: str
    country: str
    language: str
    category: str
    priority: int = 5
    poll_seconds: int = 300
    enabled: bool = True


@dataclass(slots=True)
class ArticleRecord:
    source_id: str
    source_name: str
    url: str
    original_title: str
    translated_title: str
    original_summary: str
    translated_summary: str
    language: str
    category_ko: str
    country_code: str
    country_label: str
    region_label: str
    mentioned_countries: list[str]
    published_at: datetime
    fetched_at: datetime
    urgency_score: int
    urgency_label: str
    urgency_reasons: list[str]
    trust_score: int
    trust_label: str
    trust_reasons: list[str]
    translation_status: str
    story_key: str
    metadata: dict[str, Any]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def today_key() -> str:
    return datetime.now(APP_TIMEZONE).date().isoformat()


def parse_datetime(value: str | None) -> datetime:
    if not value:
        return utc_now()
    try:
        normalized = value.replace("Z", "+00:00") if isinstance(value, str) else value
        parsed_iso = datetime.fromisoformat(normalized)
        return parsed_iso if parsed_iso.tzinfo else parsed_iso.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        pass
    try:
        parsed = parsedate_to_datetime(value)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError, IndexError):
        return utc_now()


def format_local_datetime(value: str | datetime | None) -> str:
    if isinstance(value, datetime):
        parsed = value
    else:
        parsed = parse_datetime(value)
    return parsed.astimezone(APP_TIMEZONE).strftime("%Y-%m-%d %H:%M:%S")


def load_sources() -> list[SourceConfig]:
    raw = json.loads(SOURCE_PATH.read_text(encoding="utf-8"))
    return [SourceConfig(**item) for item in raw if item.get("enabled", True)]


def term_matches(text: str, term: str) -> bool:
    lowered = text.lower()
    needle = term.lower().strip()
    if not needle:
        return False
    if re.search(r"[a-z]", needle):
        pattern = rf"(?<![a-z]){re.escape(needle)}(?![a-z])"
        return re.search(pattern, lowered) is not None
    return needle in lowered


def category_from_text(title: str, summary: str, source_category: str) -> tuple[str, list[str]]:
    default_category = CATEGORY_LABELS.get(source_category, "\uc885\ud569")
    combined = " ".join(filter(None, [title, summary]))
    title_text = title.lower()
    summary_text = summary.lower()
    best_category = default_category
    best_hits: list[str] = []
    best_score = -1
    score_map: dict[str, int] = {}
    for category_ko, terms in CATEGORY_RULES.items():
        title_hits = [term for term in terms if term_matches(title_text, term)]
        summary_hits = [term for term in terms if term_matches(summary_text, term)]
        unique_hits = list(dict.fromkeys([*title_hits, *summary_hits]))
        score = (len(set(title_hits)) * 3) + len(set(summary_hits))
        if category_ko == default_category and default_category != "\uc885\ud569":
            score += 1
        score_map[category_ko] = score
        if score > best_score:
            best_category = category_ko
            best_hits = unique_hits
            best_score = score
    if score_map.get("\uacbd\uc81c", 0) >= max(4, score_map.get("\uc815\uce58", 0)):
        economy_title_hits = [term for term in CATEGORY_RULES["\uacbd\uc81c"] if term_matches(title_text, term)]
        if economy_title_hits:
            return "\uacbd\uc81c", list(dict.fromkeys(economy_title_hits))
    if best_category == "\uc5f0\uc608":
        strong_ent = any(term_matches(combined, term) for term in ENTERTAINMENT_STRONG_TERMS)
        civic_public = any(term_matches(combined, term) for term in CIVIC_PUBLIC_TERMS)
        if civic_public and not strong_ent:
            return default_category, []
        if len(best_hits) < 2 and not strong_ent:
            return default_category, []
    return best_category, best_hits


def country_from_text(text: str, source_country: str) -> tuple[str, str, str, list[str]]:
    lowered = text.lower()
    matches: list[tuple[int, dict[str, Any]]] = []
    mentioned: list[str] = []
    for item in COUNTRY_RULES:
        count = sum(1 for term in item["terms"] if term and term.lower() in lowered)
        if count:
            matches.append((count, item))
            mentioned.append(item["label"])
    if matches:
        best = sorted(matches, key=lambda pair: pair[0], reverse=True)[0][1]
        return best["code"], best["label"], best["region"], sorted(set(mentioned))
    for item in COUNTRY_RULES:
        if item["code"] == source_country:
            return item["code"], item["label"], item["region"], [item["label"]]
    if source_country == "INTL":
        return "WORLD", "\uad6d\uc81c", "\ud574\uc678", []
    return source_country, source_country, "\uae30\ud0c0", []


def urgency_label(score: int) -> str:
    if score >= 18:
        return "\uae34\uae09"
    if score >= 14:
        return "\uc8fc\uc2dc"
    return "\uc77c\ubc18"


def urgency_from_text(text: str, base_priority: int, category_hits: list[str]) -> tuple[int, str, list[str]]:
    lowered = text.lower()
    score = base_priority
    reasons: list[str] = []
    if category_hits:
        score += min(len(category_hits), 3)
        reasons.append(f"\uce74\ud14c\uace0\ub9ac \uc77c\uce58 {len(category_hits)}\uac1c")
    for rule in URGENCY_RULES:
        hits = [term for term in rule["terms"] if term.lower() in lowered]
        if hits:
            score += rule["boost"]
            reasons.append(rule["label"])
    return score, urgency_label(score), reasons[:5]


def trust_label(score: int) -> str:
    if score >= 80:
        return "\ub192\uc74c"
    if score >= 60:
        return "\ubcf4\ud1b5"
    if score >= 40:
        return "\uc8fc\uc758"
    return "\uac80\uc99d \uc911"


def trust_from_article(
    source_name: str,
    source_url: str,
    title: str,
    summary: str,
    language: str,
    mentioned_countries: list[str],
) -> tuple[int, str, list[str]]:
    combined = f"{title} {summary}".lower()
    score = SOURCE_TRUST_SCORES.get(source_name, 24)
    reasons = [f"\ucd9c\ucc98 \uae30\ubcf8\uc810\uc218 {score}\uc810"]
    if any(token in source_url for token in ["reuters.com", "apnews.com", "bbc.", "yna.co.kr"]):
        score += 10
        reasons.append("\uc8fc\uc694 \ud1b5\uc2e0\uc0ac \ub610\ub294 \uacf5\uc2e0\ub825 \ub192\uc740 \ub9e4\uccb4")
    if any(term in combined for term in ["official", "statement", "announced", "\ubc1c\ud45c", "\uc131\uba85", "\uacf5\uc2dc"]):
        score += 12
        reasons.append("\uacf5\uc2dd \ubc1c\ud45c \ub610\ub294 \uc9c1\uc811 \uc778\uc6a9 \uc2e0\ud638")
    if any(term in combined for term in ["said", "reported", "\ubc1d\ud614\ub2e4", "\uc804\ud588\ub2e4", "\ub9d0\ud588\ub2e4"]):
        score += 6
        reasons.append("\uc778\uc6a9 \ub610\ub294 \ucde8\uc7ac \ubb38\uc7a5 \ud3ec\ud568")
    if any(char.isdigit() for char in combined):
        score += 5
        reasons.append("\uc218\uce58 \uc815\ubcf4 \ud3ec\ud568")
    if len(mentioned_countries) >= 2:
        score += 5
        reasons.append("\uad6d\uac00 \ub9e5\ub77d \ube44\uad50 \uac00\ub2a5")
    if any(term in combined for term in ["rumor", "unconfirmed", "sources say", "\ub8e8\uba38", "\ubbf8\ud655\uc778"]):
        score -= 18
        reasons.append("\ubbf8\ud655\uc778 \ub610\ub294 \ub8e8\uba38\uc131 \ud45c\ud604")
    if language.lower().startswith("en"):
        reasons.append("\uc6d0\ubb38 \uc5b8\uc5b4: \uc601\uc5b4")
    score = max(0, min(score, 100))
    return score, trust_label(score), reasons[:5]


def story_key(title: str, category_ko: str, country_code: str) -> str:
    normalized = " ".join(title.lower().split())
    return sha1(f"{category_ko}:{country_code}:{normalized}".encode("utf-8")).hexdigest()


def build_compact_summary(title: str, summary: str) -> str:
    cleaned = " ".join(summary.split())
    if not cleaned:
        return title
    parts = [part.strip() for part in re.split(r"[.!?。！？]\s*", cleaned) if part.strip()]
    picked: list[str] = []
    title_lower = title.lower().strip()
    for part in parts:
        if len(part) < 25:
            continue
        if part.lower().strip() == title_lower:
            continue
        if part not in picked:
            picked.append(part)
        if len(picked) == 2:
            break
    if not picked:
        compact = cleaned[:180].strip()
        return compact if compact.endswith(".") else f"{compact}."
    compact = ". ".join(picked)
    compact = compact[:220].strip()
    return compact if compact.endswith(".") else f"{compact}."


def slugify_filename(text: str, limit: int = 48) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9가-힣]+", "-", text).strip("-")
    cleaned = cleaned[:limit].strip("-")
    return cleaned or "brief"


def render_brief_markdown(article: dict[str, Any], brief: dict[str, Any], memo: str) -> str:
    related_titles = "\n".join(f"- {title}" for title in brief.get("related_titles", [])) or "- 없음"
    caution_points = "\n".join(f"- {item}" for item in brief.get("caution_points", [])) or "- 없음"
    hooks = "\n".join(f"- {item}" for item in brief.get("content_hooks", [])) or "- 없음"
    keywords = ", ".join(brief.get("keywords", [])) or "-"
    return (
        f"# {brief['selected_article']['title']}\n\n"
        f"- 출처: {brief['selected_article']['source_name']}\n"
        f"- 카테고리: {brief['selected_article']['category_ko']}\n"
        f"- 국가: {brief['selected_article']['country_label']}\n"
        f"- 원문: {brief['selected_article']['url']}\n"
        f"- 키워드: {keywords}\n\n"
        f"## 내 메모\n{memo or '-'}\n\n"
        f"## 핵심 요약\n{brief.get('core_summary', '-')}\n\n"
        f"## 왜 지금 중요한가\n{brief.get('why_now', '-')}\n\n"
        f"## 찬성·우호 반응 예상\n{brief.get('supportive_reaction', '-')}\n\n"
        f"## 반대·비판 반응 예상\n{brief.get('critical_reaction', '-')}\n\n"
        f"## 해외 반응 포인트\n{brief.get('international_reaction', '-')}\n\n"
        f"## 한국 독자 관점\n{brief.get('korean_audience_angle', '-')}\n\n"
        f"## 콘텐츠 포인트\n{hooks}\n\n"
        f"## 주의할 점\n{caution_points}\n\n"
        f"## 같이 보면 좋은 관련 기사\n{related_titles}\n"
    )


STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "into", "after", "amid",
    "over", "about", "more", "than", "will", "have", "has", "had", "says", "said",
    "today", "news", "world", "briefing", "update", "breaking", "exclusive", "urgent",
    "latest", "live", "just", "month", "months", "week", "weeks", "year", "years",
    "before", "during", "still", "could", "would", "should", "may", "might",
    "first", "second", "third", "told", "saying", "say", "report", "reported",
    "reports", "according", "official", "officials", "statement",
    "대한민국", "국제", "종합", "정치", "경제", "연예", "전쟁", "안보", "기사", "요약",
    "정부", "발표", "관련", "대한", "에서", "으로", "하는", "했다", "한다", "있다", "없는",
}

CATEGORY_RULES["정치"].extend(
    ["trump", "white house", "congress", "senate", "prime minister", "diplomacy"]
)
CATEGORY_RULES["전쟁·안보"].extend(
    ["ceasefire", "hostage", "border", "nuclear", "military aid", "troops", "defense ministry"]
)
CATEGORY_RULES["경제"].extend(
    ["consumer sentiment", "retail sales", "bond yields", "oil prices", "tariff", "trade deficit"]
)
CATEGORY_RULES["연예"].extend(
    [
        "wedding", "engagement", "boyfriend", "girlfriend", "tour", "box office", "streaming", "fan meeting",
        "concert", "fan event", "dating rumor", "wedding announcement", "relationship", "couple",
        "music video", "drama series", "tv host", "reality show", "variety show", "season premiere",
        "red carpet", "fashion week", "festival", "award show", "record deal", "agency statement",
        "cast member", "guest appearance", "returning season", "hall of fame", "injury update",
    ]
)

ENTERTAINMENT_SIGNAL_RULES += [
    {"label": "영문 관계 화제", "boost": 14, "terms": ["wedding", "engagement", "relationship", "boyfriend", "girlfriend"]},
    {"label": "영문 복귀 화제", "boost": 12, "terms": ["tour", "album", "comeback", "box office", "season return"]},
    {"label": "영문 논란 화제", "boost": 16, "terms": ["controversy", "backlash", "lawsuit", "investigation", "agency statement"]},
    {"label": "영문 결혼·열애 보도", "boost": 16, "terms": ["wedding announcement", "engaged", "married", "relationship reveal", "dating rumor"]},
    {"label": "영문 신작·복귀 보도", "boost": 12, "terms": ["music video", "drama series", "season premiere", "concert tour", "fan meeting"]},
    {"label": "영문 방송·출연 화제", "boost": 11, "terms": ["guest appearance", "talk show", "reality show", "variety show", "tv host"]},
    {"label": "영문 스포츠 스타 화제", "boost": 12, "terms": ["match winner", "trade rumor", "draft pick", "injury update", "championship run"]},
    {"label": "영문 이미지·여론 화제", "boost": 13, "terms": ["public apology", "fan backlash", "image hit", "sponsorship", "brand deal"]},
]

GENERAL_SIGNAL_RULES += [
    {"label": "영문 생활 갈등", "boost": 12, "terms": ["refund", "complaint", "customer", "delivery", "part-time worker"]},
    {"label": "영문 판결 이슈", "boost": 14, "terms": ["court", "ruling", "sentence", "trial", "compensation"]},
    {"label": "영문 온라인 화제", "boost": 10, "terms": ["viral", "online backlash", "community post", "social media"]},
    {"label": "영문 소비자 분쟁", "boost": 14, "terms": ["consumer complaint", "refund dispute", "delivery issue", "franchise dispute", "service failure"]},
    {"label": "영문 직장·알바 이슈", "boost": 13, "terms": ["workplace dispute", "wage theft", "labor complaint", "part-time worker", "shift abuse"]},
    {"label": "영문 청소년·학교 이슈", "boost": 13, "terms": ["school violence", "teen suspect", "juvenile case", "school complaint", "student discipline"]},
    {"label": "영문 사건·범죄 이슈", "boost": 15, "terms": ["police investigation", "arrested", "charged with", "violent incident", "fraud case"]},
    {"label": "영문 판결·배상 이슈", "boost": 15, "terms": ["damages award", "civil ruling", "court compensation", "sentenced to", "legal dispute"]},
    {"label": "영문 훈훈·미담 이슈", "boost": 10, "terms": ["rescued", "donated", "heroic act", "community support", "heartwarming story"]},
    {"label": "영문 황당·바이럴 이슈", "boost": 11, "terms": ["bizarre case", "viral clip", "internet uproar", "unexpected scene", "community outrage"]},
]


def extract_keywords(text: str, limit: int = 6) -> list[str]:
    tokens = re.findall(r"[A-Za-z][A-Za-z\-']{2,}|[가-힣]{2,}", text)
    scored: dict[str, int] = {}
    for token in tokens:
        key = token.lower()
        if key in STOPWORDS:
            continue
        scored[key] = scored.get(key, 0) + 1
    ranked = sorted(scored.items(), key=lambda item: (-item[1], item[0]))
    return [token for token, _ in ranked[:limit]]


def reaction_template(category_ko: str) -> tuple[str, str]:
    if category_ko == "정치":
        return (
            "정책 방향이나 외교 호흡을 지지하는 층은 필요한 조치로 볼 가능성이 큽니다.",
            "정치적 이득과 부작용을 우려하는 층은 표현 수위와 실제 효과를 비판적으로 볼 수 있습니다.",
        )
    if category_ko == "경제":
        return (
            "시장 안정과 경기 회복 기대를 보는 층은 긍정적 신호로 받아들일 수 있습니다.",
            "물가와 체감경기를 중시하는 층은 생활 부담이 더 커질 수 있다고 볼 수 있습니다.",
        )
    if category_ko == "전쟁·안보":
        return (
            "안보 위협을 크게 보는 층은 경계 강화가 불가피하다고 볼 가능성이 큽니다.",
            "확전 위험과 외교 실패 가능성을 우려하는 층은 더 신중한 대응을 요구할 수 있습니다.",
        )
    if category_ko == "연예":
        return (
            "팬층과 호의적인 대중은 당사자 설명과 활동 흐름을 더 지켜보자는 반응을 보일 수 있습니다.",
            "비판적인 층은 이미지 소비와 피로감을 문제 삼으며 차갑게 반응할 수 있습니다.",
        )
    if category_ko == "재난":
        return (
            "현장 대응과 복구가 빠르게 이뤄지길 바라는 층은 행정·구조 대응의 속도와 실효성에 주목할 수 있습니다.",
            "대응 지연이나 안전관리 부실을 우려하는 층은 예방 실패와 후속 책임을 강하게 따질 수 있습니다.",
        )
    if category_ko == "범죄":
        return (
            "엄정 대응을 요구하는 층은 신속한 수사와 강한 처벌이 필요하다고 볼 가능성이 큽니다.",
            "절차와 인권을 중시하는 층은 과열된 여론 재판과 과잉 해석을 경계할 수 있습니다.",
        )
    return (
        "사안을 필요한 변화로 보는 층은 후속 조치에 기대를 걸 수 있습니다.",
        "우려 층은 맥락 부족과 정확성, 후폭풍 가능성을 짚을 수 있습니다.",
    )


def contains_any_term(text: str, terms: list[str]) -> bool:
    return any(term_matches(text, term) for term in terms)


def story_articles(selected: dict[str, Any], related_articles: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    seen_ids: set[Any] = set()
    for item in [selected, *related_articles]:
        item_id = item.get("id")
        dedupe_key = item_id if item_id is not None else item.get("url")
        if dedupe_key in seen_ids:
            continue
        seen_ids.add(dedupe_key)
        merged.append(item)
    return merged


def detect_story_context(category_ko: str, text: str) -> str:
    if category_ko == "정치" and contains_any_term(
        text, ["선거", "경선", "공천", "정당", "대통령", "election", "primary", "campaign", "party"]
    ):
        return "politics_election"
    if category_ko == "경제" and contains_any_term(
        text, ["소비심리", "consumer confidence", "confidence", "소비", "지수", "체감경기"]
    ):
        return "economy_sentiment"
    if category_ko == "경제" and contains_any_term(
        text, ["물가", "inflation", "금리", "interest rate", "fed", "환율", "유가", "oil"]
    ):
        return "economy_prices"
    if category_ko == "경제" and contains_any_term(
        text, ["실적", "earnings", "투자", "공장", "수출", "사업", "리스크", "strategy"]
    ):
        return "economy_corporate"
    if category_ko == "연예" and contains_any_term(
        text, ["열애", "결혼", "이혼", "결별", "dating", "marriage", "divorce", "breakup"]
    ):
        return "ent_relationship"
    if category_ko == "연예" and contains_any_term(
        text, ["논란", "사과", "고소", "수사", "apology", "controversy", "lawsuit", "police"]
    ):
        return "ent_scandal"
    if category_ko == "연예" and contains_any_term(
        text, ["컴백", "앨범", "신곡", "드라마", "예능", "출연", "comeback", "album", "cast", "debut"]
    ):
        return "ent_comeback"
    if category_ko == "재난" and contains_any_term(
        text, ["산불", "홍수", "폭우", "태풍", "지진", "wildfire", "flood", "heavy rain", "typhoon", "earthquake"]
    ):
        return "disaster_natural"
    if category_ko == "재난" and contains_any_term(
        text, ["화재", "붕괴", "정전", "누출", "폭발", "fire", "collapse", "blackout", "outage", "chemical leak"]
    ):
        return "disaster_social"
    if category_ko == "범죄" and contains_any_term(
        text, ["살인", "흉기", "강도", "성범죄", "murder", "stabbing", "robbery", "sexual assault"]
    ):
        return "crime_violent"
    if category_ko == "범죄" and contains_any_term(
        text, ["체포", "구속", "수사", "기소", "압수수색", "arrest", "detention", "investigation", "indictment", "raid"]
    ):
        return "crime_investigation"
    if category_ko in {"정치", "전쟁·안보"} and contains_any_term(text, ["트럼프", "trump"]) and contains_any_term(
        text, ["이란", "iran", "전쟁", "war", "휴전", "ceasefire", "종전"]
    ):
        return "trump_war"
    if category_ko == "종합" and contains_any_term(
        text, ["배상", "환불", "소비자", "알바", "complaint", "customer", "refund", "part-time", "boycott"]
    ):
        return "general_consumer"
    if category_ko == "종합" and contains_any_term(
        text, ["촉법소년", "폭행", "절도", "경찰", "juvenile", "violence", "assault", "theft", "police"]
    ):
        return "general_crime"
    if category_ko == "종합" and contains_any_term(
        text, ["판결", "법원", "징역", "처벌", "court", "ruling", "sentence", "law"]
    ):
        return "general_court"
    if category_ko == "종합" and contains_any_term(
        text, ["구조", "기부", "미담", "훈훈", "rescue", "donation", "heartwarming", "kindness"]
    ):
        return "general_heartwarming"
    return "generic"


def contextual_why_now(
    category_ko: str,
    context_key: str,
    anchor: str,
    article_count: int,
    source_count: int,
    urgency_score: int,
    trust_score: int,
) -> str:
    if context_key == "trump_war":
        return (
            "\ud2b8\ub7fc\ud504\uac00 '\uace7 \ub05d\ub09c\ub2e4'\ub294 \uba54\uc2dc\uc9c0\ub97c \ubc18\ubcf5\ud558\ub294\ub370\ub3c4 \uc804\ud669\uacfc \ud611\uc0c1 \uc9c4\uc804\uc740 \ub530\ub85c \uc6c0\uc9c1\uc774\uace0 \uc788\uc5b4, "
            "\ub9d0\uacfc \ud604\uc2e4 \uc0ac\uc774\uc758 \uac04\uadf9\uc774 \ucee4\uc84c\ub2e4\ub294 \uc9c0\uc801\uc774 \ubd99\uace0 \uc788\uc2b5\ub2c8\ub2e4. \uc804\uc7c1\uc774 \uae38\uc5b4\uc9c8\uc218\ub85d \uc9c0\ub3c4\uc790 "
            "\uba54\uc2dc\uc9c0\uc758 \uc2e0\ub8b0\ub3c4, \ubbf8\uad6d \ub0b4 \uc815\uce58 \ubd80\ub2f4, \ub3d9\ub9f9\uad6d \ubd88\uc548\uc774 \ud568\uaed8 \ucee4\uc9c0\uae30 \ub54c\ubb38\uc5d0 \uc774 \ubc1c\uc5b8\uc774 \ub2e4\uc2dc \uc8fc\ubaa9\ubc1b\ub294 \uac81\ub2c8\ub2e4."
        )
    if context_key == "politics_election":
        return (
            f"{anchor} \uc774\uc288\ub294 \ub2e8\uc21c \uc77c\uc815 \ub274\uc2a4\uac00 \uc544\ub2c8\ub77c \uc9c4\uc601 \uc8fc\ub3c4\uad8c, \ud6c4\ubcf4 \uad50\ud1b5\uc815\ub9ac, \uc9c0\uc9c0\uce35 \uacb0\uc9d1\uc744 \uac74\ub4dc\ub9ac\ub294 \uc2dc\uc810\uacfc \ubb3c\ub824 \uc788\uc2b5\ub2c8\ub2e4. "
            f"\uad00\ub828 \ubcf4\ub3c4 {article_count}\uac74, \ucd9c\ucc98 {source_count}\uacf3\uc774 \ubd99\uc73c\uba74\uc11c '\ub204\uac00 \uc774\ub4dd\uc744 \ubcf4\uace0 \ub204\uac00 \ubc00\ub9ac\ub294\uac00'\ub97c \ub458\ub7ec\uc2fc \ud574\uc11d \uacbd\uc7c1\uc774 \ucee4\uc9c0\uace0 \uc788\uc2b5\ub2c8\ub2e4."
        )
    if context_key == "economy_sentiment":
        return (
            f"{anchor} \uc774\uc288\ub294 \uc22b\uc790 \ud558\ub098\ub85c \ub05d\ub098\ub294 \ubb38\uc81c\uac00 \uc544\ub2c8\ub77c \uc2e4\uc81c \uccb4\uac10 \uacbd\uae30\uc640 \uc18c\ube44 \uc704\ucd95 \uc2e0\ud638\ub97c \uac19\uc774 \uac74\ub4dc\ub9ac\uae30 \ub54c\ubb38\uc5d0 \uc8fc\ubaa9\ubc1b\ub294 \uac81\ub2c8\ub2e4. "
            "\uacbd\uae30 \uae30\ub300\ubcf4\ub2e4 \uacc4\uc18d \ub3d4\ud654\ub41c \uc2ec\ub9ac\uac00 \ud655\uc778\ub418\uba74, \uc815\ubd80 \uc815\ucc45\u00b7\uae08\ub9ac \uc804\ub9dd\u00b7\ubbfc\uac04 \uc9c0\ucd9c\uc5d0 \ub300\ud55c \ubd88\uc548\uc774 \ud568\uaed8 \ucee4\uc9d1\ub2c8\ub2e4."
        )
    if context_key == "economy_prices":
        return (
            f"{anchor} \uc774\uc288\ub294 \ubb3c\uac00\u00b7\uae08\ub9ac\u00b7\uc720\uac00\u00b7\ud658\uc728 \uac19\uc740 \uc2e4\uc0dd\ud65c \ubcc0\uc218\ub97c \ubc14\ub85c \uac74\ub4dc\ub9ac\uae30 \ub54c\ubb38\uc5d0 \ud30c\uc7a5\ub825\uc774 \ud07d\ub2c8\ub2e4. "
            "\uc22b\uc790\ub294 \uc804\ubb38\uac00 \ub17c\uc7c1\uc744 \ubd80\ub974\uc9c0\ub9cc, \ub300\uc911\uc740 '\ub0b4 \uc8fc\uba38\ub2c8\uc5d0 \ubb34\uc2a8 \uc601\ud5a5\uc774 \uc624\ub098'\ub97c \uac00\uc7a5 \uba3c\uc800 \ubcf4\uae30 \ub54c\ubb38\uc5d0 \uc774\uc288\uac00 \ube60\ub974\uac8c \ucee4\uc9d1\ub2c8\ub2e4."
        )
    if context_key == "economy_corporate":
        return (
            f"{anchor} \uc774\uc288\ub294 \ud55c \uae30\uc5c5\uc758 \ubc1c\ud45c\uc5d0 \uadf8\uce58\uc9c0 \uc54a\uace0 \uc55e\uc73c\ub85c\uc758 \ud22c\uc790, \uace0\uc6a9, \uc0b0\uc5c5 \uc804\ub7b5\uc744 \uc5b4\ub5bb\uac8c \ubd10\uc57c \ud558\ub294\uc9c0 \uae30\uc900\uc810\uc774 \ub41c\ub2e4\ub294 \uc810\uc5d0\uc11c \uc8fc\ubaa9\ubc1b\uc2b5\ub2c8\ub2e4. "
            "\uc2dc\uc7a5\uc740 \ub9d0 \uc790\uccb4\ubcf4\ub2e4 \uc2e4\uc81c \uc2e4\uc801\uacfc \ud6c4\uc18d \ud589\ub3d9\uc774 \ub4a4\ub530\ub97c\uc9c0\ub97c \ubcf4\uace0 \uc788\uc2b5\ub2c8\ub2e4."
        )
    if context_key == "ent_relationship":
        return (
            f"{anchor} \uc774\uc288\ub294 \ub2e8\uc21c \uc0ac\uc0dd\ud65c \ud654\uc81c\uac00 \uc544\ub2c8\ub77c \uc774\ubbf8\uc9c0, \ud32c\ub364, \uad11\uace0\u00b7\ud65c\ub3d9 \uc77c\uc815\uc5d0 \uae4c\uc9c0 \uc601\ud5a5\uc744 \uc904 \uc218 \uc788\uc5b4 \ube60\ub974\uac8c \ud655\uc0b0\ub429\ub2c8\ub2e4. "
            "\ud655\uc778\ub41c \uc0ac\uc2e4\uacfc \ucd94\uc815\uc131 \ud654\uc81c\uac00 \uc11e\uc774\ub294 \uc21c\uac04 \ubc18\uc751\uc774 \uac00\ud30c\ub974\uac8c \uac08\ub9ac\ub294 \ud0c0\uc785\uc785\ub2c8\ub2e4."
        )
    if context_key == "ent_scandal":
        return (
            f"{anchor} \uc774\uc288\ub294 \uc0c1\ud669 \uc790\uccb4\ubcf4\ub2e4 '\ud574\uba85\uc774 \ub9dd\uc124\uc5c6\uc774 \ub098\uc654\ub294\uc9c0', '\uc2e4\uc81c \ucc45\uc784\uc774 \ub530\ub974\ub294\uc9c0' \uc5ec\ubd80\uac00 \ud575\uc2ec\uc785\ub2c8\ub2e4. "
            "\ud55c\ubc88 \uc774\ubbf8\uc9c0 \ud0c0\uaca9\uc774 \uc624\uba74 \ud65c\ub3d9\u00b7\uc2a4\ud3f0\uc11c\u00b7\ud32c \ubc18\uc751\uc774 \uc5f0\uc1c4\uc801\uc73c\ub85c \uc6c0\uc9c1\uc774\uae30 \ub54c\ubb38\uc5d0 \ud654\uc81c\uc131\uc774 \ud06c\uac8c \ubd99\ub294 \uac81\ub2c8\ub2e4."
        )
    if context_key == "ent_comeback":
        return (
            f"{anchor} \uc774\uc288\ub294 \uc2e0\uc791 \ubc1c\ud45c \uc790\uccb4\ubcf4\ub2e4 '\uc815\ub9d0 \ud750\ub984\uc744 \ubc14\uafb8\ub294 \ubcf5\uadc0\uc778\uac00', '\ud654\uc81c\uc131\ub9cc \ud070 \ud64d\ubcf4\uc778\uac00' \ub97c \ub458\ub7ec\uc2fc \ud3c9\uac00\uac00 \ubd99\uac8c \ub418\ub294 \uc720\ud615\uc785\ub2c8\ub2e4. "
            "\ud32c \uae30\ub300\uce58\uc640 \ub300\uc911 \ubc18\uc751 \uc0ac\uc774\uc758 \uac04\uadf9\uc774 \ud06c\uba74 \uc774\uc288\uac00 \ub354 \ud06c\uac8c \ubd80\uac01\ub429\ub2c8\ub2e4."
        )
    if context_key == "general_consumer":
        return (
            f"{anchor} \uc774\uc288\ub294 '\ub0b4\uac00 \ub2f9\ud558\uba74 \uc5b4\ub5bb\uac8c \ud560 \uac74\ub370' \ub77c\ub294 \uc0dd\ud65c \ubc00\ucc29\ud615 \ubd84\ub178\ub97c \ubd80\ub974\uae30 \uc27d\uc2b5\ub2c8\ub2e4. "
            "\ud55c \uac00\uc9c0 \uc0ac\uac74\uc774 \ube60\ub974\uac8c \ud37c\uc9c0\ub294 \uc774\uc720\ub294 \uc18c\ube44\uc790 \uad8c\ub9ac, \uc790\uc601\uc5c5\u00b7\uc54c\ubc14 \ud604\uc2e4, \uae30\uc5c5 \ucc45\uc784 \ubb38\uc81c\ub97c \ud55c\ubc88\uc5d0 \uac74\ub4dc\ub9ac\uae30 \ub54c\ubb38\uc785\ub2c8\ub2e4."
        )
    if context_key == "general_crime":
        return (
            f"{anchor} \uc774\uc288\ub294 \ub2e8\uc21c \uc0ac\uac74\ubcf4\ub2e4 \uce58\uc548, \ucc98\ubc8c \uc218\uc704, \uccad\uc18c\ub144 \uc81c\ub3c4 \uac19\uc740 \uad6c\uc870\uc801 \ub17c\uc7c1\uc73c\ub85c \ubc88\uc9c0\uae30 \uc27d\uc2b5\ub2c8\ub2e4. "
            "\ub300\uc911\uc740 \uac1c\ubcc4 \uc0ac\uac74\uc758 \ud2b9\uc218\uc131\ubcf4\ub2e4 '\uc65c \uc774\ub7f0 \uc77c\uc774 \ubc18\ubcf5\ub418\ub098'\ub97c \ubb3b\uae30 \ub54c\ubb38\uc5d0 \ud30c\uae09\ub825\uc774 \ud07d\ub2c8\ub2e4."
        )
    if context_key == "general_court":
        return (
            f"{anchor} \uc774\uc288\ub294 \ud310\uacb0 \ud55c \uac74\uc774 \ub05d\uc774 \uc544\ub2c8\ub77c '\uc0c1\uc2dd\uacfc \ubc95 \ud310\ub2e8\uc774 \uc77c\uce58\ud558\ub294\uac00' \ub17c\uc7c1\uc744 \ubd80\ub974\uae30 \ub54c\ubb38\uc5d0 \ud654\uc81c\uac00 \ucee4\uc9d1\ub2c8\ub2e4. "
            "\ud310\uacb0 \ubb38\uad6c \ud558\ub098\uac00 \uacf5\uc815\uc131\u00b7\ud615\ud3c9\uc131 \ub17c\ub780\uc73c\ub85c \ubc88\uc9c0\ub294 \ud0c0\uc785\uc785\ub2c8\ub2e4."
        )
    if context_key == "general_heartwarming":
        return (
            f"{anchor} \uc774\uc288\ub294 \uc790\uadf9\uc801 \ub274\uc2a4\uac00 \ub9ce\uc740 \ud750\ub984 \uc18d\uc5d0\uc11c\ub3c4 '\uc544\uc9c1 \ubcfc \ub9cc\ud55c \uc7a5\uba74\uc774 \ub0a8\uc544 \uc788\ub2e4'\ub294 \uacf5\uac10\uc744 \ub04c\uc5b4\ub0b4\uae30 \ub54c\ubb38\uc5d0 \ud655\uc0b0\ub429\ub2c8\ub2e4. "
            "\uc7a1\uc74c \uc18d\uc5d0\uc11c \ub354 \ub208\uc5d0 \ub4e4\uc5b4\uc624\ub294 '\ud6c8\ud6c8\ud55c \ubc18\uc804'\uc73c\ub85c \uc18c\ube44\ub418\ub294 \uacbd\uc6b0\uac00 \ub9ce\uc2b5\ub2c8\ub2e4."
        )
    return (
        f"\uc774 \uc774\uc288\ub294 \uad00\ub828 \ubcf4\ub3c4 {article_count}\uac74, \ucd9c\ucc98 {source_count}\uacf3\uc774 \ud55c\ubc88\uc5d0 \ubd99\uc73c\uba74\uc11c \ud574\uc11d \uacbd\uc7c1\uc774 \ucee4\uc9c4 \uc0c1\ud0dc\uc785\ub2c8\ub2e4. "
        f"\uae34\uae09\ub3c4 {urgency_score}\uc810, \uc2e0\ub8b0\ub3c4 {trust_score}\uc810 \uc218\uc900\uc5d0\uc11c\ub3c4 '\uc65c \uc9c0\uae08 {anchor}\uac00 \ubd80\uac01\ub418\ub098'\ub97c \uc124\uba85\ud560 \uc7ac\ub8cc\uac00 \uc313\uc774\uace0 \uc788\uc2b5\ub2c8\ub2e4."
    )


def contextual_supportive_reaction(category_ko: str, context_key: str, anchor: str) -> str:
    if context_key == "trump_war":
        return (
            "\uc9c0\uc9c0\uce35\uc740 \uc624\ub77d\uac00\ub77d\ud558\ub294 \ub9d0\uc774 \uc544\ub2c8\ub77c \uc0c1\ub300\ub97c \ud754\ub4e4\uc5b4 \ud611\uc0c1\uc7a5\uc73c\ub85c \ub04c\uc5b4\ub0b4\ub824\ub294 \uc555\ubc15 \uba54\uc2dc\uc9c0\ub85c \ubd05\ub2c8\ub2e4. "
            "\ucd5c\uc885\uc801\uc73c\ub85c \uc885\uc804\uc744 \ub9cc\ub4e4\uae30 \uc704\ud55c '\uacfc\uc7a5\ub41c \ud654\ubc95'\uc77c \ubfd0\uc774\uc9c0, \ubb38\uc81c\ub294 \ub9d0 \uc790\uccb4\uac00 \uc544\ub2c8\ub77c\ub294 \ub17c\ub9ac\uc785\ub2c8\ub2e4."
        )
    if context_key == "politics_election":
        return (
            "\uc6b0\ud638\uc801\uc778 \uce35\uc740 \uc8fc\ub3c4\uad8c \uc815\ub9ac\ub098 \ud6c4\ubcf4 \uac80\uc99d\uc774 \ubd88\uac00\ud53c\ud55c \uacfc\uc815\uc774\ub77c\uace0 \ubd05\ub2c8\ub2e4. "
            "\ubd88\ud3b8\ud55c \uac08\ub4f1\uc774 \uc788\ub354\ub77c\ub3c4 \ucd5c\uc885\uc801\uc73c\ub85c\ub294 \ubcf8\uc120 \uacbd\uc7c1\ub825\uc744 \ub192\uc774\uae30 \uc704\ud55c \uc870\uc815 \uacfc\uc815\uc774\ub77c\ub294 \uc2dc\uac01\uc785\ub2c8\ub2e4."
        )
    if context_key in {"economy_sentiment", "economy_prices"}:
        return (
            "\uc6b0\ud638\uc801\uc778 \uce35\uc740 \uc774 \uc9c0\ud45c\ub098 \ubc1c\ud45c\uac00 \uc624\ud788\ub824 \uc120\uc81c \ub300\uc751\uc758 \uadfc\uac70\uac00 \ub41c\ub2e4\uace0 \ubd05\ub2c8\ub2e4. "
            "\ucd08\uae30 \uc2e0\ud638\ub97c \uc77d\uace0 \uc815\ucc45\u00b7\ud22c\uc790\u00b7\uc9c0\ucd9c \uc804\ub7b5\uc744 \ube60\ub974\uac8c \uc870\uc815\ud558\uba74 \ub354 \ud070 \ucda9\uaca9\uc744 \ud53c\ud560 \uc218 \uc788\ub2e4\ub294 \ub17c\ub9ac\uc785\ub2c8\ub2e4."
        )
    if context_key == "economy_corporate":
        return (
            "\uc6b0\ud638\uc801\uc778 \uce35\uc740 \ud63c\ub780\uc744 \uc778\uc815\ud558\uba74\uc11c\ub3c4 \ubbf8\ub9ac \ub300\uc751 \uc804\ub7b5\uc744 \ub0b4\ub193\ub294 \uac83\uc744 \ucc45\uc784 \uc788\ub294 \uba54\uc2dc\uc9c0\ub85c \ubd05\ub2c8\ub2e4. "
            "\uc2dc\uc7a5 \ubd88\ud655\uc2e4\uc131\uc744 \uc228\uae30\ub294 \uac83\ubcf4\ub2e4 \uc815\uba74\uc73c\ub85c \ub9d0\ud558\uace0 \ubc29\ud5a5\uc744 \uc81c\uc2dc\ud558\ub294 \ud3b8\uc774 \ub0ab\ub2e4\ub294 \uac81\ub2c8\ub2e4."
        )
    if context_key == "ent_relationship":
        return (
            "\uc6b0\ud638\uc801\uc778 \uce35\uc740 \uc0ac\uc801 \uc601\uc5ed\uc744 \uacfc\ub3c4\ud558\uac8c \uac80\uc5f4\ud558\ub824 \ub4e4\uc9c0 \ub9d0\uc544\uc57c \ud55c\ub2e4\uace0 \ubd05\ub2c8\ub2e4. "
            "\ubcf8\uc5c5\uacfc \uc0ac\uc0dd\ud65c\uc740 \uad6c\ubd84\ud574\uc57c \ud558\uace0, \ud655\uc778\ub41c \uc0ac\uc2e4 \uc774\uc678\uc758 \ud655\uc7a5 \ud574\uc11d\uc740 \uc790\uc81c\ud574\uc57c \ud55c\ub2e4\ub294 \ubc18\uc751\uc785\ub2c8\ub2e4."
        )
    if context_key == "ent_scandal":
        return (
            "\uc6b0\ud638\uc801\uc778 \uce35\uc740 \ud55c\ubc88\uc758 \ub17c\ub780\uc774 \uc989\uc2dc \ud1f4\ucd9c \uadfc\uac70\uac00 \ub3fc\uc120 \uc548 \ub41c\ub2e4\uace0 \ubd05\ub2c8\ub2e4. "
            "\ud574\uba85, \uc0ac\uacfc, \ud6c4\uc18d \uc870\uce58\uae4c\uc9c0 \ubcf8 \ub4a4 \ud3c9\uac00\ud574\ub3c4 \ub291\uc9c0 \uc54a\ub2e4\ub294 \uc785\uc7a5\uc785\ub2c8\ub2e4."
        )
    if context_key == "ent_comeback":
        return (
            "\uc6b0\ud638\uc801\uc778 \uce35\uc740 \ud654\uc81c\uc131 \uc790\uccb4\uac00 \ucee8\ud150\uce20 \uacbd\uc7c1\ub825\uc758 \uc77c\ubd80\ub77c\uace0 \ubd05\ub2c8\ub2e4. "
            "\ud654\uc81c\uac00 \ubd99\uc5c8\ub2e4\ub294 \uac83\uc740 \uadf8\ub9cc\ud07c \ub300\uc911\uc758 \uae30\ub300\uc640 \uad00\uc2ec\uc744 \ub04c\uc5b4\ub0c8\ub2e4\ub294 \uc99d\uac70\ub77c\ub294 \ub17c\ub9ac\uc785\ub2c8\ub2e4."
        )
    if context_key == "general_consumer":
        return (
            "\uc6b0\ud638\uc801\uc778 \uce35\uc740 \ube44\uc2b7\ud55c \ud53c\ud574\uac00 \ubc18\ubcf5\ub410\ub358 \ub9cc\ud07c, \uc774\ub7f0 \uc0ac\uac74\uc774 \ud06c\uac8c \uacf5\ub860\ud654\ub418\ub294 \uac83 \uc790\uccb4\uac00 \uc18c\ube44\uc790 \uad8c\ub9ac \uac15\ud654\uc5d0 \ub3c4\uc6c0\uc774 \ub41c\ub2e4\uace0 \ubd05\ub2c8\ub2e4."
        )
    if context_key in {"general_crime", "general_court"}:
        return (
            "\uc6b0\ud638\uc801\uc778 \uce35\uc740 \ud55c\ubc88 \ud06c\uac8c \uacf5\ub860\ud654\ub418\uc5b4\uc57c \uc81c\ub3c4 \ubcf4\uc644\u00b7\uc7ac\ubc1c \ubc29\uc9c0 \ub17c\uc758\uac00 \uc55e\ub2f9\uaca8\uc9c4\ub2e4\uace0 \ubd05\ub2c8\ub2e4. "
            "\ub2e8\uc9c0 \uc790\uadf9\uc801\uc774\ub77c\uc11c\uac00 \uc544\ub2c8\ub77c \uacf5\uacf5\uc131 \uc788\ub294 \ub17c\uc758\ub85c \ubd10\uc57c \ud55c\ub2e4\ub294 \uc785\uc7a5\uc785\ub2c8\ub2e4."
        )
    if context_key == "general_heartwarming":
        return (
            "\uc6b0\ud638\uc801\uc778 \uce35\uc740 \uc774\ub7f0 \uc774\uc57c\uae30\uac00 \ub2e8\uc21c \ud6c8\ud6c8\ud568\uc744 \ub118\uc5b4 \uc0ac\ud68c\uac00 \uc544\uc9c1 \uc815\uc0c1\uc801\uc73c\ub85c \uc791\ub3d9\ud558\ub294 \uc7a5\uba74\uc744 \ubcf4\uc5ec\uc900\ub2e4\uace0 \ubd05\ub2c8\ub2e4."
        )
    support_text, _ = reaction_template(category_ko)
    return support_text


def contextual_critical_reaction(category_ko: str, context_key: str, anchor: str) -> str:
    if context_key == "trump_war":
        return (
            "\ube44\ud310\uce35\uc740 '\uace7 \ub05d\ub09c\ub2e4'\ub294 \ub9d0\uc774 \ubc18\ubcf5\ub420\uc218\ub85d \uc624\ud788\ub824 \uc9c0\ub3c4\uc790 \uba54\uc2dc\uc9c0\uc758 \uc2e0\ub8b0\uac00 \uae4e\uc778\ub2e4\uace0 \ubd05\ub2c8\ub2e4. "
            "\uc2e4\uc81c \uc804\ud669\u00b7\uc885\uc804 \uc77c\uc815\u00b7\ubbf8\uad6d \ub0b4 \ud53c\ub85c\uac10\uc740 \ub0a8\uc544 \uc788\ub294\ub370 \ub9d0\ub85c\ub9cc \uc131\uacfc\ub97c \uc555\ucd95\ud55c\ub2e4\ub294 \ubd88\uc2e0\uc73c\ub85c \uc774\uc5b4\uc9c0\uae30 \uc27d\uc2b5\ub2c8\ub2e4."
        )
    if context_key == "politics_election":
        return (
            "\ube44\ud310\uce35\uc740 \uac80\uc99d\ubcf4\ub2e4 \uc148\ubc95\uacfc \uc904\uc138\uc6b0\uae30\uac00 \uc804\uba74\uc5d0 \ub098\uc640 \uc788\ub2e4\uace0 \ubd05\ub2c8\ub2e4. "
            "\uc720\uad8c\uc790\ub294 \uc815\uce45 \ub17c\uc7c1\ubcf4\ub2e4 \uc9c4\uc601 \uacc4\uc0b0\ub9cc \ubcf4\uac8c \ub418\uace0, \uadf8\uac8c \uc815\uce58 \ud61f\uc18c\ub85c \uc774\uc5b4\uc9c4\ub2e4\ub294 \uc9c0\uc801\uc785\ub2c8\ub2e4."
        )
    if context_key in {"economy_sentiment", "economy_prices"}:
        return (
            "\ube44\ud310\uce35\uc740 \uc9c0\ud45c \ud574\uc11d\ubcf4\ub2e4 \ud604\uc2e4 \uccb4\uac10\uc774 \ub354 \ub0c9\uac01\ud558\ub2e4\uace0 \ubd05\ub2c8\ub2e4. "
            "\ubc1c\ud45c\ub294 \uc5bc\ub7ec\ub4dc\ub418\ub294\ub370 \uc7a5\ubc14\uad6c\ub2c8 \ubb3c\uac00\u00b7\ub300\ucd9c\uc774\uc790\u00b7\uc18c\ube44 \uc704\ucd95\uc740 \ub0a8\uc544 \uc788\uc73c\ub2c8 '\uc124\uba85\uc740 \ub9ce\uace0 \uccb4\uac10 \uac1c\uc120\uc740 \ub290\ub9ac\ub2e4'\ub294 \ubd88\ub9cc\uc73c\ub85c \uc774\uc5b4\uc9c8 \uc218 \uc788\uc2b5\ub2c8\ub2e4."
        )
    if context_key == "economy_corporate":
        return (
            "\ube44\ud310\uce35\uc740 \uc804\ub7b5 \ubc1c\ud45c\ubcf4\ub2e4 \uc2e4\ud589 \uac00\ub2a5\uc131\uc744 \uba3c\uc800 \ubb3b\uc2b5\ub2c8\ub2e4. "
            "\ub9d0\uc740 \ud070\ub370 \ud22c\uc790\u00b7\uc77c\uc790\ub9ac\u00b7\uc218\uc775\uc131\uc774 \ub4a4\ub530\ub974\uc9c0 \ubabb\ud558\uba74 '\uc704\uae30 \uad00\ub9ac \ud504\ub808\uc784'\uc73c\ub85c\ub9cc \ubcf4\uc77c \uc218 \uc788\ub2e4\ub294 \uac81\ub2c8\ub2e4."
        )
    if context_key == "ent_relationship":
        return (
            "\ube44\ud310\uce35\uc740 \ud655\uc778\ub418\uc9c0 \uc54a\uc740 \uc2dc\uc810\ubd80\ud130 \ud654\uc81c\uc131\ub9cc \ud0a4\uc6b0\ub294 \uad6c\uc870 \uc790\uccb4\ub97c \ubb38\uc81c \uc0bc\uc2b5\ub2c8\ub2e4. "
            "\uc5f4\uc560\uc124 \ud558\ub098\uac00 \uc774\ubbf8\uc9c0 \uc18c\ube44\ub85c \ud750\ub978\ub2e4\uba74 \ub2f9\uc0ac\uc790\ub098 \ud32c \ubaa8\ub450\uc5d0\uac8c \ud53c\ub85c\ub9cc \ub0a8\ub294\ub2e4\ub294 \ubc18\uc751\uc774 \ub098\uc635\ub2c8\ub2e4."
        )
    if context_key == "ent_scandal":
        return (
            "\ube44\ud310\uce35\uc740 \ub17c\ub780\uc774 \ubc18\ubcf5\ub418\ub294 \ub370\ub3c4 '\ubd04\ub9dd\uc774\ub2e4' \uc2dd\uc73c\ub85c \ub118\uae30\ub294 \uc218\uc900\uc744 \ubb38\uc81c \uc0bc\uc2b5\ub2c8\ub2e4. "
            "\uc0ac\uacfc\ubcf4\ub2e4 \ud65c\ub3d9 \uc7ac\uac1c\uac00 \uba3c\uc800\uc778 \ub4ef \ubcf4\uc774\uba74 \uc9c4\uc815\uc131 \ub17c\ub780\uc774 \ub354 \ucee4\uc9c8 \uc218 \uc788\uc2b5\ub2c8\ub2e4."
        )
    if context_key == "ent_comeback":
        return (
            "\ube44\ud310\uce35\uc740 \ud654\uc81c\uc131\uc5d0 \ube44\ud574 \uacb0\uacfc\ubb3c\uc774\ub098 \uc644\uc131\ub3c4\uac00 \ubd80\uc871\ud558\uba74 '\ub9c8\ucf00\ud305\ub9cc \ud06c\ub2e4'\ub294 \ud3c9\uac00\ub97c \ub0bc \uc218 \uc788\uc2b5\ub2c8\ub2e4. "
            "\ubcf5\uadc0 \uba85\ubd84\uc774 \uc124\ub4dd\ub825\uc744 \uc5bb\uc9c0 \ubabb\ud558\uba74 \ud654\uc81c\uac00 \uc624\ud788\ub824 \uc5ed\ud48d\uc73c\ub85c \ub3cc\uc544\uc62c \uc218 \uc788\uc2b5\ub2c8\ub2e4."
        )
    if context_key == "general_consumer":
        return (
            "\ube44\ud310\uce35\uc740 \uac1c\ubcc4 \ud574\uba85\uc73c\ub85c \ub05d\ub0bc \uc77c\uc774 \uc544\ub2c8\ub77c, \uc18c\ube44\uc790\u00b7\uc54c\ubc14\u00b7\uac00\ub9f9\uc810 \ud604\uc2e4\uc5d0\uc11c \ubc18\ubcf5\ub418\ub294 \ubb38\uc81c\ub97c \uc190\ub300\uc9c0 \uc54a\uace0 \uc788\ub2e4\uace0 \ubd05\ub2c8\ub2e4."
        )
    if context_key == "general_crime":
        return (
            "\ube44\ud310\uce35\uc740 \uc0ac\uac74\uc774 \ubc18\ubcf5\ub418\ub294\ub370\ub3c4 \uc81c\ub3c4 \ubcf4\uc644\uc774 \ub2a6\uace0, \ud53c\ud574\uc790 \ubcf4\ud638\ubcf4\ub2e4 \uac00\ud574\uc790 \ubc29\uc5b4 \ub17c\ub9ac\uac00 \uc55e\uc11c \ubcf4\uc778\ub2e4\uace0 \ubd05\ub2c8\ub2e4."
        )
    if context_key == "general_court":
        return (
            "\ube44\ud310\uce35\uc740 \ubc95\uc801 \ub17c\ub9ac\ub294 \uc131\ub9bd\ud574\ub3c4 \ub300\uc911 \uc0c1\uc2dd\uacfc \ub5a8\uc5b4\uc9c0\uba74 \ud310\uacb0 \uc790\uccb4\uac00 \ubd88\uacf5\uc815\ud558\uac8c \ubc1b\uc544\ub4e4\uc5ec\uc9c4\ub2e4\uace0 \ubd05\ub2c8\ub2e4."
        )
    if context_key == "general_heartwarming":
        return (
            "\ube44\ud310\uce35\uc740 \ud6c8\ud6c8\ud55c \uc0ac\uc5f0\uc73c\ub85c \ud3ec\uc7a5\ub410\uc5b4\ub3c4 \uad6c\uc870\uc801 \ubb38\uc81c\ub97c \uac00\ub9ac\ub294 \uc18c\ube44\uc131 \ubbf8\ub2f4\uc73c\ub85c \ud750\ub97c \uc218 \uc788\ub2e4\uace0 \ubd05\ub2c8\ub2e4."
        )
    _, critical_text = reaction_template(category_ko)
    return critical_text


def contextual_korean_angle(category_ko: str, context_key: str, anchor: str) -> str:
    if context_key == "trump_war":
        return (
            "\ud55c\uad6d \ub3c5\uc790\ub294 \ud2b8\ub7fc\ud504 \ud654\ubc95 \uc790\uccb4\ubcf4\ub2e4 \ubbf8\uad6d\uc758 \uc2e4\uc81c \uad70\uc0ac \uac1c\uc785 \uc218\uc704, \uc720\uac00\u00b7\ud658\uc728 \uc790\uadf9, \ud55c\uad6d \uc548\ubcf4 \ud658\uacbd\uc5d0 \ubb34\uc2a8 \uc5f0\uc1c4 \uc601\ud5a5\uc774 \uc624\ub294\uc9c0\ub97c \ubd24\uc57c \ud569\ub2c8\ub2e4."
        )
    if category_ko == "\uc815\uce58":
        return (
            "\ud55c\uad6d \ub3c5\uc790 \uad00\uc810\uc5d0\uc11c\ub294 \uc778\ubb3c \ud55c \uba85\uc758 \ub9d0\uc7a5\ub09c\ubcf4\ub2e4 \uc2e4\uc81c \ud798\uc758 \uc774\ub3d9, \uc9c0\uc9c0\uce35 \uacb0\uc9d1, \uc911\ub3c4\uce35 \uc774\ud0c8 \uac00\ub2a5\uc131\uc744 \uac19\uc774 \ubd10\uc57c \ud750\ub984\uc774 \ubcf4\uc785\ub2c8\ub2e4."
        )
    if category_ko == "\uacbd\uc81c":
        return (
            "\ud55c\uad6d \ub3c5\uc790\ub294 \uc774 \uc774\uc288\uac00 \ubb3c\uac00, \uae08\ub9ac, \uc77c\uc790\ub9ac, \uc8fc\uc2dd, \ud658\uc728 \uc911 \uc5b4\ub514\ub97c \uac74\ub4dc\ub9ac\ub294\uc9c0\ub97c \ub530\uc838 \ubd10\uc57c \ud569\ub2c8\ub2e4. "
            "\uacbd\uc81c \uae30\uc0ac\ub294 '\uc88b\ub2e4/\ub098\uc058\ub2e4' \ubcf4\ub2e4 '\ub0b4 \uc0b6\uc5d0 \ubb34\uc2a8 \uc601\ud5a5\uc774 \uc624\ub294\uac00'\ub85c \ubc14\uafd4 \uc124\uba85\ud574\uc57c \uc124\ub4dd\ub825\uc774 \uc0b4\uc544\ub0a9\ub2c8\ub2e4."
        )
    if category_ko == "\uc5f0\uc608":
        return (
            "\ud55c\uad6d \ub3c5\uc790\ub294 \ud32c\uc2ec \ubb38\uc81c\ub9cc \ubcfc \uac83\uc774 \uc544\ub2c8\ub77c \ud65c\ub3d9 \uc911\ub2e8 \uac00\ub2a5\uc131, \uad11\uace0\u00b7\ubc29\uc1a1 \ud6c4\ud3ed\ud48d, \ub2f9\uc0ac\uc790 \ud574\uba85\uc758 \uc124\ub4dd\ub825\uc744 \uac19\uc774 \ubd10\uc57c \ud569\ub2c8\ub2e4."
        )
    if category_ko == "\uc885\ud569":
        return (
            "\ud55c\uad6d \ub3c5\uc790\ub294 \ud55c \uac74\uc758 \ud654\uc81c\uc131 \ubcf4\ub2e4 '\uc81c\ub3c4 \ubb38\uc81c\uc778\uac00, \uac1c\ubcc4 \uc0ac\uac74\uc778\uac00', '\ub098\ub3c4 \uacaa\uc744 \uc218 \uc788\ub294 \ubb38\uc81c\uc778\uac00'\ub97c \ub098\ub220 \ubd10\uc57c \uad00\uc810\uc774 \uc120\uba85\ud574\uc9d1\ub2c8\ub2e4."
        )
    return (
        f"{anchor} \uc774\uc288\ub97c \ubcfc \ub54c\ub294 \ud55c \ucabd \ud574\uc11d\uc5d0 \ubc14\ub85c \ud0c0\uc9c0 \ub9d0\uace0, \uc2e4\uc81c \uc601\ud5a5\u00b7\ud6c4\uc18d \uc870\uce58\u00b7\uc5ec\ub860 \ubc18\uc751\uc744 \ub098\ub220 \ubcf4\ub294 \uad6c\uc870\ub85c \uc124\uba85\ud558\ub294 \uac8c \uc88b\uc2b5\ub2c8\ub2e4."
    )


def contextual_international_reaction(countries: list[str], context_key: str) -> str:
    if context_key == "trump_war":
        return (
            "\ud574\uc678\uc5d0\uc11c\ub294 \ubbf8\uad6d\u00b7\uc774\ub780\u00b7\uc774\uc2a4\ub77c\uc5d8\u00b7\uc911\ub3d9 \uc6b0\ubc29\uad6d\uc774 \uac19\uc740 \ubc1c\uc5b8\uc744 \uc644\uc804\ud788 \ub2e4\ub978 \uc758\ub3c4\ub85c \ud574\uc11d\ud560 \uac00\ub2a5\uc131\uc774 \ud07d\ub2c8\ub2e4. "
            "\ub204\uad70\uac00\uc5d0\uac90 \ud611\uc0c1 \uc555\ubc15\uc774\uc9c0\ub9cc, \ub2e4\ub978 \ucabd\uc5d0\uac90 \uc804\ud669 \uc624\ud310\uc774\ub098 \uad6d\ub0b4\uc815\uce58\uc6a9 \uba54\uc2dc\uc9c0\ub85c \ube44\uce60 \uc218 \uc788\uc2b5\ub2c8\ub2e4."
        )
    if countries:
        return (
            f"\ud574\uc678\uc5d0\uc11c\ub294 {', '.join(countries[:3])} \uad00\ub828 \ub9e5\ub77d\uc5d0\uc11c \uac19\uc740 \uc0ac\uc548\uc744 \ub2e4\ub978 \uc815\uce58\u00b7\uc2dc\uc7a5\u00b7\uc548\ubcf4 \ub17c\ub9ac\ub85c \ud574\uc11d\ud560 \uac00\ub2a5\uc131\uc774 \ud07d\ub2c8\ub2e4."
        )
    return "\ud574\uc678 \ubc18\uc751\uc740 \uad00\ub828 \uad6d\uac00\uc758 \uc774\ud574\uad00\uacc4\uc640 \ubb38\ud654\uc801 \ub9e5\ub77d\uc5d0 \ub530\ub77c \ud070 \ucc28\uc774\ub97c \ubcf4\uc77c \uc218 \uc788\uc2b5\ub2c8\ub2e4."


def contextual_content_hooks(category_ko: str, context_key: str, anchor: str) -> list[str]:
    if context_key == "trump_war":
        return [
            "\ud2b8\ub7fc\ud504\uc758 '\uace7 \ub05d\ub09c\ub2e4'\ub294 \ub9d0\uc774 \uc65c \uc624\ud788\ub824 \ub17c\ub780\uc744 \ud0a4\uc6b0\ub098",
            "\uc9c0\uc9c0\uce35\uc740 \ud611\uc0c1\uc6a9 \uba54\uc2dc\uc9c0\ub85c \ubcf4\uace0, \ube44\ud310\uce35\uc740 \uc2e0\ub8b0 \ud558\ub77d\uc73c\ub85c \ubcf4\ub294 \uc774\uc720",
            "\ud55c\uad6d \ub3c5\uc790\uac00 \uc720\uac00\u00b7\ud658\uc728\u00b7\uc548\ubcf4 \uc601\ud5a5\uae4c\uc9c0 \ud568\uaed8 \ubd10\uc57c \ud558\ub294 \ud3ec\uc778\ud2b8",
        ]
    if context_key == "politics_election":
        return [
            f"{anchor} \uc774\uc288\uac00 \uac00\ub2a5 \uc131\ubcc4 \ub274\uc2a4\uac00 \uc544\ub2c8\ub77c \uc9c4\uc601 \uc8fc\ub3c4\uad8c \uacbd\uc7c1\uc73c\ub85c \ubc88\uc9c0\ub294 \uc774\uc720",
            "\uc9c0\uc9c0\uce35 \uacb0\uc9d1\uacfc \uc911\ub3c4\uce35 \ud53c\ub85c\uac10 \uc0ac\uc774\uc5d0\uc11c \uc5b4\ub5a4 \ubc18\uc751\uc774 \uac08\ub9ac\ub098",
            "\uc815\uce45 \ub17c\uc7c1\ubcf4\ub2e4 \uac10\uc815 \ub300\ub9bd\uc73c\ub85c \ud750\ub974\ub294 \uc21c\uac04\uc744 \uc5b4\ub5bb\uac8c \ubd10\uc57c \ud558\ub098",
        ]
    if category_ko == "\uacbd\uc81c":
        return [
            f"{anchor} \uc774\uc288\uac00 \uc2e4\uc0dd\ud65c \uccb4\uac10\uacfc \uc5b4\ub514\uc11c \ub9de\ubb3c\ub9ac\ub294\uc9c0",
            "\uc548\uc2ec\ud574\ub3c4 \ub41c\ub2e4\ub294 \ub17c\ub9ac\uc640 \uc544\uc9c1 \ub192\uae30 \uc774\ub974\ub2e4\ub294 \ub17c\ub9ac\uac00 \uac08\ub9ac\ub294 \uc9c0\uc810",
            "\ud55c\uad6d \ub3c5\uc790\uac00 \ubb3c\uac00\u00b7\uae08\ub9ac\u00b7\uc18c\ube44 \uad00\uc810\uc5d0\uc11c \ubcf4\uba74 \uc88b\uc740 \ud3ec\uc778\ud2b8",
        ]
    if category_ko == "\uc5f0\uc608":
        return [
            f"{anchor} \uc774\uc288\uac00 \ub2e8\uc21c \ud654\uc81c\uc131\uc774 \uc544\ub2c8\ub77c \uc774\ubbf8\uc9c0 \ubcc0\ud654\ub85c \uc77d\ud788\ub294 \uc774\uc720",
            "\ud32c\uc2ec, \ub300\uc911 \ubc18\uc751, \uad11\uace0\u00b7\ubc29\uc1a1 \ud6c4\ud3ed\ud48d\uc774 \uac01\uac01 \ub2e4\ub974\uac8c \uc6c0\uc9c1\uc774\ub294 \uad6c\uc870",
            "\ub2f9\uc0ac\uc790 \ud574\uba85\uc774 \uc5b4\ub290 \uc9c0\uc810\uc5d0\uc11c \uc124\ub4dd\ub825\uc744 \uac00\uc9c8 \uc218 \uc788\ub294\uc9c0",
        ]
    if category_ko == "\uc885\ud569":
        return [
            f"{anchor} \uc774\uc288\uac00 '\ub0a8\uc758 \uc0ac\uac74'\uc774 \uc544\ub2c8\ub77c '\ub0b4 \uc77c \uac19\uc740 \ubb38\uc81c'\ub85c \ubc88\uc9c0\ub294 \uc774\uc720",
            "\ubd84\ub178 \uc18c\ube44\ub85c \ub05d\ub0bc\uc9c0, \uc81c\ub3c4 \ub17c\uc758\ub85c \uc774\uc5b4\uc9c9\uc9c0 \uac00\ub974\ub294 \uc9c0\uc810",
            "\uacf5\uac10\uacfc \uc790\uadf9 \uc0ac\uc774\uc5d0\uc11c \uc5b4\ub514\uae4c\uc9c0 \uc124\uba85\ud574\uc57c \ud558\ub294\uc9c0",
        ]
    return [
        "\uc65c \uc9c0\uae08 \uc774 \uc774\uc288\uac00 \ub2e4\uc2dc \ud06c\uac8c \ubd80\uac01\ub418\ub294\uac00",
        "\uc6b0\ud638 \ub17c\ub9ac\uc640 \ube44\ud310 \ub17c\ub9ac\uac00 \uc815\uba74\uc73c\ub85c \uac08\ub9ac\ub294 \uc9c0\uc810\uc740 \ubb34\uc5c7\uc778\uac00",
        "\ud55c\uad6d \ub3c5\uc790\uac00 \ud55c \ubc88\ub354 \uccb4\ud06c\ud574\uc57c \ud560 \ud575\uc2ec \ud3ec\uc778\ud2b8\ub294 \ubb34\uc5c7\uc778\uac00",
    ]


def score_issue_profile(
    category_ko: str,
    text: str,
    article_count: int,
    source_count: int,
    trust_score: int,
) -> tuple[int, list[str], int, str]:
    lowered = text.lower()
    boost = 0
    reasons: list[str] = []
    penalty = 0

    def apply_rules(rules: list[dict[str, Any]]) -> None:
        nonlocal boost
        for rule in rules:
            if any(term.lower() in lowered for term in rule["terms"]):
                boost += int(rule["boost"])
                reasons.append(str(rule["label"]))

    if category_ko == "연예":
        apply_rules(ENTERTAINMENT_SIGNAL_RULES)
        if article_count >= 2:
            boost += 6
            reasons.append("화제 반복 보도")
        if source_count >= 2:
            boost += 4
            reasons.append("매체 확산")
    elif category_ko == "재난":
        apply_rules(DISASTER_SIGNAL_RULES)
        if article_count >= 2:
            boost += 7
            reasons.append("재난 반복 보도")
        if source_count >= 2:
            boost += 5
            reasons.append("대응 정보 확산")
    elif category_ko == "범죄":
        apply_rules(CRIME_SIGNAL_RULES)
        if article_count >= 2:
            boost += 7
            reasons.append("범죄 반복 보도")
        if source_count >= 2:
            boost += 4
            reasons.append("수사 정보 확산")
    elif category_ko == "종합":
        apply_rules(GENERAL_SIGNAL_RULES)
        if article_count >= 2:
            boost += 5
            reasons.append("생활 이슈 반복 보도")
        if source_count >= 2:
            boost += 4
            reasons.append("매체 확산")

    if any(term.lower() in lowered for term in ISSUE_RISK_TERMS) and trust_score < 60:
        penalty += 10 if category_ko in {"연예", "종합"} else 6
        reasons.append("미확인성 주의")

    label = "이슈성 가점"
    if category_ko == "연예":
        label = "연예 화제성"
    elif category_ko == "재난":
        label = "재난 파급성"
    elif category_ko == "범죄":
        label = "범죄 파급성"
    elif category_ko == "종합":
        label = "일반 이슈성"

    return boost, reasons[:4], penalty, label


def issue_freshness_boost(published_at: Any) -> tuple[int, str]:
    if isinstance(published_at, datetime):
        published = published_at
    else:
        published = parse_datetime(published_at)
    age_hours = max((utc_now() - published).total_seconds() / 3600, 0)
    if age_hours <= 3:
        return 14, "최신성 보너스 14"
    if age_hours <= 6:
        return 11, "최신성 보너스 11"
    if age_hours <= 12:
        return 8, "최신성 보너스 8"
    if age_hours <= 24:
        return 5, "최신성 보너스 5"
    if age_hours <= 36:
        return 2, "최신성 보너스 2"
    return 0, "최신성 보너스 0"


def build_issue_candidates(
    articles: list[dict[str, Any]],
    limit: int = ISSUE_CANDIDATE_DASHBOARD_LIMIT,
    category_filter: str | None = None,
) -> list[dict[str, Any]]:
    if category_filter:
        articles = [item for item in articles if item.get("category_ko") == category_filter]
    groups: dict[str, dict[str, Any]] = {}
    for article in articles:
        base_text = " ".join(
            filter(
                None,
                [
                    article.get("translated_title") or article.get("original_title", ""),
                    article.get("original_summary", ""),
                ],
            )
        )
        keywords = extract_keywords(base_text, limit=5)
        anchor = keywords[0] if keywords else article.get("country_label", "\uc774\uc288")
        group_key = f"{article.get('category_ko')}|{anchor}"
        group = groups.setdefault(
            group_key,
            {
                "key": group_key,
                "anchor": anchor,
                "category": article.get("category_ko"),
                "keywords": {},
                "articles": [],
                "sources": set(),
                "countries": set(),
                "score": 0.0,
            },
        )
        group["articles"].append(article)
        group["sources"].add(article.get("source_name"))
        group["countries"].add(article.get("country_label"))
        for keyword in keywords:
            group["keywords"][keyword] = group["keywords"].get(keyword, 0) + 1
        group["score"] += (
            float(article.get("urgency_score", 0)) * 1.7
            + float(article.get("trust_score", 0)) * 0.6
        )
    candidates: list[dict[str, Any]] = []
    for group in groups.values():
        articles_in_group = sorted(
            group["articles"],
            key=lambda item: (item.get("urgency_score", 0), item.get("trust_score", 0), item.get("published_at", "")),
            reverse=True,
        )
        representative = articles_in_group[0]
        group_text = " ".join(
            filter(
                None,
                [
                    item.get("translated_title") or item.get("original_title", "")
                    for item in articles_in_group[:4]
                ]
                + [item.get("original_summary", "") for item in articles_in_group[:4]],
            )
        )
        keyword_list = [
            keyword
            for keyword, _ in sorted(group["keywords"].items(), key=lambda item: (-item[1], item[0]))[:5]
        ]
        article_component = round(group["score"], 1)
        article_bonus = len(group["articles"]) * (8 if representative.get("category_ko") == "연예" else 7 if representative.get("category_ko") == "종합" else 6)
        source_bonus = len(group["sources"]) * (5 if representative.get("category_ko") in {"연예", "종합"} else 4)
        freshness_bonus, freshness_label = issue_freshness_boost(representative.get("published_at"))
        profile_boost, profile_reasons, risk_penalty, profile_label = score_issue_profile(
            str(representative.get("category_ko", "")),
            group_text,
            len(group["articles"]),
            len(group["sources"]),
            int(representative.get("trust_score", 0)),
        )
        final_score = article_component + article_bonus + source_bonus + freshness_bonus + profile_boost - risk_penalty
        reasons = []
        if len(group["articles"]) >= 2:
            reasons.append(f"\uc911\ubcf5 \ubcf4\ub3c4 {len(group['articles'])}\uac74")
        if representative.get("urgency_score", 0) >= 18:
            reasons.append("\uae34\uae09\ub3c4 \ub192\uc74c")
        if representative.get("trust_score", 0) >= 60:
            reasons.append("\uc2e0\ub8b0\ub3c4 \uc591\ud638")
        if len(group["countries"]) >= 2:
            reasons.append("\uad6d\uac00 \ubc18\uc751 \ud655\uc7a5 \uac00\ub2a5")
        if freshness_bonus:
            reasons.append("최신 기사 반영")
        reasons.extend(profile_reasons)
        candidates.append(
            {
                "candidate_key": group["key"],
                "article_id": representative.get("id"),
                "title": representative.get("translated_title") or representative.get("original_title"),
                "source_name": representative.get("source_name"),
                "url": representative.get("url"),
                "category_ko": representative.get("category_ko"),
                "country_label": representative.get("country_label"),
                "keywords": keyword_list,
                "article_count": len(group["articles"]),
                "source_count": len(group["sources"]),
                "score": round(final_score, 1),
                "article_component": article_component,
                "article_bonus": article_bonus,
                "source_bonus": source_bonus,
                "freshness_bonus": freshness_bonus,
                "profile_boost": profile_boost,
                "risk_penalty": risk_penalty,
                "profile_label": profile_label,
                "score_formula": (
                    f"기사 기여 {article_component} + 중복 보도 보너스 {article_bonus} + 출처 보너스 {source_bonus}"
                    + (f" + {freshness_label}" if freshness_bonus else "")
                    + (f" + {profile_label} {profile_boost}" if profile_boost else "")
                    + (f" - 리스크 {risk_penalty}" if risk_penalty else "")
                ),
                "reasons": reasons[:4],
                "urgency_score": representative.get("urgency_score", 0),
                "trust_score": representative.get("trust_score", 0),
                "published_at": representative.get("published_at"),
                "fetched_at": representative.get("fetched_at"),
            }
        )
    candidates.sort(key=lambda item: (item["score"], item["urgency_score"], item["trust_score"]), reverse=True)
    ranked = candidates[:limit]
    for index, item in enumerate(ranked, start=1):
        item["rank"] = index
    return ranked


def build_balanced_brief(selected: dict[str, Any], related_articles: list[dict[str, Any]]) -> dict[str, Any]:
    title = selected.get("translated_title") or selected.get("original_title", "")
    summary = selected.get("translated_summary") or selected.get("original_summary", "")
    keywords = extract_keywords(" ".join([title, summary]), limit=6)
    category_ko = str(selected.get("category_ko", "\uc885\ud569"))
    focused_related_articles = [
        item
        for item in related_articles
        if item.get("category_ko") == category_ko or item.get("story_key") == selected.get("story_key")
    ]
    all_story_articles = story_articles(selected, focused_related_articles)
    source_count = len({item.get("source_name") for item in all_story_articles if item.get("source_name")})
    article_count = len(all_story_articles)
    anchor = keywords[0] if keywords else category_ko
    primary_context_text = " ".join(filter(None, [title, summary]))
    context_key = detect_story_context(category_ko, primary_context_text)
    if context_key == "generic":
        related_context_text = " ".join(
            filter(
                None,
                [
                    *(item.get("translated_title") or item.get("original_title", "") for item in all_story_articles[:4]),
                    *(item.get("translated_summary") or item.get("original_summary", "") for item in all_story_articles[:4]),
                ],
            )
        )
        context_key = detect_story_context(category_ko, related_context_text)
    related_titles = [
        item.get("translated_title") or item.get("original_title")
        for item in focused_related_articles[:4]
        if item.get("id") != selected.get("id")
    ]
    countries = selected.get("mentioned_countries") or [selected.get("country_label")]
    international_text = contextual_international_reaction(countries, context_key)
    korean_angle = contextual_korean_angle(category_ko, context_key, anchor)
    why_now = contextual_why_now(
        category_ko,
        context_key,
        anchor,
        article_count,
        source_count,
        int(selected.get("urgency_score", 0)),
        int(selected.get("trust_score", 0)),
    )
    support_text = contextual_supportive_reaction(category_ko, context_key, anchor)
    critical_text = contextual_critical_reaction(category_ko, context_key, anchor)
    caution_points = [
        "\ud55c \ucabd \uc8fc\uc7a5\ub9cc \uc815\ub2f5\ucc98\ub7fc \ub2e8\uc815\ud558\uc9c0 \uc54a\uae30",
        "\uc18d\ubcf4 \ub2e8\uacc4\uc5d0\uc11c\ub294 \ud6c4\uc18d \uc815\uc815\u00b7\ucd94\uac00 \ubcf4\ub3c4 \uac00\ub2a5\uc131 \uc5f4\uc5b4\ub450\uae30",
        "\uad6d\uac00\u00b7\uc9c4\uc601 \uad6c\ub3c4\ub85c \ub2e8\uc21c\ud654\ud558\uc9c0 \uc54a\uace0 \ubc18\uc751\uc744 \ub098\ub220 \uc18c\uac1c\ud558\uae30",
    ]
    return {
        "selected_article": {
            "id": selected.get("id"),
            "title": title,
            "original_title": selected.get("original_title", ""),
            "url": selected.get("url"),
            "source_name": selected.get("source_name"),
            "category_ko": selected.get("category_ko"),
            "country_label": selected.get("country_label"),
            "language": selected.get("language", ""),
            "translation_mode": NEWS_TRANSLATION_MODE,
        },
        "keywords": keywords,
        "core_summary": summary or (selected.get("original_summary") or ""),
        "why_now": why_now,
        "supportive_reaction": support_text,
        "critical_reaction": critical_text,
        "international_reaction": international_text,
        "korean_audience_angle": korean_angle,
        "caution_points": caution_points,
        "related_titles": related_titles,
        "content_hooks": contextual_content_hooks(category_ko, context_key, anchor),
    }


class Translator:
    def __init__(self, client_id: str, client_secret: str, storage: "Storage") -> None:
        self.client_id = client_id
        self.client_secret = client_secret
        self.storage = storage
        self._cache: dict[str, tuple[str, str]] = {}

    @property
    def enabled(self) -> bool:
        return NEWS_TRANSLATION_MODE != "off" and bool(self.client_id and self.client_secret)

    async def translate(self, client: httpx.AsyncClient, text: str, language: str) -> tuple[str, str]:
        if not text:
            return "", "empty"
        if language.lower().startswith("ko"):
            return text, "same-language"
        if NEWS_TRANSLATION_MODE == "off":
            return "", "disabled"
        if not self.enabled:
            return "", "unavailable"
        cache_key = sha1(f"{language}:{text}".encode("utf-8")).hexdigest()
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached
        cached_db = self.storage.get_translation(cache_key)
        if cached_db is not None:
            self._cache[cache_key] = cached_db
            return cached_db
        current_usage = self.storage.get_today_translation_usage()
        projected = current_usage["chars_used"] + PAPAGO_SAFETY_MARGIN + len(text)
        if projected > PAPAGO_DAILY_LIMIT:
            return "", "daily-limit"
        payload = {"text": text, "source": "auto", "target": "ko"}
        headers = {
            "X-NCP-APIGW-API-KEY-ID": self.client_id,
            "X-NCP-APIGW-API-KEY": self.client_secret,
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        }
        try:
            response = await client.post(PAPAGO_API_URL, data=payload, headers=headers, timeout=12.0)
            response.raise_for_status()
            translated = response.json().get("message", {}).get("result", {}).get("translatedText", "")
            result = (translated, "translated" if translated else "unavailable")
            self._cache[cache_key] = result
            if translated:
                self.storage.save_translation(cache_key, language, text, translated, result[1])
                self.storage.add_translation_usage(len(text))
            return result
        except Exception as exc:  # noqa: BLE001
            logger.warning("Translation failed: %s", exc)
            return "", "failed"


class Storage:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        BRIEF_NOTES_DIR.mkdir(parents=True, exist_ok=True)
        with self.connection() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS articles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_id TEXT NOT NULL,
                    source_name TEXT NOT NULL,
                    url TEXT NOT NULL UNIQUE,
                    original_title TEXT NOT NULL,
                    translated_title TEXT NOT NULL,
                    original_summary TEXT NOT NULL,
                    translated_summary TEXT NOT NULL,
                    language TEXT NOT NULL,
                    category_ko TEXT NOT NULL,
                    country_code TEXT NOT NULL,
                    country_label TEXT NOT NULL,
                    region_label TEXT NOT NULL,
                    mentioned_countries TEXT NOT NULL,
                    published_at TEXT NOT NULL,
                    fetched_at TEXT NOT NULL,
                    urgency_score INTEGER NOT NULL,
                    urgency_label TEXT NOT NULL,
                    urgency_reasons TEXT NOT NULL,
                    trust_score INTEGER NOT NULL,
                    trust_label TEXT NOT NULL,
                    trust_reasons TEXT NOT NULL,
                    translation_status TEXT NOT NULL,
                    story_key TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    alerted INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_articles_story_key ON articles(story_key);
                CREATE INDEX IF NOT EXISTS idx_articles_fetched_at ON articles(fetched_at DESC);
                CREATE TABLE IF NOT EXISTS translation_cache (
                    cache_key TEXT PRIMARY KEY,
                    source_language TEXT NOT NULL,
                    source_text TEXT NOT NULL,
                    translated_text TEXT NOT NULL,
                    status TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_translation_cache_updated_at ON translation_cache(updated_at DESC);
                CREATE TABLE IF NOT EXISTS translation_usage (
                    usage_date TEXT PRIMARY KEY,
                    chars_used INTEGER NOT NULL,
                    request_count INTEGER NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS brief_notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    article_id INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    article_url TEXT NOT NULL,
                    source_name TEXT NOT NULL,
                    category_ko TEXT NOT NULL,
                    country_label TEXT NOT NULL,
                    note_path TEXT NOT NULL DEFAULT '',
                    brief_json TEXT NOT NULL,
                    memo TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_brief_notes_updated_at ON brief_notes(updated_at DESC);
                CREATE TABLE IF NOT EXISTS issue_candidate_alerts (
                    candidate_key TEXT PRIMARY KEY,
                    article_id INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    score REAL NOT NULL,
                    sent_at TEXT NOT NULL,
                    metadata_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_issue_candidate_alerts_sent_at
                ON issue_candidate_alerts(sent_at DESC);
                CREATE TABLE IF NOT EXISTS hidden_issue_candidates (
                    candidate_key TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    category_ko TEXT NOT NULL,
                    hidden_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_hidden_issue_candidates_hidden_at
                ON hidden_issue_candidates(hidden_at DESC);
                """
            )
            columns = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(brief_notes)").fetchall()
            }
            if "note_path" not in columns:
                conn.execute("ALTER TABLE brief_notes ADD COLUMN note_path TEXT NOT NULL DEFAULT ''")

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def upsert_articles(self, articles: list[ArticleRecord]) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        with self.connection() as conn:
            for item in articles:
                existing = conn.execute("SELECT alerted FROM articles WHERE url = ?", (item.url,)).fetchone()
                conn.execute(
                    """
                    INSERT INTO articles (
                        source_id, source_name, url, original_title, translated_title,
                        original_summary, translated_summary, language, category_ko,
                        country_code, country_label, region_label, mentioned_countries,
                        published_at, fetched_at, urgency_score, urgency_label, urgency_reasons,
                        trust_score, trust_label, trust_reasons, translation_status, story_key,
                        metadata_json, alerted
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(url) DO UPDATE SET
                        translated_title = excluded.translated_title,
                        translated_summary = excluded.translated_summary,
                        category_ko = excluded.category_ko,
                        country_code = excluded.country_code,
                        country_label = excluded.country_label,
                        region_label = excluded.region_label,
                        mentioned_countries = excluded.mentioned_countries,
                        fetched_at = excluded.fetched_at,
                        urgency_score = excluded.urgency_score,
                        urgency_label = excluded.urgency_label,
                        urgency_reasons = excluded.urgency_reasons,
                        trust_score = excluded.trust_score,
                        trust_label = excluded.trust_label,
                        trust_reasons = excluded.trust_reasons,
                        translation_status = excluded.translation_status,
                        metadata_json = excluded.metadata_json
                    """,
                    (
                        item.source_id,
                        item.source_name,
                        item.url,
                        item.original_title,
                        item.translated_title,
                        item.original_summary,
                        item.translated_summary,
                        item.language,
                        item.category_ko,
                        item.country_code,
                        item.country_label,
                        item.region_label,
                        json.dumps(item.mentioned_countries, ensure_ascii=False),
                        item.published_at.isoformat(),
                        item.fetched_at.isoformat(),
                        item.urgency_score,
                        item.urgency_label,
                        json.dumps(item.urgency_reasons, ensure_ascii=False),
                        item.trust_score,
                        item.trust_label,
                        json.dumps(item.trust_reasons, ensure_ascii=False),
                        item.translation_status,
                        item.story_key,
                        json.dumps(item.metadata, ensure_ascii=False),
                        0 if existing is None else existing["alerted"],
                    ),
                )
                results.append({"article": item, "is_new": existing is None, "was_alerted": False if existing is None else bool(existing["alerted"])})
        return results

    def mark_alerted(self, url: str) -> None:
        with self.connection() as conn:
            conn.execute("UPDATE articles SET alerted = 1 WHERE url = ?", (url,))

    def get_translation(self, cache_key: str) -> tuple[str, str] | None:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT translated_text, status FROM translation_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
        if row is None:
            return None
        return row["translated_text"], row["status"]

    def save_translation(
        self,
        cache_key: str,
        source_language: str,
        source_text: str,
        translated_text: str,
        status: str,
    ) -> None:
        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO translation_cache (
                    cache_key, source_language, source_text, translated_text, status, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    translated_text = excluded.translated_text,
                    status = excluded.status,
                    updated_at = excluded.updated_at
                """,
                (
                    cache_key,
                    source_language,
                    source_text,
                    translated_text,
                    status,
                    utc_now().isoformat(),
                ),
            )

    def get_today_translation_usage(self) -> dict[str, int]:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT chars_used, request_count FROM translation_usage WHERE usage_date = ?",
                (today_key(),),
            ).fetchone()
        if row is None:
            return {"chars_used": 0, "request_count": 0}
        return {"chars_used": int(row["chars_used"]), "request_count": int(row["request_count"])}

    def add_translation_usage(self, chars_used: int) -> None:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT chars_used, request_count FROM translation_usage WHERE usage_date = ?",
                (today_key(),),
            ).fetchone()
            current_chars = 0 if row is None else int(row["chars_used"])
            current_requests = 0 if row is None else int(row["request_count"])
            conn.execute(
                """
                INSERT INTO translation_usage (usage_date, chars_used, request_count, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(usage_date) DO UPDATE SET
                    chars_used = excluded.chars_used,
                    request_count = excluded.request_count,
                    updated_at = excluded.updated_at
                """,
                (
                    today_key(),
                    current_chars + chars_used,
                    current_requests + 1,
                    utc_now().isoformat(),
                ),
            )

    def list_articles(self, *, limit: int, category: str | None, country: str | None, region: str | None, urgent_only: bool, sort: str) -> list[dict[str, Any]]:
        where: list[str] = []
        params: list[Any] = []
        if category:
            where.append("category_ko = ?")
            params.append(category)
        if country:
            where.append("country_code = ?")
            params.append(country)
        if region:
            where.append("region_label = ?")
            params.append(region)
        if urgent_only:
            where.append("urgency_score >= 14")
        order_map = {
            "urgency_desc": "urgency_score DESC, published_at DESC",
            "urgency_asc": "urgency_score ASC, published_at DESC",
            "trust_desc": "trust_score DESC, published_at DESC",
            "trust_asc": "trust_score ASC, published_at DESC",
            "latest": "published_at DESC",
            "oldest": "published_at ASC",
        }
        order_sql = order_map.get(sort, order_map["urgency_desc"])
        where_sql = f"WHERE {' AND '.join(where)}" if where else ""
        params.append(limit)
        with self.connection() as conn:
            rows = conn.execute(f"SELECT * FROM articles {where_sql} ORDER BY {order_sql} LIMIT ?", params).fetchall()
        items: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["mentioned_countries"] = json.loads(item["mentioned_countries"])
            item["urgency_reasons"] = json.loads(item["urgency_reasons"])
            item["trust_reasons"] = json.loads(item["trust_reasons"])
            item["metadata_json"] = json.loads(item["metadata_json"])
            items.append(item)
        return items

    def get_article(self, article_id: int) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM articles WHERE id = ?", (article_id,)).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["mentioned_countries"] = json.loads(item["mentioned_countries"])
        item["urgency_reasons"] = json.loads(item["urgency_reasons"])
        item["trust_reasons"] = json.loads(item["trust_reasons"])
        item["metadata_json"] = json.loads(item["metadata_json"])
        return item

    def list_recent_articles(self, limit: int = 120) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM articles ORDER BY urgency_score DESC, trust_score DESC, published_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        items: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["mentioned_countries"] = json.loads(item["mentioned_countries"])
            item["urgency_reasons"] = json.loads(item["urgency_reasons"])
            item["trust_reasons"] = json.loads(item["trust_reasons"])
            item["metadata_json"] = json.loads(item["metadata_json"])
            items.append(item)
        return items

    def list_recent_articles_window(self, hours: int = 24, limit: int = 160) -> list[dict[str, Any]]:
        cutoff = utc_now() - timedelta(hours=max(1, hours))
        with self.connection() as conn:
            rows = conn.execute(
                """
                SELECT * FROM articles
                ORDER BY urgency_score DESC, trust_score DESC, published_at DESC
                LIMIT 400
                """,
            ).fetchall()
        items: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            published_at = parse_datetime(item["published_at"])
            if published_at < cutoff:
                continue
            item["mentioned_countries"] = json.loads(item["mentioned_countries"])
            item["urgency_reasons"] = json.loads(item["urgency_reasons"])
            item["trust_reasons"] = json.loads(item["trust_reasons"])
            item["metadata_json"] = json.loads(item["metadata_json"])
            items.append(item)
            if len(items) >= limit:
                break
        return items

    def reclassify_recent_articles(self, limit: int = 1000) -> int:
        with self.connection() as conn:
            rows = conn.execute(
                """
                SELECT id, original_title, original_summary, source_name, country_code, category_ko, story_key
                FROM articles
                ORDER BY fetched_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            updated = 0
            for row in rows:
                item = dict(row)
                new_category, _ = category_from_text(
                    item.get("original_title", ""),
                    item.get("original_summary", ""),
                    "",
                )
                new_story_key = story_key(
                    item.get("original_title", ""),
                    new_category,
                    item.get("country_code", ""),
                )
                if new_category != item.get("category_ko") or new_story_key != item.get("story_key"):
                    conn.execute(
                        """
                        UPDATE articles
                        SET category_ko = ?, story_key = ?
                        WHERE id = ?
                        """,
                        (new_category, new_story_key, int(item["id"])),
                    )
                    updated += 1
        return updated

    def was_issue_candidate_alerted_recently(self, candidate_key: str, cooldown_minutes: int) -> bool:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT sent_at FROM issue_candidate_alerts WHERE candidate_key = ?",
                (candidate_key,),
            ).fetchone()
        if row is None:
            return False
        sent_at = parse_datetime(row["sent_at"])
        return sent_at >= utc_now() - timedelta(minutes=max(1, cooldown_minutes))

    def save_issue_candidate_alert(self, candidate: dict[str, Any]) -> None:
        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO issue_candidate_alerts (
                    candidate_key, article_id, title, score, sent_at, metadata_json
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(candidate_key) DO UPDATE SET
                    article_id = excluded.article_id,
                    title = excluded.title,
                    score = excluded.score,
                    sent_at = excluded.sent_at,
                    metadata_json = excluded.metadata_json
                """,
                (
                    candidate["candidate_key"],
                    int(candidate["article_id"]),
                    candidate["title"],
                    float(candidate["score"]),
                    utc_now().isoformat(),
                    json.dumps(candidate, ensure_ascii=False),
                ),
            )

    def list_issue_candidate_alerts(self, limit: int = 10) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM issue_candidate_alerts ORDER BY sent_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        items: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["metadata_json"] = json.loads(item["metadata_json"])
            items.append(item)
        return items

    def list_related_articles(self, article: dict[str, Any], limit: int = 8) -> list[dict[str, Any]]:
        articles = self.list_recent_articles(limit=160)
        selected_keywords = set(
            extract_keywords(
                " ".join(
                    filter(
                        None,
                        [
                            article.get("translated_title") or article.get("original_title", ""),
                            article.get("original_summary", ""),
                        ],
                    )
                ),
                limit=8,
            )
        )
        related: list[tuple[float, dict[str, Any]]] = []
        for item in articles:
            if item.get("id") == article.get("id"):
                continue
            same_story = bool(article.get("story_key")) and item.get("story_key") == article.get("story_key")
            item_keywords = set(
                extract_keywords(
                    " ".join(
                        filter(
                            None,
                            [
                                item.get("translated_title") or item.get("original_title", ""),
                                item.get("original_summary", ""),
                            ],
                        )
                    ),
                    limit=8,
                )
            )
            overlap = len(selected_keywords & item_keywords)
            if not same_story and overlap == 0:
                continue
            if (
                not same_story
                and item.get("category_ko") != article.get("category_ko")
                and overlap < 2
            ):
                continue
            score = (24 if same_story else 0) + (overlap * 4)
            if item.get("category_ko") == article.get("category_ko"):
                score += 3
            if item.get("country_code") == article.get("country_code"):
                score += 2
            if set(item.get("mentioned_countries", [])) & set(article.get("mentioned_countries", [])):
                score += 2
            score += float(item.get("urgency_score", 0)) * 0.15
            if score > 0:
                related.append((score, item))
        related.sort(key=lambda pair: pair[0], reverse=True)
        return [item for _, item in related[:limit]]

    def save_brief_note(self, article: dict[str, Any], brief: dict[str, Any], memo: str) -> int:
        now = utc_now().isoformat()
        title = article.get("translated_title") or article.get("original_title") or ""
        filename = f"{datetime.now(APP_TIMEZONE).strftime('%Y%m%d-%H%M%S')}-{slugify_filename(title)}.md"
        note_path = BRIEF_NOTES_DIR / filename
        note_path.write_text(render_brief_markdown(article, brief, memo), encoding="utf-8")
        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO brief_notes (
                    article_id, title, article_url, source_name, category_ko, country_label,
                    note_path, brief_json, memo, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(article.get("id")),
                    title,
                    article.get("url") or "",
                    article.get("source_name") or "",
                    article.get("category_ko") or "",
                    article.get("country_label") or "",
                    str(note_path),
                    json.dumps(brief, ensure_ascii=False),
                    memo,
                    now,
                    now,
                ),
            )
            note_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        return int(note_id)

    def list_brief_notes(self, limit: int = 30) -> list[dict[str, Any]]:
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
            row = conn.execute(
                "SELECT * FROM brief_notes WHERE id = ?",
                (note_id,),
            ).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["brief_json"] = json.loads(item["brief_json"])
        return item

    def get_latest_brief_note_by_article(self, article_id: int) -> dict[str, Any] | None:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT * FROM brief_notes WHERE article_id = ? ORDER BY updated_at DESC LIMIT 1",
                (article_id,),
            ).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["brief_json"] = json.loads(item["brief_json"])
        return item

    def hide_issue_candidate(self, candidate_key: str, title: str, category_ko: str) -> None:
        now = utc_now().isoformat()
        with self.connection() as conn:
            conn.execute(
                """
                INSERT INTO hidden_issue_candidates (candidate_key, title, category_ko, hidden_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(candidate_key) DO UPDATE SET
                    title = excluded.title,
                    category_ko = excluded.category_ko,
                    hidden_at = excluded.hidden_at
                """,
                (candidate_key, title, category_ko, now),
            )

    def hidden_issue_candidate_keys(self) -> set[str]:
        with self.connection() as conn:
            rows = conn.execute("SELECT candidate_key FROM hidden_issue_candidates").fetchall()
        return {str(row["candidate_key"]) for row in rows}

    def list_hidden_issue_candidates(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM hidden_issue_candidates ORDER BY hidden_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def unhide_issue_candidate(self, candidate_key: str) -> None:
        with self.connection() as conn:
            conn.execute("DELETE FROM hidden_issue_candidates WHERE candidate_key = ?", (candidate_key,))

    def stats(self) -> dict[str, Any]:
        usage = self.get_today_translation_usage()
        effective_usage = min(usage["chars_used"] + PAPAGO_SAFETY_MARGIN, PAPAGO_DAILY_LIMIT)
        with self.connection() as conn:
            total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
            urgent = conn.execute("SELECT COUNT(*) FROM articles WHERE urgency_score >= 14").fetchone()[0]
            latest = conn.execute("SELECT MAX(fetched_at) FROM articles").fetchone()[0]
        return {
            "total_articles": total,
            "urgent_articles": urgent,
            "last_fetched_at": latest,
            "papago_chars_used_today": usage["chars_used"],
            "papago_chars_effective_today": effective_usage,
            "papago_requests_today": usage["request_count"],
            "papago_daily_limit": PAPAGO_DAILY_LIMIT,
            "papago_safety_margin": PAPAGO_SAFETY_MARGIN,
            "papago_usage_percent": round((effective_usage / PAPAGO_DAILY_LIMIT) * 100, 2) if PAPAGO_DAILY_LIMIT else 0,
            "papago_translation_enabled": NEWS_TRANSLATION_MODE != "off" and effective_usage < PAPAGO_DAILY_LIMIT,
            "translation_mode": NEWS_TRANSLATION_MODE,
        }


class Fetcher:
    user_agent = "PlaygroundNewsAlerts/3.0"

    async def fetch_source(self, client: httpx.AsyncClient, source: SourceConfig, translator: Translator) -> list[ArticleRecord]:
        response = await client.get(source.url, headers={"User-Agent": self.user_agent}, timeout=8.0, follow_redirects=True)
        response.raise_for_status()
        if source.kind != "rss":
            return []
        root = ET.fromstring(response.text)
        items = root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")
        fetched_at = utc_now()
        records: list[ArticleRecord] = []
        for node in items[:MAX_ITEMS_PER_SOURCE]:
            title = self._text(node, "title") or self._text(node, "{http://www.w3.org/2005/Atom}title")
            link = self._text(node, "link") or self._atom_link(node)
            if not title or not link:
                continue
            description = self._text(node, "description") or self._text(node, "{http://www.w3.org/2005/Atom}summary") or ""
            raw_summary = BeautifulSoup(description, "html.parser").get_text(" ", strip=True)
            compact_summary = build_compact_summary(title, raw_summary)
            combined = f"{title} {raw_summary}"
            category_ko, category_hits = category_from_text(title, raw_summary, source.category)
            country_code, country_label, region_label, mentioned = country_from_text(combined, source.country)
            urgency_score, article_urgency_label, urgency_reasons = urgency_from_text(combined, source.priority, category_hits)
            trust_score, article_trust_label, trust_reasons = trust_from_article(source.name, source.url, title, raw_summary, source.language, mentioned)
            translated_title, title_status = await translator.translate(client, title, source.language)
            if urgency_score >= SUMMARY_TRANSLATION_MIN_URGENCY:
                translated_summary, summary_status = await translator.translate(client, compact_summary, source.language)
            else:
                translated_summary, summary_status = "", "deferred"
            translation_status = summary_status if summary_status != "empty" else title_status
            records.append(
                ArticleRecord(
                    source_id=source.id,
                    source_name=source.name,
                    url=link.strip(),
                    original_title=" ".join(title.split()),
                    translated_title=translated_title,
                    original_summary=compact_summary,
                    translated_summary=translated_summary,
                    language=source.language,
                    category_ko=category_ko,
                    country_code=country_code,
                    country_label=country_label,
                    region_label=region_label,
                    mentioned_countries=mentioned,
                    published_at=parse_datetime(self._text(node, "pubDate") or self._text(node, "{http://www.w3.org/2005/Atom}updated")),
                    fetched_at=fetched_at,
                    urgency_score=urgency_score,
                    urgency_label=article_urgency_label,
                    urgency_reasons=urgency_reasons,
                    trust_score=trust_score,
                    trust_label=article_trust_label,
                    trust_reasons=trust_reasons,
                    translation_status=translation_status,
                    story_key=story_key(title, category_ko, country_code),
                    metadata={"source_url": source.url},
                )
            )
        return records

    @staticmethod
    def _text(node: ET.Element, tag: str) -> str | None:
        found = node.find(tag)
        return found.text.strip() if found is not None and found.text else None

    @staticmethod
    def _atom_link(node: ET.Element) -> str | None:
        for child in node.findall("{http://www.w3.org/2005/Atom}link"):
            href = child.attrib.get("href")
            if href:
                return href
        return None


class TelegramNotifier:
    def __init__(
        self,
        token: str,
        chat_id: str,
        threshold: int = 18,
        breaking_categories: set[str] | None = None,
        issue_categories: set[str] | None = None,
    ) -> None:
        self.token = token
        self.chat_id = chat_id
        self.threshold = threshold
        self.breaking_categories = breaking_categories or set()
        self.issue_categories = issue_categories or set()

    @property
    def enabled(self) -> bool:
        return bool(self.token and self.chat_id)

    @staticmethod
    def _category_allowed(category: str, allowed: set[str]) -> bool:
        return not allowed or category in allowed

    async def send(self, client: httpx.AsyncClient, article: ArticleRecord) -> bool:
        if (
            not self.enabled
            or article.urgency_score < self.threshold
            or not self._category_allowed(article.category_ko, self.breaking_categories)
        ):
            return False
        text = (
            "[\uc18d\ubcf4 \ud6c4\ubcf4]\n"
            f"{article.translated_title or article.original_title}\n\n"
            f"\ubd84\ub958: {article.category_ko}\n"
            f"\uad6d\uac00: {article.country_label} ({article.region_label})\n"
            f"\uae34\uae09\ub3c4: {article.urgency_label} {article.urgency_score}\uc810\n"
            f"\uc2e0\ub8b0\ub3c4: {article.trust_label} {article.trust_score}\uc810\n"
            f"\uae30\uc0ac \uc2dc\uac01: {format_local_datetime(article.published_at)}\n"
            f"\uc218\uc9d1 \uc2dc\uac01: {format_local_datetime(article.fetched_at)}\n"
            f"{article.url}"
        )
        response = await client.post(
            f"https://api.telegram.org/bot{self.token}/sendMessage",
            json={"chat_id": self.chat_id, "text": text},
            timeout=10.0,
        )
        response.raise_for_status()
        return True

    async def send_issue_candidate(self, client: httpx.AsyncClient, candidate: dict[str, Any]) -> bool:
        if (
            not self.enabled
            or not self._category_allowed(str(candidate.get("category_ko", "")), self.issue_categories)
        ):
            return False
        keywords = ", ".join(candidate.get("keywords", [])[:4]) or "-"
        reasons = ", ".join(candidate.get("reasons", [])[:4]) or "-"
        text = (
            "[\uc774\uc288 \ud6c4\ubcf4]\n"
            f"{candidate.get('title', '-')}\n\n"
            f"\ubd84\ub958: {candidate.get('category_ko', '-')}\n"
            f"\uad6d\uac00: {candidate.get('country_label', '-')}\n"
            f"\ud6c4\ubcf4 \uc810\uc218: {candidate.get('score', 0)}\uc810\n"
            f"\uc810\uc218 \uc0b0\uc815: {candidate.get('score_formula', '-')}\n"
            f"\uc911\ubcf5 \uae30\uc0ac: {candidate.get('article_count', 0)}\uac74\n"
            f"\ucd9c\ucc98 \uc218: {candidate.get('source_count', 0)}\uac1c\n"
            f"\ud0a4\uc6cc\ub4dc: {keywords}\n"
            f"\uc120\uc815 \uadfc\uac70: {reasons}\n"
            f"\ub300\ud45c \uae30\uc0ac \uc2dc\uac01: {format_local_datetime(candidate.get('published_at'))}\n"
            f"\uc218\uc9d1 \uc2dc\uac01: {format_local_datetime(candidate.get('fetched_at'))}\n"
            f"{candidate.get('url', '-')}"
        )
        response = await client.post(
            f"https://api.telegram.org/bot{self.token}/sendMessage",
            json={"chat_id": self.chat_id, "text": text},
            timeout=10.0,
        )
        response.raise_for_status()
        return True


class NewsEngine:
    def __init__(self, storage: Storage, sources: list[SourceConfig], translator: Translator, notifier: TelegramNotifier) -> None:
        self.storage = storage
        self.sources = sources
        self.translator = translator
        self.notifier = notifier
        self.fetcher = Fetcher()
        self._lock = asyncio.Lock()
        self._next_due = {source.id: 0.0 for source in sources}

    async def refresh_all(self) -> dict[str, Any]:
        async with self._lock:
            async with httpx.AsyncClient() as client:
                batches = await asyncio.gather(*(self._safe_fetch(client, source) for source in self.sources))
                unique = self._dedupe([article for batch in batches for article in batch])
                saved = self.storage.upsert_articles(unique)
                alerts = await self._send_alerts(client, saved)
                issue_alerts = await self._send_issue_candidate_alerts(client)
        return {
            "sources": len(self.sources),
            "unique_articles": len(unique),
            "alerts_sent": alerts,
            "issue_alerts_sent": issue_alerts,
        }

    async def scheduler_loop(self, stop_event: asyncio.Event) -> None:
        async with httpx.AsyncClient() as client:
            while not stop_event.is_set():
                now = asyncio.get_running_loop().time()
                due = [source for source in self.sources if now >= self._next_due[source.id]]
                if due:
                    batches = await asyncio.gather(*(self._safe_fetch(client, source) for source in due))
                    unique = self._dedupe([article for batch in batches for article in batch])
                    saved = self.storage.upsert_articles(unique)
                    await self._send_alerts(client, saved)
                    await self._send_issue_candidate_alerts(client)
                    for source in due:
                        self._next_due[source.id] = now + max(20, source.poll_seconds)
                await asyncio.sleep(5)

    async def _safe_fetch(self, client: httpx.AsyncClient, source: SourceConfig) -> list[ArticleRecord]:
        try:
            return await self.fetcher.fetch_source(client, source, self.translator)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Fetch failed for %s: %s", source.id, exc)
            return []

    async def _send_alerts(self, client: httpx.AsyncClient, results: list[dict[str, Any]]) -> int:
        sent = 0
        for result in results:
            if not result["is_new"] or result["was_alerted"]:
                continue
            article = result["article"]
            try:
                if await self.notifier.send(client, article):
                    self.storage.mark_alerted(article.url)
                    sent += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning("Telegram send failed: %s", exc)
        return sent

    async def _send_issue_candidate_alerts(self, client: httpx.AsyncClient) -> int:
        recent_articles = self.storage.list_recent_articles_window(
            hours=ISSUE_CANDIDATE_WINDOW_HOURS,
            limit=160,
        )
        candidates = build_issue_candidates(recent_articles, limit=ISSUE_CANDIDATE_DASHBOARD_LIMIT)
        sent = 0
        for candidate in candidates:
            if sent >= ISSUE_CANDIDATE_ALERT_LIMIT:
                break
            if float(candidate.get("score", 0)) < ISSUE_CANDIDATE_ALERT_THRESHOLD:
                continue
            if int(candidate.get("article_count", 0)) < ISSUE_CANDIDATE_ALERT_MIN_ARTICLES:
                continue
            candidate_key = candidate.get("candidate_key", "")
            if not candidate_key:
                continue
            if self.storage.was_issue_candidate_alerted_recently(
                candidate_key,
                ISSUE_CANDIDATE_ALERT_COOLDOWN_MINUTES,
            ):
                continue
            try:
                if await self.notifier.send_issue_candidate(client, candidate):
                    self.storage.save_issue_candidate_alert(candidate)
                    sent += 1
            except Exception as exc:  # noqa: BLE001
                logger.warning("Issue candidate Telegram send failed: %s", exc)
        return sent

    @staticmethod
    def _dedupe(articles: list[ArticleRecord]) -> list[ArticleRecord]:
        best: dict[str, ArticleRecord] = {}
        for article in sorted(articles, key=lambda item: (item.urgency_score, item.published_at), reverse=True):
            if article.story_key not in best:
                best[article.story_key] = article
        return list(best.values())


storage = Storage(DB_PATH)
sources = load_sources()
translator = Translator(PAPAGO_CLIENT_ID, PAPAGO_CLIENT_SECRET, storage)
notifier = TelegramNotifier(
    TELEGRAM_BOT_TOKEN,
    TELEGRAM_CHAT_ID,
    breaking_categories=TELEGRAM_BREAKING_CATEGORIES,
    issue_categories=TELEGRAM_ISSUE_CATEGORIES,
)
engine = NewsEngine(storage, sources, translator, notifier)
stop_event = asyncio.Event()
scheduler_task: asyncio.Task | None = None


DASHBOARD_HTML = """
<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>뉴스 레이더</title>
  <style>
    body { margin: 0; font-family: "Malgun Gothic", sans-serif; background: linear-gradient(135deg, #f7f3ea, #e9e2d3); color: #1f2430; }
    .wrap { max-width: 1280px; margin: 0 auto; padding: 28px 18px 48px; }
    .panel { background: rgba(255,255,255,0.82); border: 1px solid rgba(31,36,48,0.1); border-radius: 22px; box-shadow: 0 14px 36px rgba(31,36,48,0.06); }
    .hero { padding: 24px; margin-bottom: 16px; }
    .hero h1 { margin: 0 0 8px; font-size: clamp(30px, 5vw, 54px); }
    .subtle { color: #5e6472; font-size: 14px; }
    .stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; margin-bottom: 16px; }
    .stat { padding: 18px; }
    .stat-wide { grid-column: 1 / -1; }
    .toolbar { display: flex; flex-wrap: wrap; gap: 10px; padding: 14px; margin-bottom: 16px; }
    select, button { padding: 11px 14px; border-radius: 999px; border: 1px solid rgba(31,36,48,0.12); background: white; font: inherit; }
    button { background: #b13a24; color: white; border: none; cursor: pointer; }
    .help { padding: 16px; margin-bottom: 16px; }
    .help-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
    .help h3 { margin: 0 0 10px; font-size: 18px; }
    .help ul { margin: 0; padding-left: 18px; }
    .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 14px; }
    .card { padding: 18px; }
    .meta { color: #5e6472; font-size: 13px; margin-bottom: 10px; }
    .toast { margin-top: 12px; padding: 12px 14px; border-radius: 14px; background: #e8f6ec; color: #146c2e; font-size: 14px; }
    .badges, .chips { display: flex; flex-wrap: wrap; gap: 6px; margin: 8px 0; }
    .chip, .badge { padding: 4px 10px; border-radius: 999px; font-size: 12px; }
    .chip { background: #fff6f1; color: #b13a24; }
    .action-btn { display: inline-block; margin-top: 10px; padding: 9px 12px; border-radius: 999px; background: #1f2430; color: white; border: none; cursor: pointer; font: inherit; }
    .note-box { width: 100%; min-height: 120px; border-radius: 14px; border: 1px solid rgba(31,36,48,0.12); padding: 12px; font: inherit; resize: vertical; margin-top: 12px; }
    .meter { margin-top: 10px; }
    .meter-bar { width: 100%; height: 12px; background: #eceff3; border-radius: 999px; overflow: hidden; }
    .meter-fill { height: 100%; border-radius: 999px; transition: width .25s ease; }
    .meter-meta { display: flex; justify-content: space-between; gap: 10px; margin-top: 8px; color: #5e6472; font-size: 12px; }
    .badge.urgent { background: #fde8e8; color: #9b1c1c; }
    .badge.watch { background: #fff5db; color: #8a5a00; }
    .badge.normal { background: #eceff3; color: #48525f; }
    .badge.trust-high { background: #e8f6ec; color: #146c2e; }
    .badge.trust-mid { background: #fff5db; color: #8a5a00; }
    .badge.trust-low { background: #fde8e8; color: #9b1c1c; }
    .badge.trust-pending { background: #eceff3; color: #48525f; }
    .dual { display: grid; gap: 8px; margin: 12px 0; }
    .box { background: rgba(243,239,231,0.75); padding: 12px; border-radius: 14px; }
    a { color: #b13a24; text-decoration: none; font-weight: 700; }
    @media (max-width: 900px) { .help-grid { grid-template-columns: 1fr; } }
  </style>
</head>
<body>
  <div class="wrap">
    <section class="panel hero">
      <h1>뉴스 레이더</h1>
      <div class="subtle">국가명 한글 표시, 긴급도 기준 공개, 신뢰도 근거 표시, 정렬 옵션을 한 번에 제공합니다.</div>
      <div class="subtle" id="updatedAt">최근 업데이트: -</div>
    </section>
    <section class="stats" id="stats"></section>
    <section class="panel toolbar">
      <button id="refreshBtn">지금 새로고침</button>
      <select id="category"></select>
      <select id="country"></select>
      <select id="region"></select>
      <select id="urgentOnly"><option value="0">전체 기사</option><option value="1">긴급 기사만</option></select>
      <select id="sort"><option value="urgency_desc">긴급점수 높은순</option><option value="urgency_asc">긴급점수 낮은순</option><option value="trust_desc">신뢰점수 높은순</option><option value="trust_asc">신뢰점수 낮은순</option><option value="latest">최신순</option><option value="oldest">오래된순</option></select>
    </section>
    <section class="panel help">
      <div class="help-grid">
        <div><h3>긴급도 기준</h3><ul id="urgencyHelp"></ul></div>
        <div><h3>신뢰도 기준</h3><ul id="trustHelp"></ul></div>
      </div>
    </section>
    <section class="panel help">
      <div class="help-grid">
        <div>
          <h3>오늘의 이슈 후보</h3>
          <div class="subtle">최근 48시간 기사 기준으로, AI가 점수순 상위 10개 이슈 후보를 추천합니다. 직접 보고 브리프를 만들 이슈를 고르세요.</div>
          <select id="issueCategory" style="margin-top:10px;"></select>
          <div id="issueCandidates" class="grid" style="margin-top:12px;"></div>
        </div>
        <div>
          <h3>선택 이슈 브리프</h3>
          <div class="subtle">정답을 단정하지 않고, 찬성·우호 반응과 반대·비판 반응을 함께 보여주는 균형형 브리프입니다.</div>
          <div id="briefPanel" class="card" style="margin-top:12px; background:rgba(243,239,231,0.75); border-radius:14px;">이슈 후보에서 브리프 만들기를 누르면 여기 표시됩니다.</div>
          <div id="saveToast"></div>
        </div>
      </div>
    </section>
    <section class="panel help">
      <h3>저장된 브리프 메모장</h3>
      <div class="subtle">원문 링크와 함께 브리프를 저장해두고, 나중에 플랫폼·톤·길이만 붙여 콘텐츠 초안으로 넘길 수 있습니다.</div>
    </section>
    <section class="panel help">
      <h3>최근 텔레그램 이슈 후보 알림</h3>
      <div class="subtle">대시보드 top10 후보 중 실제 발송된 이슈 후보를 최신순으로 보여줍니다.</div>
      <div id="issueCandidateAlerts" class="grid" style="margin-top:12px;"></div>
    </section>
    <section class="panel help">
      <h3>숨긴 이슈 후보</h3>
      <div class="subtle">지금은 보지 않을 후보를 여기서 다시 확인하고, 필요하면 복구해서 추천 목록으로 되돌릴 수 있습니다.</div>
      <div id="hiddenIssueCandidates" class="grid" style="margin-top:12px;"></div>
    </section>
    <section class="grid" id="articles"></section>
  </div>
  <script>
    async function fetchJSON(url, options) { const response = await fetch(url, options); return response.json(); }
    function buildOptions(select, items, emptyLabel) { select.innerHTML = `<option value="">${emptyLabel}</option>` + items.map(item => `<option value="${item.value}">${item.label}</option>`).join(''); }
    function timeText(value) { return value ? new Date(value).toLocaleString() : '-'; }
    function pruneLegacyBriefSection() {
      const alerts = document.getElementById('issueCandidateAlerts');
      const alertsSection = alerts ? alerts.closest('section') : null;
      const legacySection = alertsSection ? alertsSection.previousElementSibling : null;
      if (!legacySection) return;
      if (legacySection.querySelector('#briefPanel')) return;
      legacySection.remove();
    }
    function badgeClass(item) { if (item.urgency_label === '긴급') return 'badge urgent'; if (item.urgency_label === '주시') return 'badge watch'; return 'badge normal'; }
    function trustClass(item) { if (item.trust_label === '높음') return 'badge trust-high'; if (item.trust_label === '보통') return 'badge trust-mid'; if (item.trust_label === '주의') return 'badge trust-low'; return 'badge trust-pending'; }
    function usageColor(percent) { if (percent >= 95) return '#b42318'; if (percent >= 75) return '#d97706'; if (percent >= 50) return '#ca8a04'; return '#15803d'; }
    async function loadMeta() {
      const meta = await fetchJSON('/meta');
      buildOptions(document.getElementById('category'), meta.categories, '전체 카테고리');
      buildOptions(document.getElementById('country'), meta.countries, '전체 국가');
      buildOptions(document.getElementById('region'), meta.regions, '전체 권역');
      buildOptions(document.getElementById('issueCategory'), meta.issue_categories, '전체 이슈 카테고리');
      document.getElementById('urgencyHelp').innerHTML = meta.urgency_help.map(item => `<li>${item}</li>`).join('');
      document.getElementById('trustHelp').innerHTML = meta.trust_help.map(item => `<li>${item}</li>`).join('');
    }
    async function loadStats() {
      const data = await fetchJSON('/stats');
      const fill = Math.min(data.papago_usage_percent, 100);
      const color = usageColor(fill);
      document.getElementById('updatedAt').textContent = `최근 업데이트: ${timeText(data.last_fetched_at)}`;
      document.getElementById('stats').innerHTML = `<div class="panel stat"><strong>${data.total_articles}</strong><div>누적 기사</div></div><div class="panel stat"><strong>${data.urgent_articles}</strong><div>긴급 기사</div></div><div class="panel stat"><strong>${timeText(data.last_fetched_at)}</strong><div>최근 수집 시각</div></div><div class="panel stat"><strong>${data.papago_requests_today}</strong><div>Papago 오늘 요청 수</div></div><div class="panel stat"><strong>${data.papago_translation_enabled ? 'ON' : 'OFF'}</strong><div>Papago 번역 상태</div></div><div class="panel stat stat-wide"><strong>${data.papago_chars_effective_today.toLocaleString()} / ${data.papago_daily_limit.toLocaleString()}</strong><div>Papago 오늘 사용량 (${data.papago_usage_percent}%)</div><div class="meter"><div class="meter-bar"><div class="meter-fill" style="width:${fill}%; background:${color};"></div></div><div class="meter-meta"><span>실사용 ${data.papago_chars_used_today.toLocaleString()}자</span><span>보수 마진 +${data.papago_safety_margin.toLocaleString()}자 적용</span></div></div></div>`;
    }
    function renderCandidate(item) {
      const keywords = (item.keywords || []).map(v => `<span class="chip">${v}</span>`).join('');
      const reasons = (item.reasons || []).map(v => `<span class="chip">${v}</span>`).join('');
      return `<article class="panel card"><div class="meta">${item.rank || '-'}순위 | ${item.category_ko} | ${item.country_label} | 관련 기사 ${item.article_count}건 | 출처 ${item.source_count}곳</div><h3>${item.title}</h3><div class="badges"><span class="badge watch">이슈점수 ${item.score}</span><span class="badge ${item.urgency_score >= 18 ? 'urgent' : 'watch'}">긴급 ${item.urgency_score}</span><span class="badge ${item.trust_score >= 60 ? 'trust-high' : 'trust-mid'}">신뢰 ${item.trust_score}</span></div><div class="chips">${keywords}</div><div class="chips">${reasons}</div><div class="box"><strong>이슈점수 산정</strong><div>${item.score_formula || '-'}</div></div><div class="meta">대표 기사 시각: ${timeText(item.published_at)} | 수집 시각: ${timeText(item.fetched_at)}</div><a href="${item.url}" target="_blank" rel="noreferrer">대표 원문 보기</a><br><button class="action-btn" data-article-id="${item.article_id}">브리프 만들기</button> <button class="action-btn" data-hide-candidate="${item.candidate_key}" data-hide-title="${encodeURIComponent(item.title || '')}" data-hide-category="${encodeURIComponent(item.category_ko || '')}" style="background:#6b7280;">후보 숨기기</button></article>`;
    }
    function renderIssueCandidateAlert(item) {
      const meta = item.metadata_json || {};
      const keywords = (meta.keywords || []).map(v => `<span class="chip">${v}</span>`).join('');
      return `<article class="panel card"><div class="meta">${timeText(item.sent_at)} 발송 | ${meta.rank || '-'}순위 당시 후보</div><h3>${item.title}</h3><div class="badges"><span class="badge watch">이슈점수 ${meta.score || item.score}</span><span class="badge ${meta.urgency_score >= 18 ? 'urgent' : 'watch'}">긴급 ${meta.urgency_score || '-'}</span><span class="badge ${meta.trust_score >= 60 ? 'trust-high' : 'trust-mid'}">신뢰 ${meta.trust_score || '-'}</span></div><div class="chips">${keywords}</div><div class="box"><strong>점수 산정</strong><div>${meta.score_formula || '-'}</div></div><div class="meta">대표 기사 시각: ${timeText(meta.published_at)} | 수집 시각: ${timeText(meta.fetched_at)}</div><a href="${meta.url || '#'}" target="_blank" rel="noreferrer">대표 원문 보기</a></article>`;
    }
    function renderHiddenCandidate(item) {
      return `<article class="panel card"><div class="meta">${item.category_ko || '-'} | 숨긴 시각: ${timeText(item.hidden_at)}</div><h3>${item.title || '제목 없음'}</h3><div class="box"><strong>후보 키</strong><div>${item.candidate_key || '-'}</div></div><button class="action-btn" data-restore-candidate="${item.candidate_key || ''}">후보 복구</button></article>`;
    }
    async function openBriefForArticle(articleId) {
      document.getElementById('saveToast').innerHTML = '';
      const brief = await fetchJSON(`/brief/${articleId}`);
      document.getElementById('briefPanel').innerHTML = renderBrief(brief) + `<textarea id="briefMemo" class="note-box" placeholder="여기에 메모를 적어주세요. 예: 유튜브 쇼츠, 중립 톤, 60초 분량"></textarea><button id="saveBriefBtn" class="action-btn">브리프 저장</button>`;
      document.getElementById('saveBriefBtn').addEventListener('click', async () => {
        const memo = document.getElementById('briefMemo').value || '';
        const saved = await fetchJSON('/saved-briefs', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ article_id: articleId, memo })
        });
        if (!saved.error) {
          document.getElementById('briefMemo').value = '';
          const pathText = saved.note_path || '저장 경로를 찾지 못했습니다.';
          document.getElementById('saveToast').innerHTML = `<div class="toast"><strong>브리프 저장 완료</strong><div>${pathText}</div></div>`;
        }
      });
    }
    function renderBrief(data) {
      if (data.error) {
        return '브리프를 불러오지 못했습니다.';
      }
      const keywords = (data.keywords || []).map(v => `<span class="chip">${v}</span>`).join('');
      const cautions = (data.caution_points || []).map(v => `<li>${v}</li>`).join('');
      const related = (data.related_titles || []).map(v => `<li>${v}</li>`).join('');
      const hooks = (data.content_hooks || []).map(v => `<li>${v}</li>`).join('');
      return `<div class="meta">${data.selected_article.source_name} | ${data.selected_article.category_ko} | ${data.selected_article.country_label}</div><h3>${data.selected_article.title}</h3><div class="chips">${keywords}</div><div class="box"><strong>핵심 요약</strong><div>${data.core_summary}</div></div><div class="box"><strong>왜 지금 중요한가</strong><div>${data.why_now}</div></div><div class="box"><strong>찬성·우호 반응 예상</strong><div>${data.supportive_reaction}</div></div><div class="box"><strong>반대·비판 반응 예상</strong><div>${data.critical_reaction}</div></div><div class="box"><strong>해외 반응 포인트</strong><div>${data.international_reaction}</div></div><div class="box"><strong>한국 독자 관점</strong><div>${data.korean_audience_angle}</div></div><div class="box"><strong>콘텐츠 포인트</strong><ul>${hooks}</ul></div><div class="box"><strong>주의할 점</strong><ul>${cautions}</ul></div><div class="box"><strong>같이 보면 좋은 관련 기사</strong><ul>${related || '<li>관련 기사 없음</li>'}</ul></div><a href="${data.selected_article.url}" target="_blank" rel="noreferrer">선택 기사 원문 보기</a>`;
    }
    async function loadIssueCandidates() {
      const params = new URLSearchParams({ limit: '10', category: document.getElementById('issueCategory').value });
      const data = await fetchJSON(`/issue-candidates?${params.toString()}`);
      const target = document.getElementById('issueCandidates');
      target.innerHTML = data.items.map(renderCandidate).join('') || '<article class="panel card"><h3>아직 추천할 이슈 후보가 없습니다.</h3></article>';
      target.querySelectorAll('[data-article-id]').forEach(button => {
        button.addEventListener('click', async () => {
          await openBriefForArticle(button.getAttribute('data-article-id'));
        });
      });
      target.querySelectorAll('[data-hide-candidate]').forEach(button => {
        button.addEventListener('click', async () => {
          await fetchJSON('/issue-candidates/hide', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              candidate_key: button.getAttribute('data-hide-candidate'),
              title: decodeURIComponent(button.getAttribute('data-hide-title') || ''),
              category_ko: decodeURIComponent(button.getAttribute('data-hide-category') || ''),
            }),
          });
          await Promise.all([loadIssueCandidates(), loadHiddenIssueCandidates()]);
        });
      });
    }
    async function loadIssueCandidateAlerts() {
      const data = await fetchJSON('/issue-candidate-alerts');
      document.getElementById('issueCandidateAlerts').innerHTML = data.items.map(renderIssueCandidateAlert).join('') || '<article class="panel card"><h3>아직 발송된 이슈 후보 알림이 없습니다.</h3></article>';
    }
    async function loadHiddenIssueCandidates() {
      const data = await fetchJSON('/hidden-issue-candidates');
      const target = document.getElementById('hiddenIssueCandidates');
      target.innerHTML = data.items.map(renderHiddenCandidate).join('') || '<article class="panel card"><h3>숨긴 이슈 후보가 없습니다.</h3></article>';
      target.querySelectorAll('[data-restore-candidate]').forEach(button => {
        button.addEventListener('click', async () => {
          await fetchJSON('/hidden-issue-candidates/restore', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ candidate_key: button.getAttribute('data-restore-candidate') }),
          });
          await Promise.all([loadIssueCandidates(), loadHiddenIssueCandidates()]);
        });
      });
    }
    function renderCard(item) {
      const urgencyReasons = (item.urgency_reasons || []).map(v => `<span class="chip">${v}</span>`).join('');
      const trustReasons = (item.trust_reasons || []).map(v => `<span class="chip">${v}</span>`).join('');
      const mentioned = (item.mentioned_countries || []).join(', ') || '-';
      const translatedTitle = item.translated_title || item.original_title;
      let translatedSummary = item.translated_summary || '';
      if (!translatedSummary) {
        if (item.translation_status === 'disabled') translatedSummary = '번역 OFF 모드입니다. 해외기사는 원문 기반 브리프와 프롬프트로 이어집니다.';
        else if (item.translation_status === 'daily-limit') translatedSummary = '번역 사용량이 한도에 닿아 오늘은 원문 기준으로 이어집니다.';
        else translatedSummary = '핵심 요약 번역은 사용량과 한도를 고려해 짧게 제공합니다.';
      }
      return `<article class="panel card"><div class="meta">${item.source_name} | ${item.category_ko} | ${item.country_label} | ${item.region_label}</div><h3>${translatedTitle}</h3><div class="badges"><span class="${badgeClass(item)}">긴급도 ${item.urgency_label} · ${item.urgency_score}점</span><span class="${trustClass(item)}">신뢰도 ${item.trust_label} · ${item.trust_score}점</span></div><div class="chips">${urgencyReasons}</div><div class="chips">${trustReasons}</div><div class="meta">기사에서 언급된 국가: ${mentioned}</div><div class="meta">기사 시각: ${timeText(item.published_at)} | 수집 시각: ${timeText(item.fetched_at)}</div><div class="dual"><div class="box"><strong>핵심 요약</strong><div>${item.original_summary || ''}</div></div><div class="box"><strong>핵심 요약 번역</strong><div>${translatedSummary}</div></div></div><a href="${item.url}" target="_blank" rel="noreferrer">원문 보기</a></article>`;
    }
    async function loadArticles() {
      const params = new URLSearchParams({ limit: '60', category: document.getElementById('category').value, country: document.getElementById('country').value, region: document.getElementById('region').value, urgent_only: document.getElementById('urgentOnly').value, sort: document.getElementById('sort').value });
      const data = await fetchJSON(`/articles?${params.toString()}`);
      document.getElementById('articles').innerHTML = data.items.map(renderCard).join('') || '<article class="panel card"><h3>아직 수집된 기사가 없습니다.</h3></article>';
      const cards = Array.from(document.querySelectorAll('#articles .panel.card'));
      (data.items || []).forEach((item, index) => {
        const card = cards[index];
        if (!card || !item || !item.id) return;
        const button = document.createElement('button');
        button.className = 'action-btn';
        button.textContent = '브리프 만들기';
        button.style.marginLeft = '8px';
        button.addEventListener('click', async () => {
          await openBriefForArticle(item.id);
        });
        card.appendChild(document.createElement('br'));
        card.appendChild(button);
      });
    }
    async function hardRefresh() {
      const button = document.getElementById('refreshBtn');
      button.disabled = true;
      button.textContent = '수집 중...';
      await fetchJSON('/refresh', { method: 'POST' });
      await Promise.all([loadStats(), loadArticles(), loadIssueCandidates(), loadIssueCandidateAlerts(), loadHiddenIssueCandidates()]);
      button.disabled = false;
      button.textContent = '지금 새로고침';
    }
    document.getElementById('refreshBtn').addEventListener('click', hardRefresh);
    ['category', 'country', 'region', 'urgentOnly', 'sort'].forEach(id => document.getElementById(id).addEventListener('change', loadArticles));
    document.getElementById('issueCategory').addEventListener('change', loadIssueCandidates);
    pruneLegacyBriefSection();
    loadMeta().then(() => Promise.all([loadStats(), loadArticles(), loadIssueCandidates(), loadIssueCandidateAlerts(), loadHiddenIssueCandidates()]));
    setInterval(() => { loadStats(); loadArticles(); loadIssueCandidates(); loadIssueCandidateAlerts(); loadHiddenIssueCandidates(); }, 30000);
  </script>
</body>
</html>
"""


@asynccontextmanager
async def lifespan(_: FastAPI):
    global scheduler_task
    await engine.refresh_all()
    storage.reclassify_recent_articles(limit=1000)
    scheduler_task = asyncio.create_task(engine.scheduler_loop(stop_event))
    try:
        yield
    finally:
        stop_event.set()
        if scheduler_task:
            await scheduler_task


app = FastAPI(title="\ub274\uc2a4 \ub808\uc774\ub354", version="3.0.0", lifespan=lifespan)


@app.get("/", response_class=HTMLResponse)
async def dashboard() -> str:
    return DASHBOARD_HTML


@app.get("/meta")
async def meta() -> dict[str, Any]:
    return {
        "categories": [{"value": value, "label": value} for value in CATEGORY_RULES.keys()],
        "countries": [{"value": item["code"], "label": item["label"]} for item in COUNTRY_RULES],
        "regions": [{"value": value, "label": value} for value in sorted({item["region"] for item in COUNTRY_RULES})],
        "issue_categories": ISSUE_CATEGORY_OPTIONS,
        "urgency_help": URGENCY_HELP,
        "trust_help": TRUST_HELP,
        "issue_candidate_help": ISSUE_CANDIDATE_HELP,
    }


@app.get("/articles")
async def articles(limit: int = Query(default=60, ge=1, le=200), category: str | None = None, country: str | None = None, region: str | None = None, urgent_only: int = Query(default=0, ge=0, le=1), sort: str = Query(default="urgency_desc")) -> dict[str, Any]:
    items = storage.list_articles(limit=limit, category=category or None, country=country or None, region=region or None, urgent_only=bool(urgent_only), sort=sort)
    return {"items": items, "count": len(items)}


@app.get("/stats")
async def stats() -> dict[str, Any]:
    return storage.stats()


@app.get("/issue-candidates")
async def issue_candidates(
    limit: int = Query(default=ISSUE_CANDIDATE_DASHBOARD_LIMIT, ge=1, le=20),
    category: str | None = None,
) -> dict[str, Any]:
    articles = storage.list_recent_articles_window(hours=ISSUE_CANDIDATE_WINDOW_HOURS, limit=160)
    hidden_keys = storage.hidden_issue_candidate_keys()
    candidates = [
        item
        for item in build_issue_candidates(articles, limit=max(limit * 3, 30), category_filter=category or None)
        if item.get("candidate_key") not in hidden_keys
    ][:limit]
    return {"items": candidates, "count": len(candidates)}


@app.post("/issue-candidates/hide")
async def hide_issue_candidate(request: Request) -> dict[str, Any]:
    payload = await request.json()
    candidate_key = str(payload.get("candidate_key", "")).strip()
    title = str(payload.get("title", "")).strip()
    category_ko = str(payload.get("category_ko", "")).strip()
    if not candidate_key:
        return {"error": "candidate_key_required"}
    storage.hide_issue_candidate(candidate_key, title, category_ko)
    return {"ok": True}


@app.get("/hidden-issue-candidates")
async def hidden_issue_candidates(limit: int = Query(default=20, ge=1, le=100)) -> dict[str, Any]:
    items = storage.list_hidden_issue_candidates(limit=limit)
    return {"items": items, "count": len(items)}


@app.post("/hidden-issue-candidates/restore")
async def restore_hidden_issue_candidate(request: Request) -> dict[str, Any]:
    payload = await request.json()
    candidate_key = str(payload.get("candidate_key", "")).strip()
    if not candidate_key:
        return {"error": "candidate_key_required"}
    storage.unhide_issue_candidate(candidate_key)
    return {"ok": True}


@app.get("/brief/{article_id}")
async def brief(article_id: int) -> dict[str, Any]:
    article = storage.get_article(article_id)
    if article is None:
        return {"error": "not_found"}
    related = storage.list_related_articles(article, limit=8)
    return build_balanced_brief(article, related)


@app.get("/saved-briefs")
async def saved_briefs(limit: int = Query(default=30, ge=1, le=100)) -> dict[str, Any]:
    items = storage.list_brief_notes(limit=limit)
    return {"items": items, "count": len(items)}


@app.get("/issue-candidate-alerts")
async def issue_candidate_alerts(limit: int = Query(default=10, ge=1, le=50)) -> dict[str, Any]:
    items = storage.list_issue_candidate_alerts(limit=limit)
    return {"items": items, "count": len(items)}


@app.post("/saved-briefs")
async def create_saved_brief(request: Request) -> dict[str, Any]:
    payload = await request.json()
    article_id = int(payload.get("article_id", 0))
    memo = str(payload.get("memo", "")).strip()
    article = storage.get_article(article_id)
    if article is None:
        return {"error": "not_found"}
    related = storage.list_related_articles(article, limit=8)
    brief_payload = build_balanced_brief(article, related)
    note_id = storage.save_brief_note(article, brief_payload, memo)
    saved_note = storage.get_latest_brief_note_by_article(article_id)
    return {"ok": True, "note_id": note_id, "note_path": "" if saved_note is None else saved_note.get("note_path", "")}


@app.post("/refresh")
async def refresh() -> dict[str, Any]:
    return await engine.refresh_all()


if __name__ == "__main__":
    uvicorn.run("news_alerts_app:app", host=HOST, port=PORT, reload=False)

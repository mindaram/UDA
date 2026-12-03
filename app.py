from __future__ import annotations

import html
import json
import os
import re
import unicodedata
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import pandas as pd
import streamlit as st

# ==============================================================================
# 1. 팀 표준 상수 및 정규화/분류 규칙 (shorts_recipe.py & gemini_features.py 규격)
# ==============================================================================
VERSION = "explicit-recipe-v1.1"
PROMPT_VERSION = "recipe-category-total-time-v1"
TIME_BINS = ("15분 이내", "16~30분", "31~60분", "61분 이상")

DEFAULT_SCHEME = {
    "allowed_values": {
        "종류별": [
            "밑반찬", "메인반찬", "국/탕", "찌개", "디저트", "면/만두", "밥/죽/떡",
            "퓨전", "김치/젓갈/장류", "양념/소스/잼", "양식", "샐러드", "차/음료/술", "빵", "기타",
        ],
        "상황별": [
            "일상", "초스피드", "손님접대", "술안주", "다이어트", "도시락",
            "영양식", "간식", "야식", "푸드스타일링", "해장", "명절", "이유식", "기타",
        ],
        "재료별": [
            "소고기", "돼지고기", "닭고기", "육류", "채소류", "해물류", "달걀/유제품",
            "가공식품류", "쌀", "밀가루", "건어물류", "버섯류", "과일류", "콩/견과류", "곡류", "기타",
        ],
        "방법별": [
            "볶음", "끓이기", "부침", "조림", "무침", "비빔", "찜",
            "절임", "튀김", "삶기", "굽기", "데치기", "회", "기타",
        ],
    }
}

DEFAULT_CATEGORY_RULES = {
    "종류별": [
        {"value": "메인반찬", "pattern": r"오코노미야[끼키]|부침개|김치전|감자전|양배추전|달걀말이|계란말이"},
        {"value": "밥/죽/떡", "pattern": r"볶음밥|덮밥|비빔밥|김밥|주먹밥|리조또|오므라이스"},
        {"value": "국/탕", "pattern": r"미역국|된장국|계란국|달걀국|갈비탕|삼계탕"},
        {"value": "찌개", "pattern": r"찌개|마녀스프|스튜"},
        {"value": "면/만두", "pattern": r"파스타|스파게티|비빔면|볶음면|국수|만두"},
        {"value": "샐러드", "pattern": r"샐러드"},
        {"value": "빵", "pattern": r"식빵|모닝빵|소금빵|베이글|고구마빵"},
        {"value": "디저트", "pattern": r"케이크|푸딩|아이스크림|티라미수"},
    ],
    "상황별": [
        {"value": "다이어트", "pattern": r"다이어트|저당|초저당|저칼로리"},
        {"value": "도시락", "pattern": r"도시락"},
        {"value": "술안주", "pattern": r"술안주"},
        {"value": "야식", "pattern": r"야식"},
        {"value": "해장", "pattern": r"해장"},
        {"value": "간식", "pattern": r"간식"},
    ],
    "방법별": [
        {"value": "부침", "pattern": r"부쳐|부치|팬[\s\S]*반죽"},
        {"value": "볶음", "pattern": r"볶아|볶으|볶다가|볶는다|볶기"},
        {"value": "끓이기", "pattern": r"끓여|끓이|끓인다"},
        {"value": "굽기", "pattern": r"(?:오븐|에어프라이어|그릴|전자레인지)[\s\S]*(?:구워|굽|돌려)"},
        {"value": "무침", "pattern": r"무쳐|무치|버무려|버무린"},
        {"value": "튀김", "pattern": r"튀겨|튀기"},
        {"value": "데치기", "pattern": r"데쳐|데치"},
        {"value": "삶기", "pattern": r"삶아|삶으|삶는다"},
    ],
}

BASE_NORMALIZATION_MAP = {
    "고구마": "고구마", "군고구마": "고구마", "찐고구마": "고구마",
    "계란": "달걀", "달걀": "달걀", "유정란": "달걀", "계란흰자": "달걀", "달걀노른자": "달걀",
    "우유": "우유", "저지방우유": "우유", "무지방우유": "우유", "아몬드브리즈": "아몬드우유",
    "소금": "소금", "맛소금": "소금", "천일염": "소금",
    "양배추": "양배추", "채썬양배추": "양배추",
    "참치액": "참치액", "참치액젓": "참치액",
    "감자전분": "감자전분", "전분": "전분", "옥수수전분": "옥수수전분",
    "식용유": "식용유", "올리브유": "올리브오일", "올리브오일": "올리브오일", "아보카도오일": "아보카도오일",
    "무가당마요네즈": "마요네즈", "저당마요네즈": "마요네즈", "마요네즈": "마요네즈",
    "저당돈까스소스": "돈가스소스", "돈가스소스": "돈가스소스", "돈까스소스": "돈가스소스",
    "가쓰오부시": "가쓰오부시",
    "대패삼겹살": "대패삼겹살", "삼겹살": "삼겹살",
    "팽이버섯": "팽이버섯", "새송이버섯": "새송이버섯", "표고버섯": "표고버섯",
    "대파": "대파", "쪽파": "쪽파", "양파": "양파",
    "간장": "진간장", "진간장": "진간장", "양조간장": "양조간장", "국간장": "국간장",
    "굴소스": "굴소스", "저당굴소스": "굴소스",
    "알룰로스": "알룰로스", "액상알룰로스": "알룰로스", "스테비아": "스테비아",
    "통깨": "통깨", "간통깨": "통깨", "참깨": "통깨", "깨": "통깨",
    "후추": "후추", "통후추": "후추", "순후추": "후추",
    "다진마늘": "다진마늘", "마늘": "마늘", "간마늘": "다진마늘",
    "소고기": "소고기", "소고기국거리": "소고기", "다짐육": "소고기",
    "토마토": "토마토", "완숙토마토": "토마토", "방울토마토": "방울토마토", "토마토홀": "토마토",
    "당근": "당근", "브로콜리": "브로콜리", "샐러리": "샐러리", "애호박": "애호박",
    "치킨스톡": "치킨스톡", "고형치킨스톡": "치킨스톡",
    "버터": "버터", "무염버터": "버터",
    "카레가루": "카레가루", "카레": "카레가루",
    "닭가슴살": "닭가슴살", "두부": "두부", "순두부": "순두부",
    "김치": "배추김치", "배추김치": "배추김치", "참치캔": "참치캔",
}

INITIAL_SAVED_RECIPES = [
    {
        "레시피키": "youtube:3X8h2xX9Z70",
        "영상ID": "3X8h2xX9Z70",
        "영상제목": "초간단 고구마빵 만들기 #다이어트레시피 #고구마요리",
        "채널명": "다이어트 한끼",
        "소스유형": "description",
        "종류별": "빵",
        "상황별": "다이어트",
        "재료별": "채소류",
        "방법별": "굽기",
        "조리시간_기준분": 10,
        "조리시간_구간": "15분 이내",
        "조리시간_출처": "Gemini 추정",
        "재료목록": ["고구마", "달걀", "우유", "소금"],
        "원문재료": ["고구마 200g", "계란 2개", "우유 2큰술", "소금 한꼬집"],
        "조리순서": [
            "찐 고구마를 볼에 넣고 포크로 곱게 으깬다.",
            "계란, 우유, 소금을 넣고 잘 섞어 반죽을 만든다.",
            "내열용기에 담아 전자레인지에서 4분간 익혀 완성한다.",
        ],
        "저장일시": "2026-12-01",
    },
    {
        "레시피키": "youtube:8a9b7c6d5e4",
        "영상ID": "8a9b7c6d5e4",
        "영상제목": "밀가루 0g 초저당 양배추 오코노미야끼",
        "채널명": "저당키친",
        "소스유형": "pinned_comment",
        "종류별": "메인반찬",
        "상황별": "다이어트",
        "재료별": "채소류",
        "방법별": "부침",
        "조리시간_기준분": 15,
        "조리시간_구간": "15분 이내",
        "조리시간_출처": "원문 명시",
        "재료목록": ["양배추", "달걀", "참치액", "감자전분", "식용유", "마요네즈", "돈가스소스", "가쓰오부시"],
        "원문재료": ["양배추 150g", "달걀 2개", "참치액 1큰술", "감자전분 1큰술", "무가당마요네즈", "저당돈까스소스", "가쓰오부시"],
        "조리순서": [
            "양배추를 얇게 채 썰어 볼에 담는다.",
            "달걀, 참치액, 감자전분을 넣고 고루 섞는다.",
            "기름 두른 팬에 반죽을 올려 앞뒤로 노릇하게 부친다.",
            "저당 소스와 마요네즈, 가쓰오부시를 올려 마무리한다.",
        ],
        "저장일시": "2026-12-02",
    },
    {
        "레시피키": "youtube:2k4m6n8p0q2",
        "영상ID": "2k4m6n8p0q2",
        "영상제목": "10분컷 밥도둑 대패삼겹 팽이버섯 볶음",
        "채널명": "자취요리연구소",
        "소스유형": "description",
        "종류별": "메인반찬",
        "상황별": "초스피드",
        "재료별": "돼지고기",
        "방법별": "볶음",
        "조리시간_기준분": 10,
        "조리시간_구간": "15분 이내",
        "조리시간_출처": "원문 명시",
        "재료목록": ["대패삼겹살", "팽이버섯", "대파", "진간장", "굴소스", "알룰로스", "통깨", "후추", "다진마늘"],
        "원문재료": ["대패삼겹살 200g", "팽이버섯 1봉", "대파 1/2대", "간장 1.5T", "굴소스 1T", "액상 알룰로스 1T", "다진마늘 0.5T", "간 통깨 약간"],
        "조리순서": [
            "팬에 대패삼겹살과 다진마늘을 넣고 노릇하게 볶는다.",
            "고기가 익으면 팽이버섯과 송송 썬 대파를 넣는다.",
            "간장, 굴소스, 알룰로스를 넣고 센 불에서 빠르게 볶아 통깨를 뿌린다.",
        ],
        "저장일시": "2026-12-02",
    },
    {
        "레시피키": "youtube:9z8y7x6w5v4",
        "영상ID": "9z8y7x6w5v4",
        "영상제목": "해독과 다이어트를 한 번에! 초간단 마녀스프 황금레시피",
        "채널명": "클린이팅",
        "소스유형": "pinned_comment",
        "종류별": "찌개",
        "상황별": "다이어트",
        "재료별": "채소류",
        "방법별": "끓이기",
        "조리시간_기준분": 35,
        "조리시간_구간": "31~60분",
        "조리시간_출처": "Gemini 추정",
        "재료목록": ["소고기", "양배추", "토마토", "당근", "브로콜리", "샐러리", "치킨스톡", "버터", "카레가루", "후추"],
        "원문재료": ["소고기 150g", "양배추 1/4통", "완숙토마토 2개", "당근 1/2개", "브로콜리 1/2송이", "샐러리 1대", "치킨스톡 1개", "버터 10g", "카레가루 1큰술"],
        "조리순서": [
            "모든 채소와 소고기를 한입 크기로 깍둑썰기한다.",
            "냄비에 버터를 녹이고 소고기와 단단한 채소부터 볶는다.",
            "토마토와 물, 치킨스톡을 넣고 중약불에서 25분간 푹 끓인다.",
            "카레가루와 후추를 풀어 한소끔 더 끓여낸다.",
        ],
        "저장일시": "2026-12-03",
    },
]

RECOMMENDATION_POOL = [
    {
        "id": "rec_01",
        "title": "양배추 달걀 참치 덮밥 (고단백 저당 한그릇)",
        "kcal": 365,
        "protein": 28,
        "time_min": 12,
        "time_bin": "15분 이내",
        "food_type": "밥/죽/떡",
        "situation": "다이어트",
        "method": "볶음",
        "ingredients": ["양배추", "달걀", "참치캔", "진간장", "알룰로스", "통깨", "식용유"],
        "health_badge": "고단백 · 혈당안정",
        "summary": "채 썬 양배추를 듬뿍 볶아 포만감을 높이고 알룰로스와 진간장으로 감칠맛을 살린 초스피드 다이어트 덮밥",
        "steps": [
            "양배추 150g을 얇게 채 썰고 참치캔은 기름을 뺀다.",
            "팬에 양배추를 볶다 한쪽으로 밀고 달걀 2개를 스크램블한다.",
            "참치와 진간장 1T, 알룰로스 0.5T를 넣고 1분간 볶아 현미밥 위에 올린다.",
        ],
    },
    {
        "id": "rec_02",
        "title": "두부 팽이버섯 전골 (따뜻한 저칼로리 국물요리)",
        "kcal": 310,
        "protein": 26,
        "time_min": 18,
        "time_bin": "16~30분",
        "food_type": "찌개",
        "situation": "다이어트",
        "method": "끓이기",
        "ingredients": ["두부", "팽이버섯", "양배추", "대파", "참치액", "다진마늘", "후추"],
        "health_badge": "저지방 · 속편한 한끼",
        "summary": "팽이버섯의 식감과 참치액 베이스의 깊은 감칠맛이 어우러진 저녁 식단용 전골",
        "steps": [
            "냄비 바닥에 양배추를 깔고 두부와 팽이버섯, 대파를 먹기 좋게 올린다.",
            "물 400ml에 참치액 1.5T, 다진마늘 0.5T를 풀어 붓고 10분간 끓인다.",
            "후추를 톡톡 뿌려 따뜻하게 즐긴다.",
        ],
    },
    {
        "id": "rec_03",
        "title": "고구마 달걀 치즈 오븐컵 (노밀가루 브런치)",
        "kcal": 340,
        "protein": 21,
        "time_min": 14,
        "time_bin": "15분 이내",
        "food_type": "빵",
        "situation": "간식",
        "method": "굽기",
        "ingredients": ["고구마", "달걀", "우유", "소금", "후추"],
        "health_badge": "글루텐프리 · 복합탄수화물",
        "summary": "으깬 고구마를 컵 모양으로 빚어 달걀과 우유를 채워 익힌 든든한 아침·간식 메뉴",
        "steps": [
            "찐 고구마를 으깨어 오븐용기 안쪽에 컵 모양으로 펴 바른다.",
            "가운데 달걀 1~2개와 우유 1T, 소금 약간을 넣고 노른자를 포크로 찌른다.",
            "전자레인지 3분 또는 에어프라이어 180도에서 8분 구워 완성한다.",
        ],
    },
    {
        "id": "rec_04",
        "title": "닭가슴살 양배추 볶음면 스타일 (면 없는 저탄수 볶음)",
        "kcal": 380,
        "protein": 36,
        "time_min": 15,
        "time_bin": "15분 이내",
        "food_type": "메인반찬",
        "situation": "다이어트",
        "method": "볶음",
        "ingredients": ["닭가슴살", "양배추", "팽이버섯", "굴소스", "진간장", "알룰로스", "다진마늘", "통깨"],
        "health_badge": "고단백 36g · 저탄수화물",
        "summary": "면 대신 길게 채 썬 양배추와 팽이버섯을 사용해 식감을 극대화한 특제 굴소스 볶음",
        "steps": [
            "닭가슴살은 한입 크기로 썰고 양배추와 팽이버섯을 길쭉하게 손질한다.",
            "다진마늘과 닭가슴살을 먼저 볶다가 양배추, 팽이버섯을 넣고 센 불에 볶는다.",
            "굴소스 1T, 진간장 1T, 알룰로스 0.5T로 간을 맞추고 통깨를 뿌린다.",
        ],
    },
    {
        "id": "rec_05",
        "title": "토마토 소고기 양배추 스튜 (15분 퀵 마녀스프)",
        "kcal": 395,
        "protein": 29,
        "time_min": 20,
        "time_bin": "16~30분",
        "food_type": "국/탕",
        "situation": "영양식",
        "method": "끓이기",
        "ingredients": ["소고기", "토마토", "양배추", "당근", "치킨스톡", "다진마늘", "후추", "올리브오일"],
        "health_badge": "항산화 라이코펜 · 철분 보충",
        "summary": "기존 마녀스프를 1인분 기준 20분 이내로 압축해 바쁜 평일에도 쉽게 끓여 먹는 영양 스튜",
        "steps": [
            "올리브오일에 다진마늘과 소고기를 볶아 겉면을 익힌다.",
            "잘게 썬 토마토, 양배추, 당근과 물 250ml, 치킨스톡 0.5개를 넣는다.",
            "뚜껑을 덮고 중불에서 12분간 푹 끓인 뒤 후추로 마무리한다.",
        ],
    },
    {
        "id": "rec_06",
        "title": "양배추 감자전분 바삭전 (초저당 비건 부침개)",
        "kcal": 290,
        "protein": 11,
        "time_min": 12,
        "time_bin": "15분 이내",
        "food_type": "메인반찬",
        "situation": "초스피드",
        "method": "부침",
        "ingredients": ["양배추", "감자전분", "달걀", "참치액", "식용유", "통깨"],
        "health_badge": "초스피드 · 300kcal 미만",
        "summary": "밀가루 없이 감자전분과 달걀, 참치액만으로 겉바속촉 식감을 낸 초간단 양배추전",
        "steps": [
            "채 썬 양배추에 감자전분 1.5T, 달걀 1개, 참치액 1T를 넣고 섞는다.",
            "기름을 두른 팬에 얇게 펴서 앞뒤로 노릇하게 부친다.",
            "통깨를 솔솔 뿌려 초간장 또는 저당 소스와 곁들인다.",
        ],
    },
]

# ==============================================================================
# 2. 파싱 및 정규화 엔진
# ==============================================================================
ING_HEADER_RE = re.compile(r"^(?:주\s*)?재료(?:\s*\([^)]*\))?\s*[:：]?$")
STEP_HEADER_RE = re.compile(r"^(?:조리법|만드는\s*(?:법|방법)|순서\s*(?:법|방법|안내)|만들기)\s*[:：]?$")
STEP_START_RE = re.compile(r"^\s*(?:\d{1,2}\s*[.)、:]|[①-⑳])\s*")
ACTION_RE = re.compile(
    r"썰|섞|볶|굽|구워|끓|삶|찌|무쳐|무치|버무|담아|담고|넣|올려|올리|부쳐|부치|익혀|익히|다져|다지|으깨|으깬|재워|재우|튀겨|튀기|데쳐|데치|완성|반죽"
)
AMOUNT_RE = re.compile(
    r"(?:\(?\s*(?:약\s*)?(?:(?:\d+(?:\.\d+)?(?:/\d+)?|반|한|두|세|네|다섯|여섯)\s*(?:~\s*\d+(?:\.\d+)?)?\s*(?:kg|mg|ml|g|L|l|개|큰술|작은술|스푼|숟가락|컵|장|공기|모|알|조각|단|봉|통|팩|꼬집|T|t|숟갈)|약간|적당량|조금|소량)\s*\)?)"
)


def clean_text(text: str) -> str:
    return unicodedata.normalize("NFC", html.unescape(str(text))).replace("\r\n", "\n").replace("\r", "\n")


def compact(text: str) -> str:
    return re.sub(r"\s+", "", clean_text(text)).casefold()


def video_id_from_url(url: str) -> str:
    url = url.strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", url):
        return url
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if host in {"youtu.be", "www.youtu.be"}:
        cand = parsed.path.strip("/").split("/")[0]
        if re.fullmatch(r"[A-Za-z0-9_-]{11}", cand):
            return cand
    if host in {"youtube.com", "m.youtube.com", "www.youtube.com", "music.youtube.com"}:
        for prefix in ("/shorts/", "/embed/", "/live/"):
            if parsed.path.startswith(prefix):
                cand = parsed.path[len(prefix):].split("/")[0]
                if re.fullmatch(r"[A-Za-z0-9_-]{11}", cand):
                    return cand
        v = parse_qs(parsed.query).get("v", [""])[0]
        if re.fullmatch(r"[A-Za-z0-9_-]{11}", v):
            return v
    raise ValueError("유효한 YouTube Shorts/영상 URL 또는 11자리 영상 ID를 입력해 주세요.")


@lru_cache(maxsize=1)
def load_team_assets() -> dict[str, Any]:
    norm_map = {compact(k): v for k, v in BASE_NORMALIZATION_MAP.items()}
    scheme = DEFAULT_SCHEME
    rules = DEFAULT_CATEGORY_RULES

    for cand in [Path("normalization.json"), Path("config/normalization.json")]:
        if cand.exists():
            data = json.loads(cand.read_text(encoding="utf-8-sig"))
            for k, v in data.get("mapping", {}).items():
                norm_map[compact(k)] = v
            for vocab in data.get("binary_vocabulary", []):
                norm_map.setdefault(compact(vocab), vocab)

    for cand in [Path("normalization_extensions.json"), Path("config/normalization_extensions.json")]:
        if cand.exists():
            data = json.loads(cand.read_text(encoding="utf-8-sig"))
            for k, v in data.get("aliases", {}).items():
                norm_map[compact(k)] = v

    for cand in [Path("team_category_scheme.json"), Path("config/team_category_scheme.json")]:
        if cand.exists():
            scheme = json.loads(cand.read_text(encoding="utf-8-sig"))

    for cand in [Path("category_rules.json"), Path("config/category_rules.json")]:
        if cand.exists():
            data = json.loads(cand.read_text(encoding="utf-8-sig"))
            rules = data.get("rules", rules)

    return {"norm_map": norm_map, "scheme": scheme, "rules": rules}


def time_bin(minutes: int | float | None) -> str | None:
    if minutes is None:
        return None
    if minutes <= 15:
        return "15분 이내"
    if minutes <= 30:
        return "16~30분"
    if minutes <= 60:
        return "31~60분"
    return "61분 이상"


def parse_total_time(text: str) -> dict[str, Any]:
    pattern = re.compile(
        r"(?:총\s*(?:조리\s*시간|소요\s*시간|시간)?|전체\s*(?:조리\s*시간|소요\s*시간|시간)|조리\s*시간|소요\s*시간)\s*[:：은는]?\s*(약\s*)?(?:(\d+(?:\.\d+)?)\s*시간\s*)?(?:(\d+(?:\.\d+)?)\s*분)?\s*(이상|이내|이하|정도)?"
    )
    m = pattern.search(text)
    if not m:
        return {"minutes": None, "bin": None, "source": "미기재"}
    hrs = float(m.group(2)) if m.group(2) else 0.0
    mins = float(m.group(3)) if m.group(3) else 0.0
    total = int(round(hrs * 60 + mins))
    if total <= 0:
        return {"minutes": None, "bin": None, "source": "미기재"}
    return {"minutes": total, "bin": time_bin(total), "source": "원문 명시"}


def classify_text(title: str, description: str, recipe_text: str, assets: dict[str, Any]) -> dict[str, str | None]:
    combined = f"{title}\n{description}\n{recipe_text}"
    result: dict[str, str | None] = {"종류별": None, "상황별": None, "방법별": None}
    for field in ("종류별", "상황별", "방법별"):
        matched = []
        for rule in assets["rules"].get(field, []):
            if re.search(rule["pattern"], combined):
                if rule["value"] not in matched:
                    matched.append(rule["value"])
        if matched:
            result[field] = matched[0]
    return result


def parse_recipe_blocks(raw_text: str, assets: dict[str, Any]) -> tuple[list[str], list[str], list[str]]:
    text = clean_text(raw_text)
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    ing_lines: list[str] = []
    step_lines: list[str] = []
    mode = "auto"

    for ln in lines:
        cleaned_hdr = re.sub(r"^[^가-힣A-Za-z0-9]+|[^가-힣A-Za-z0-9)]+$", "", ln)
        if ING_HEADER_RE.match(cleaned_hdr) or re.match(r"^(?:주\s*)?재료\s*[:：]", ln):
            mode = "ing"
            after = re.sub(r"^.*?(?:재료|양념|소스)\s*[:：]\s*", "", ln)
            if after and after != ln:
                ing_lines.append(after)
            continue
        if STEP_HEADER_RE.match(cleaned_hdr) or re.match(r"^(?:조리법|만드는\s*법|순서)\s*[:：]", ln):
            mode = "step"
            after = re.sub(r"^.*?(?:조리법|만드는\s*법|순서)\s*[:：]\s*", "", ln)
            if after and after != ln:
                step_lines.append(after)
            continue
        if ln.startswith("#"):
            continue

        if mode == "ing":
            if STEP_START_RE.match(ln) and ACTION_RE.search(ln):
                mode = "step"
                step_lines.append(ln)
            else:
                ing_lines.append(ln)
        elif mode == "step":
            step_lines.append(ln)
        else:
            if STEP_START_RE.match(ln) or (len(ln) > 14 and ACTION_RE.search(ln)):
                step_lines.append(ln)
            elif AMOUNT_RE.search(ln) or "," in ln:
                ing_lines.append(ln)

    raw_ingredients: list[str] = []
    norm_ingredients: list[str] = []
    norm_map = assets["norm_map"]

    for iln in ing_lines:
        parts = re.split(r"[,·•/]\s*", iln)
        for p in parts:
            p = re.sub(r"^[-•*]\s*", "", p).strip()
            if not p or len(p) > 35:
                continue
            raw_ingredients.append(p)
            name_only = AMOUNT_RE.sub("", p).strip(" ()[]·-")
            key = compact(name_only)
            if key in norm_map:
                std = norm_map[key]
                if std not in norm_ingredients:
                    norm_ingredients.append(std)
            elif name_only:
                matched_std = None
                for k_map, v_map in norm_map.items():
                    if len(k_map) >= 2 and k_map in key:
                        matched_std = v_map
                        break
                std_final = matched_std or name_only
                if std_final not in norm_ingredients:
                    norm_ingredients.append(std_final)

    step_joined = "\n".join(step_lines)
    for k_map, v_map in norm_map.items():
        if len(k_map) >= 2 and v_map not in norm_ingredients:
            if re.search(rf"(?<![가-힣]){re.escape(v_map)}(?=$|[^가-힣]|은|는|이|가|을|를|과|와|에|로)", step_joined):
                norm_ingredients.append(v_map)

    clean_steps = [re.sub(r"^\s*(?:\d{1,2}\s*[.)、:]|[①-⑳]|[-•])\s*", "", s).strip() for s in step_lines if s.strip()]
    return raw_ingredients, norm_ingredients, clean_steps


def infer_primary_ingredient_category(norm_ingredients: list[str]) -> str:
    joined = " ".join(norm_ingredients)
    if any(w in joined for w in ("대패삼겹살", "삼겹살", "돼지고기", "목살")):
        return "돼지고기"
    if any(w in joined for w in ("소고기", "차돌박이", "우둔살")):
        return "소고기"
    if any(w in joined for w in ("닭가슴살", "닭고기", "닭다리살")):
        return "닭고기"
    if any(w in joined for w in ("참치캔", "새우", "오징어", "멸치")):
        return "해물류"
    if any(w in joined for w in ("두부", "순두부", "콩")):
        return "콩/견과류"
    if any(w in joined for w in ("양배추", "고구마", "당근", "토마토", "대파", "양파", "브로콜리")):
        return "채소류"
    if any(w in joined for w in ("달걀", "우유", "치즈")):
        return "달걀/유제품"
    return "기타"


def enhance_with_gemini_if_available(record: dict[str, Any], assets: dict[str, Any]) -> dict[str, Any]:
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        try:
            api_key = st.secrets.get("GEMINI_API_KEY")
        except Exception:
            api_key = None
    if not api_key:
        return record

    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key)
        scheme = assets["scheme"]["allowed_values"]
        prompt = (
            "한국어 레시피의 종류별(food_type), 상황별(situation), 방법별(method), 예상 총 조리시간(total_minutes)을 JSON으로 판별하라.\n"
            f"허용값: 종류별={scheme['종류별']}, 상황별={scheme['상황별']}, 방법별={scheme['방법별']}\n"
            f"제목: {record['영상제목']}\n"
            f"재료: {', '.join(record['재료목록'])}\n"
            f"조리순서: {' / '.join(record['조리순서'])}\n"
            '출력 형식: {"food_type": "...", "situation": "...", "method": "...", "total_minutes": 15}'
        )
        resp = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt,
            config=types.GenerateContentConfig(response_mime_type="application/json"),
        )
        parsed = json.loads(resp.text)
        if parsed.get("food_type") in scheme["종류별"]:
            record["종류별"] = parsed["food_type"]
        if parsed.get("situation") in scheme["상황별"]:
            record["상황별"] = parsed["situation"]
        if parsed.get("method") in scheme["방법별"]:
            record["방법별"] = parsed["method"]
        if record["조리시간_기준분"] is None and isinstance(parsed.get("total_minutes"), (int, float)):
            mins = int(round(parsed["total_minutes"]))
            if mins > 0:
                record["조리시간_기준분"] = mins
                record["조리시간_구간"] = time_bin(mins)
                record["조리시간_출처"] = "Gemini 추정"
    except Exception:
        pass
    return record


def process_shorts_url_or_text(url_input: str, text_input: str) -> dict[str, Any]:
    assets = load_team_assets()
    title = "사용자 입력 레시피"
    channel = "직접 입력"
    video_id = f"txt_{datetime.now().strftime('%H%M%S')}"
    source_type = "provided_comment"
    combined_source = text_input.strip()

    if url_input.strip():
        video_id = video_id_from_url(url_input.strip())
        try:
            from yt_dlp import YoutubeDL

            ydl_opts = {
                "skip_download": True,
                "getcomments": True,
                "extractor_args": {"youtube": {"max_comments": ["20"], "comment_sort": ["top"]}},
                "quiet": True,
                "no_warnings": True,
                "socket_timeout": 10,
            }
            with YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
            title = info.get("title") or title
            channel = info.get("channel") or channel
            desc = info.get("description") or ""
            comments = info.get("comments") or []

            best_comment = ""
            for c in comments:
                if c.get("author_is_uploader") or c.get("is_pinned"):
                    best_comment = c.get("text") or ""
                    source_type = "pinned_comment"
                    break
            if not best_comment and desc:
                source_type = "description"

            combined_source = f"{desc}\n\n{best_comment}\n\n{text_input}".strip()
        except ImportError:
            raise RuntimeError("URL 수집을 위해 `yt-dlp` 패키지가 필요합니다. 아래 텍스트 입력칸은 바로 분석 가능합니다.")
        except Exception as e:
            if not combined_source:
                raise RuntimeError(f"유튜브 메타데이터 수집 중 오류가 발생했습니다: {e}")

    if not combined_source:
        raise ValueError("분석할 쇼츠 URL 또는 레시피/댓글 텍스트를 입력해 주세요.")

    raw_ings, norm_ings, steps = parse_recipe_blocks(combined_source, assets)
    if not norm_ings and not steps:
        raise ValueError("텍스트에서 재료나 조리순서를 식별하지 못했습니다. 재료와 만드는 법이 포함된 내용을 입력해 주세요.")

    cats = classify_text(title, "", combined_source, assets)
    timing = parse_total_time(combined_source)

    est_min = timing["minutes"]
    est_src = timing["source"]
    if est_min is None:
        est_min = max(10, min(45, len(steps) * 4 + 5)) if steps else 15
        est_src = "단계 기반 추정"

    record = {
        "레시피키": f"youtube:{video_id}",
        "영상ID": video_id,
        "영상제목": title,
        "채널명": channel,
        "소스유형": source_type,
        "종류별": cats["종류별"] or "메인반찬",
        "상황별": cats["상황별"] or "일상",
        "재료별": infer_primary_ingredient_category(norm_ings),
        "방법별": cats["방법별"] or "볶음",
        "조리시간_기준분": est_min,
        "조리시간_구간": time_bin(est_min),
        "조리시간_출처": est_src,
        "재료목록": norm_ings if norm_ings else ["기타재료"],
        "원문재료": raw_ings if raw_ings else norm_ings,
        "조리순서": steps if steps else ["원문 설명란 및 고정 댓글의 조리법을 참고해 조리합니다."],
        "저장일시": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
    }
    return enhance_with_gemini_if_available(record, assets)


# ==============================================================================
# 3. 취향 벡터 구축 및 맞춤 추천 스코어링 엔진
# ==============================================================================
def build_user_profile(saved_recipes: list[dict[str, Any]]) -> dict[str, Any]:
    ing_counts: dict[str, int] = {}
    type_counts: dict[str, int] = {}
    sit_counts: dict[str, int] = {}
    method_counts: dict[str, int] = {}

    for r in saved_recipes:
        for ing in r.get("재료목록", []):
            ing_counts[ing] = ing_counts.get(ing, 0) + 1
        ft = r.get("종류별")
        if ft:
            type_counts[ft] = type_counts.get(ft, 0) + 1
        st_val = r.get("상황별")
        if st_val:
            sit_counts[st_val] = sit_counts.get(st_val, 0) + 1
        mt = r.get("방법별")
        if mt:
            method_counts[mt] = method_counts.get(mt, 0) + 1

    sorted_ings = sorted(ing_counts.items(), key=lambda x: x[1], reverse=True)
    return {
        "ing_counts": ing_counts,
        "top_ingredients": [k for k, _ in sorted_ings[:8]],
        "type_counts": type_counts,
        "sit_counts": sit_counts,
        "method_counts": method_counts,
        "total_saved": len(saved_recipes),
    }


def score_recommendations(
    profile: dict[str, Any],
    goal_filter: str,
    max_time_filter: int,
    pantry_items: list[str],
) -> list[dict[str, Any]]:
    ing_counts = profile["ing_counts"]
    max_ing_freq = max(ing_counts.values()) if ing_counts else 1
    pantry_set = {compact(p) for p in pantry_items if p.strip()}

    scored = []
    for item in RECOMMENDATION_POOL:
        if item["time_min"] > max_time_filter:
            continue

        matched_prefs = [ing for ing in item["ingredients"] if ing in ing_counts]
        pref_weight = sum(ing_counts[ing] / max_ing_freq for ing in matched_prefs)
        ing_score = min(55.0, (pref_weight / max(1, len(item["ingredients"]) * 0.55)) * 55.0)

        cat_score = 0.0
        if item["situation"] in profile["sit_counts"]:
            cat_score += 12.0
        if item["food_type"] in profile["type_counts"]:
            cat_score += 7.0
        if item["method"] in profile["method_counts"]:
            cat_score += 6.0

        bonus_score = 10.0
        if goal_filter == "저당·다이어트" and (item["kcal"] <= 370 or item["situation"] == "다이어트"):
            bonus_score += 10.0
        elif goal_filter == "고단백 벌크업" and item["protein"] >= 26:
            bonus_score += 10.0
        elif goal_filter == "15분 초스피드" and item["time_min"] <= 15:
            bonus_score += 10.0
        elif goal_filter == "전체 균형식":
            bonus_score += 8.0

        matched_pantry = [ing for ing in item["ingredients"] if compact(ing) in pantry_set]
        if matched_pantry:
            bonus_score = min(20.0, bonus_score + len(matched_pantry) * 3.0)

        total_score = int(min(99, round(ing_score + cat_score + bonus_score)))

        reasons = []
        if matched_prefs:
            reasons.append(f"저장한 쇼츠 핵심 재료 **{', '.join(matched_prefs[:3])}** 반영")
        if matched_pantry:
            reasons.append(f"냉장고 보유 재료 **{', '.join(matched_pantry)}** 활용")
        if item["situation"] in profile["sit_counts"]:
            reasons.append(f"선호 테마 **#{item['situation']}** 일치")

        enriched = dict(item)
        enriched["match_score"] = total_score
        enriched["matched_prefs"] = matched_prefs
        enriched["reasons"] = reasons if reasons else ["균형 잡힌 영양 및 조리 시간 조건 충족"]
        scored.append(enriched)

    scored.sort(key=lambda x: x["match_score"], reverse=True)
    return scored


# ==============================================================================
# 4. 모바일 앱 스타일 UI 렌더링
# ==============================================================================
def inject_mobile_css() -> None:
    st.markdown(
        """
        <style>
        @import url('https://cdn.jsdelivr.net/gh/orioncactus/pretendard/dist/web/static/pretendard.css');

        html, body, [class*="css"] {
            font-family: 'Pretendard', -apple-system, BlinkMacSystemFont, sans-serif;
            background-color: #F4F5F7;
        }
        .block-container {
            max-width: 480px !important;
            padding-top: 1.2rem !important;
            padding-bottom: 4rem !important;
            background-color: #FFFFFF;
            min-height: 100vh;
            box-shadow: 0 0 28px rgba(15, 23, 42, 0.06);
        }
        .app-header {
            padding: 8px 4px 14px 4px;
            border-bottom: 1px solid #F1F3F5;
            margin-bottom: 14px;
        }
        .app-subtitle {
            font-size: 12px;
            font-weight: 600;
            color: #16A34A;
            letter-spacing: -0.01em;
            margin-bottom: 2px;
        }
        .app-title {
            font-size: 24px;
            font-weight: 800;
            color: #111827;
            letter-spacing: -0.03em;
            line-height: 1.2;
        }
        .taste-card {
            background: linear-gradient(135deg, #ECFDF5 0%, #F0FDF4 100%);
            border: 1px solid #BBF7D0;
            border-radius: 16px;
            padding: 14px 16px;
            margin-bottom: 16px;
        }
        .taste-card-title {
            font-size: 13px;
            font-weight: 700;
            color: #166534;
            margin-bottom: 6px;
        }
        .chip-row {
            display: flex;
            flex-wrap: wrap;
            gap: 6px;
        }
        .ing-chip {
            background-color: #FFFFFF;
            color: #15803D;
            border: 1px solid #86EFAC;
            border-radius: 999px;
            padding: 3px 10px;
            font-size: 12px;
            font-weight: 600;
        }
        .recipe-card {
            background-color: #FFFFFF;
            border: 1px solid #E5E7EB;
            border-radius: 18px;
            padding: 16px;
            margin-bottom: 12px;
            box-shadow: 0 2px 8px rgba(0, 0, 0, 0.03);
        }
        .badge-row {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 8px;
        }
        .match-badge {
            background-color: #16A34A;
            color: #FFFFFF;
            font-size: 11px;
            font-weight: 700;
            padding: 3px 9px;
            border-radius: 999px;
        }
        .health-tag {
            background-color: #F3F4F6;
            color: #374151;
            font-size: 11px;
            font-weight: 600;
            padding: 3px 8px;
            border-radius: 8px;
        }
        .rec-title {
            font-size: 16px;
            font-weight: 700;
            color: #111827;
            margin-bottom: 4px;
            line-height: 1.35;
        }
        .rec-meta {
            font-size: 12px;
            color: #6B7280;
            margin-bottom: 8px;
        }
        .rec-reason {
            background-color: #F9FAFB;
            border-radius: 10px;
            padding: 8px 10px;
            font-size: 12px;
            color: #374151;
            line-height: 1.45;
        }
        .shorts-item {
            border: 1px solid #E5E7EB;
            border-radius: 14px;
            padding: 13px 14px;
            margin-bottom: 10px;
            background-color: #FAFAFA;
        }
        .shorts-title {
            font-size: 14px;
            font-weight: 700;
            color: #1F2937;
            margin-bottom: 4px;
        }
        .shorts-sub {
            font-size: 11.5px;
            color: #6B7280;
            margin-bottom: 6px;
        }
        .stTabs [data-baseweb="tab-list"] {
            gap: 6px;
            background-color: #F3F4F6;
            padding: 4px;
            border-radius: 12px;
        }
        .stTabs [data-baseweb="tab"] {
            border-radius: 9px;
            font-size: 13px;
            font-weight: 700;
            padding: 6px 10px;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def main() -> None:
    st.set_page_config(page_title="What do you want to eat?", page_icon="🥗", layout="centered")
    inject_mobile_css()

    if "saved_recipes" not in st.session_state:
        st.session_state.saved_recipes = list(INITIAL_SAVED_RECIPES)

    profile = build_user_profile(st.session_state.saved_recipes)

    st.markdown(
        """
        <div class="app-header">
            <div class="app-subtitle">SHORTS TASTE → HEALTHY MEAL</div>
            <div class="app-title">What do you want to eat?</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    top_chips = "".join(
        f'<span class="ing-chip">#{ing} ({profile["ing_counts"][ing]})</span>'
        for ing in profile["top_ingredients"][:6]
    )
    st.markdown(
        f"""
        <div class="taste-card">
            <div class="taste-card-title">📊 내 쇼츠 취향 데이터 ({profile['total_saved']}개 레시피 학습됨)</div>
            <div class="chip-row">{top_chips}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    tab_rec, tab_add, tab_vault = st.tabs(["🥗 오늘의 맞춤 추천", "➕ 쇼츠 레시피 추가", "📂 내 쇼츠 보관함"])

    with tab_rec:
        col1, col2 = st.columns(2)
        with col1:
            goal_filter = st.selectbox(
                "건강 식단 목표",
                ["저당·다이어트", "고단백 벌크업", "15분 초스피드", "전체 균형식"],
                index=0,
            )
        with col2:
            max_time_filter = st.selectbox(
                "최대 조리시간",
                [15, 20, 30, 60],
                index=2,
                format_func=lambda x: f"{x}분 이내",
            )

        pantry_raw = st.text_input(
            "냉장고 보유 재료 (선택 · 쉼표 구분)",
            placeholder="예: 양배추, 달걀, 팽이버섯",
        )
        pantry_items = [x.strip() for x in pantry_raw.split(",") if x.strip()]

        recommendations = score_recommendations(profile, goal_filter, max_time_filter, pantry_items)

        if not recommendations:
            st.info("선택한 조리시간 조건에 맞는 레시피가 없습니다. 최대 조리시간을 넓혀보세요.")
        else:
            for rec in recommendations:
                reason_html = "<br>• ".join([""] + rec["reasons"])[4:]
                st.markdown(
                    f"""
                    <div class="recipe-card">
                        <div class="badge-row">
                            <span class="match-badge">취향 일치 {rec['match_score']}%</span>
                            <span class="health-tag">{rec['health_badge']}</span>
                        </div>
                        <div class="rec-title">{rec['title']}</div>
                        <div class="rec-meta">⏱ {rec['time_min']}분 ({rec['time_bin']}) · 🔥 {rec['kcal']}kcal · 💪 단백질 {rec['protein']}g · #{rec['food_type']} #{rec['method']}</div>
                        <div class="rec-reason">• {reason_html}</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
                with st.expander(f"📋 '{rec['title']}' 재료 및 조리법 보기"):
                    st.markdown(f"**요약:** {rec['summary']}")
                    st.markdown(f"**표준 재료:** {', '.join(rec['ingredients'])}")
                    st.markdown("**조리 순서:**")
                    for idx, step in enumerate(rec["steps"], 1):
                        st.markdown(f"{idx}. {step}")

    with tab_add:
        st.caption("유튜브 쇼츠 링크를 넣거나 고정 댓글의 레시피 텍스트를 붙여넣으면 팀 표준 사전으로 자동 정규화하여 추천에 즉시 반영합니다.")

        url_input = st.text_input(
            "YouTube Shorts URL (선택)",
            placeholder="https://www.youtube.com/shorts/...",
        )
        text_input = st.text_area(
            "댓글 / 설명란 레시피 텍스트 (URL 없이 단독 입력 가능)",
            height=170,
            placeholder=(
                "예시:\n"
                "[재료]\n"
                "양배추 150g, 달걀 2개, 참치액 1큰술, 액상 알룰로스 1큰술, 간 통깨 약간\n"
                "[만드는 법]\n"
                "1. 양배추를 얇게 채 썰어 달걀, 참치액과 섞는다.\n"
                "2. 팬에 노릇하게 부친 뒤 통깨를 뿌려 완성한다."
            ),
        )

        if st.button("🔍 쇼츠 레시피 추출 및 내 취향에 저장", type="primary", use_container_width=True):
            try:
                with st.spinner("쇼츠 레시피 파싱 및 표준 재료 정규화 중..."):
                    new_record = process_shorts_url_or_text(url_input, text_input)

                existing_idx = next(
                    (i for i, r in enumerate(st.session_state.saved_recipes) if r["레시피키"] == new_record["레시피키"]),
                    None,
                )
                if existing_idx is not None:
                    st.session_state.saved_recipes[existing_idx] = new_record
                    st.success(f"기존 레시피 업데이트 완료: **{new_record['영상제목']}**")
                else:
                    st.session_state.saved_recipes.insert(0, new_record)
                    st.success(f"새 레시피 저장 완료: **{new_record['영상제목']}**")

                st.json(
                    {
                        "레시피키": new_record["레시피키"],
                        "카테고리": {
                            "종류별": new_record["종류별"],
                            "상황별": new_record["상황별"],
                            "재료별": new_record["재료별"],
                            "방법별": new_record["방법별"],
                        },
                        "조리시간": f"{new_record['조리시간_기준분']}분 ({new_record['조리시간_구간']} · {new_record['조리시간_출처']})",
                        "정규화_재료": new_record["재료목록"],
                    }
                )
                st.info("상단 취향 지표와 '오늘의 맞춤 추천' 탭의 점수가 방금 추가한 재료 기준으로 갱신되었습니다!")
            except Exception as exc:
                st.error(str(exc))

    with tab_vault:
        st.caption(f"총 {len(st.session_state.saved_recipes)}건의 쇼츠 레시피가 팀 표준 스키마로 저장되어 있습니다.")

        for rec in st.session_state.saved_recipes:
            ings_str = ", ".join(rec["재료목록"])
            st.markdown(
                f"""
                <div class="shorts-item">
                    <div class="shorts-title">{rec['영상제목']}</div>
                    <div class="shorts-sub">📺 {rec['채널명']} · #{rec['종류별']} #{rec['상황별']} #{rec['방법별']} · ⏱ {rec['조리시간_구간']}</div>
                    <div style="font-size:12px; color:#15803D; font-weight:600;">정규화 재료: {ings_str}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )

        with st.expander("📊 팀 표준 CSV 스키마 (`user_recipes` & 이진 행렬) 확인"):
            df_recipes = pd.DataFrame(
                [
                    {
                        "레시피키": r["레시피키"],
                        "영상제목": r["영상제목"],
                        "종류별": r["종류별"],
                        "상황별": r["상황별"],
                        "방법별": r["방법별"],
                        "조리시간_구간": r["조리시간_구간"],
                        "재료수": len(r["재료목록"]),
                    }
                    for r in st.session_state.saved_recipes
                ]
            )
            st.dataframe(df_recipes, use_container_width=True, hide_index=True)

            all_ings = sorted({ing for r in st.session_state.saved_recipes for ing in r["재료목록"]})
            bin_rows = []
            for r in st.session_state.saved_recipes:
                row = {"레시피키": r["레시피키"]}
                for ing in all_ings:
                    row[f"ing_{ing}"] = 1 if ing in r["재료목록"] else 0
                bin_rows.append(row)
            df_bin = pd.DataFrame(bin_rows)
            st.download_button(
                "⬇️ user_ingredient_binary.csv 내보내기",
                data=df_bin.to_csv(index=False).encode("utf-8-sig"),
                file_name="user_ingredient_binary_updated.csv",
                mime="text/csv",
                use_container_width=True,
            )


if __name__ == "__main__":
    main()

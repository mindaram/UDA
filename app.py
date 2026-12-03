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
# 1. 팀 표준 정규화 사전 및 초기 쇼츠 학습 데이터 (데모용 건강식 4건 사전 학습)
# ==============================================================================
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
    "계란": "달걀", "달걀": "달걀", "유정란": "달걀",
    "우유": "우유", "저지방우유": "우유", "소금": "소금", "맛소금": "소금",
    "양배추": "양배추", "채썬양배추": "양배추", "참치액": "참치액", "감자전분": "감자전분",
    "식용유": "식용유", "올리브유": "올리브오일", "올리브오일": "올리브오일",
    "무가당마요네즈": "마요네즈", "마요네즈": "마요네즈",
    "저당돈까스소스": "돈가스소스", "돈가스소스": "돈가스소스", "가쓰오부시": "가쓰오부시",
    "대패삼겹살": "대패삼겹살", "삼겹살": "삼겹살", "팽이버섯": "팽이버섯",
    "대파": "대파", "양파": "양파", "간장": "진간장", "진간장": "진간장",
    "굴소스": "굴소스", "알룰로스": "알룰로스", "액상알룰로스": "알룰로스",
    "통깨": "통깨", "간통깨": "통깨", "후추": "후추", "다진마늘": "다진마늘",
    "소고기": "소고기", "토마토": "토마토", "당근": "당근", "브로콜리": "브로콜리",
    "샐러리": "샐러리", "치킨스톡": "치킨스톡", "버터": "버터", "카레가루": "카레가루",
    "닭가슴살": "닭가슴살", "두부": "두부", "순두부": "순두부", "참치캔": "참치캔",
    "아보카도": "아보카도", "연어": "연어", "현미밥": "현미밥", "오트밀": "오트밀",
}

# 미리 학습된 건강식 쇼츠 4건 (사용자 기본 취향 벡터)
PRETRAINED_SHORTS_HISTORY = [
    {
        "레시피키": "youtube:3X8h2xX9Z70",
        "영상제목": "초간단 고구마빵 만들기 #다이어트레시피",
        "종류별": "빵",
        "상황별": "다이어트",
        "방법별": "굽기",
        "조리시간_분": 10,
        "재료목록": ["고구마", "달걀", "우유", "소금"],
    },
    {
        "레시피키": "youtube:8a9b7c6d5e4",
        "영상제목": "밀가루 0g 초저당 양배추 오코노미야끼",
        "종류별": "메인반찬",
        "상황별": "다이어트",
        "방법별": "부침",
        "조리시간_분": 15,
        "재료목록": ["양배추", "달걀", "참치액", "감자전분", "식용유", "마요네즈", "돈가스소스", "가쓰오부시"],
    },
    {
        "레시피키": "youtube:2k4m6n8p0q2",
        "영상제목": "10분컷 밥도둑 대패삼겹 팽이버섯 볶음",
        "종류별": "메인반찬",
        "상황별": "초스피드",
        "방법별": "볶음",
        "조리시간_분": 10,
        "재료목록": ["대패삼겹살", "팽이버섯", "대파", "진간장", "굴소스", "알룰로스", "통깨", "후추", "다진마늘"],
    },
    {
        "레시피키": "youtube:9z8y7x6w5v4",
        "영상제목": "해독과 다이어트를 한 번에! 마녀스프 황금레시피",
        "종류별": "찌개",
        "상황별": "다이어트",
        "방법별": "끓이기",
        "조리시간_분": 35,
        "재료목록": ["소고기", "양배추", "토마토", "당근", "브로콜리", "샐러리", "치킨스톡", "버터", "카레가루", "후추"],
    },
]

# 추천 레시피 데이터베이스 (TOP10 및 상세 레시피 화면용)
RECIPE_DATABASE = [
    {
        "id": "r01",
        "name": "양배추 달걀 참치 덮밥",
        "category": "밥/죽/떡",
        "meal_times": ["아침", "점심", "저녁"],
        "time_min": 12,
        "difficulty": "하",
        "situation": "다이어트",
        "method": "볶음",
        "image_url": "https://images.unsplash.com/photo-1512058564366-18510be2db19?w=600&q=80",
        "link_url": "https://www.youtube.com/results?search_query=양배추+달걀+참치+덮밥+레시피",
        "ingredients": ["양배추", "달걀", "참치캔", "진간장", "알룰로스", "통깨", "식용유"],
        "ingredients_detail": ["양배추 150g", "달걀 2개", "참치캔 100g", "진간장 1큰술", "알룰로스 0.5큰술", "통깨 약간", "식용유 1작은술"],
        "steps": [
            "양배추 150g을 얇게 채 썰고 참치캔은 체에 밭쳐 기름을 뺀다.",
            "달군 팬에 식용유를 두르고 양배추를 숨이 죽을 때까지 볶다가 한쪽으로 민다.",
            "빈 공간에 달걀 2개를 풀어 스크램블을 만든 뒤 참치, 진간장, 알룰로스를 넣고 1분간 함께 볶는다.",
            "현미밥 위에 볶은 재료를 듬뿍 올리고 통깨를 뿌려 완성한다.",
        ],
    },
    {
        "id": "r02",
        "name": "밀가루 0g 양배추 오코노미야끼",
        "category": "메인반찬",
        "meal_times": ["점심", "저녁", "야식"],
        "time_min": 15,
        "difficulty": "하",
        "situation": "다이어트",
        "method": "부침",
        "image_url": "https://images.unsplash.com/photo-1534422298391-e4f8c172dddb?w=600&q=80",
        "link_url": "https://www.youtube.com/shorts/8a9b7c6d5e4",
        "ingredients": ["양배추", "달걀", "참치액", "감자전분", "식용유", "마요네즈", "돈가스소스", "가쓰오부시"],
        "ingredients_detail": ["양배추 150g", "달걀 2개", "참치액 1큰술", "감자전분 1큰술", "무가당 마요네즈", "저당 돈가스소스", "가쓰오부시"],
        "steps": [
            "양배추를 가늘게 채 썰어 볼에 담는다.",
            "달걀 2개, 참치액 1큰술, 감자전분 1큰술을 넣고 고루 섞어 반죽한다.",
            "기름을 두른 팬에 반죽을 동그랗게 올려 중약불에서 앞뒤로 노릇하게 부친다.",
            "접시에 담고 저당 소스와 마요네즈, 가쓰오부시를 올려 마무리한다.",
        ],
    },
    {
        "id": "r03",
        "name": "닭가슴살 양배추 볶음면 스타일",
        "category": "면/만두",
        "meal_times": ["점심", "저녁"],
        "time_min": 15,
        "difficulty": "하",
        "situation": "다이어트",
        "method": "볶음",
        "image_url": "https://images.unsplash.com/photo-1569718212165-3a8278d5f624?w=600&q=80",
        "link_url": "https://www.youtube.com/results?search_query=닭가슴살+양배추+볶음면+다이어트",
        "ingredients": ["닭가슴살", "양배추", "팽이버섯", "굴소스", "진간장", "알룰로스", "다진마늘", "통깨"],
        "ingredients_detail": ["닭가슴살 120g", "양배추 120g", "팽이버섯 1봉", "굴소스 1큰술", "진간장 1큰술", "알룰로스 0.5큰술", "다진마늘 0.5큰술"],
        "steps": [
            "닭가슴살은 한입 크기로 썰고 양배추와 팽이버섯은 면처럼 길쭉하게 손질한다.",
            "팬에 다진마늘과 닭가슴살을 먼저 볶아 익힌다.",
            "양배추와 팽이버섯을 넣고 센 불에서 빠르게 볶다가 굴소스, 진간장, 알룰로스를 넣어 간을 맞춘다.",
            "접시에 담고 통깨를 뿌려 마무리한다.",
        ],
    },
    {
        "id": "r04",
        "name": "두부 팽이버섯 참치액 전골",
        "category": "찌개",
        "meal_times": ["저녁"],
        "time_min": 18,
        "difficulty": "하",
        "situation": "다이어트",
        "method": "끓이기",
        "image_url": "https://images.unsplash.com/photo-1547592166-23ac45744acd?w=600&q=80",
        "link_url": "https://www.youtube.com/results?search_query=두부+팽이버섯+전골+레시피",
        "ingredients": ["두부", "팽이버섯", "양배추", "대파", "참치액", "다진마늘", "후추"],
        "ingredients_detail": ["두부 1/2모", "팽이버섯 1봉", "양배추 100g", "대파 1/2대", "참치액 1.5큰술", "다진마늘 0.5큰술", "후추 약간"],
        "steps": [
            "전골냄비 바닥에 한입 크기로 썬 양배추를 깐다.",
            "두부를 도톰하게 썰어 올리고 팽이버섯과 어슷 썬 대파를 보기 좋게 담는다.",
            "물 400ml에 참치액 1.5큰술과 다진마늘을 풀어 붓고 중불에서 10분간 끓인다.",
            "마지막에 후추를 톡톡 뿌려 따뜻하게 먹는다.",
        ],
    },
    {
        "id": "r05",
        "name": "초간단 전자레인지 고구마빵",
        "category": "빵",
        "meal_times": ["아침", "간식"],
        "time_min": 10,
        "difficulty": "하",
        "situation": "다이어트",
        "method": "굽기",
        "image_url": "https://images.unsplash.com/photo-1509440159596-0249088772ff?w=600&q=80",
        "link_url": "https://www.youtube.com/shorts/3X8h2xX9Z70",
        "ingredients": ["고구마", "달걀", "우유", "소금"],
        "ingredients_detail": ["찐 고구마 200g", "달걀 2개", "우유 2큰술", "소금 한 꼬집"],
        "steps": [
            "껍질 벗긴 찐 고구마를 볼에 넣고 포크로 곱게 으깬다.",
            "달걀 2개, 우유 2큰술, 소금 한 꼬집을 넣고 덩어리 없이 잘 섞는다.",
            "내열용기에 반죽을 담고 전자레인지에서 4분간 익혀 한 김 식힌 뒤 자른다.",
        ],
    },
    {
        "id": "r06",
        "name": "대패삼겹 팽이버섯 간장볶음",
        "category": "메인반찬",
        "meal_times": ["점심", "저녁"],
        "time_min": 10,
        "difficulty": "하",
        "situation": "초스피드",
        "method": "볶음",
        "image_url": "https://images.unsplash.com/photo-1555939594-58d7cb561ad1?w=600&q=80",
        "link_url": "https://www.youtube.com/shorts/2k4m6n8p0q2",
        "ingredients": ["대패삼겹살", "팽이버섯", "대파", "진간장", "굴소스", "알룰로스", "통깨", "후추", "다진마늘"],
        "ingredients_detail": ["대패삼겹살 200g", "팽이버섯 1봉", "대파 1/2대", "진간장 1.5큰술", "굴소스 1큰술", "알룰로스 1큰술", "다진마늘 0.5큰술"],
        "steps": [
            "팬에 대패삼겹살과 다진마늘을 넣고 노릇하게 볶는다.",
            "고기가 익으면 밑동을 자른 팽이버섯과 송송 썬 대파를 넣는다.",
            "진간장, 굴소스, 알룰로스를 넣고 센 불에서 2분간 빠르게 볶은 뒤 통깨와 후추를 뿌린다.",
        ],
    },
    {
        "id": "r07",
        "name": "토마토 소고기 퀵 마녀스프",
        "category": "국/탕",
        "meal_times": ["아침", "저녁"],
        "time_min": 25,
        "difficulty": "중",
        "situation": "영양식",
        "method": "끓이기",
        "image_url": "https://images.unsplash.com/photo-1547592180-85f173990554?w=600&q=80",
        "link_url": "https://www.youtube.com/shorts/9z8y7x6w5v4",
        "ingredients": ["소고기", "양배추", "토마토", "당근", "브로콜리", "샐러리", "치킨스톡", "버터", "카레가루", "후추"],
        "ingredients_detail": ["소고기 150g", "양배추 1/4통", "토마토 2개", "당근 1/2개", "브로콜리 1/2송이", "치킨스톡 1개", "버터 10g", "카레가루 1큰술"],
        "steps": [
            "모든 채소와 소고기를 한입 크기로 작게 깍둑썰기한다.",
            "냄비에 버터를 녹인 뒤 소고기와 당근, 양배추를 먼저 볶는다.",
            "토마토, 브로콜리, 물 400ml, 치킨스톡을 넣고 15분간 푹 끓인다.",
            "카레가루 1큰술과 후추를 풀어 한소끔 더 끓여 완성한다.",
        ],
    },
    {
        "id": "r08",
        "name": "연어 아보카도 현미 포케볼",
        "category": "샐러드",
        "meal_times": ["아침", "점심"],
        "time_min": 10,
        "difficulty": "하",
        "situation": "다이어트",
        "method": "비빔",
        "image_url": "https://images.unsplash.com/photo-1546069901-ba9599a7e63c?w=600&q=80",
        "link_url": "https://www.youtube.com/results?search_query=연어+아보카도+포케+레시피",
        "ingredients": ["연어", "아보카도", "현미밥", "양파", "진간장", "알룰로스", "통깨"],
        "ingredients_detail": ["생연어 120g", "아보카도 1/2개", "현미밥 150g", "양파 1/4개", "진간장 1.5큰술", "알룰로스 0.5큰술", "통깨 약간"],
        "steps": [
            "연어와 아보카도를 한입 크기로 깍둑썰기하고 양파는 얇게 채 썰어 찬물에 담근다.",
            "그릇에 한 김 식힌 현미밥을 담고 손질한 재료를 올린다.",
            "진간장과 알룰로스, 통깨를 섞은 저당 소스를 곁들여 비벼 먹는다.",
        ],
    },
    {
        "id": "r09",
        "name": "순두부 달걀 맑은 탕",
        "category": "국/탕",
        "meal_times": ["아침", "저녁"],
        "time_min": 12,
        "difficulty": "하",
        "situation": "초스피드",
        "method": "끓이기",
        "image_url": "https://images.unsplash.com/photo-1604908176997-125f25cc6f3d?w=600&q=80",
        "link_url": "https://www.youtube.com/results?search_query=순두부+달걀탕+초간단+레시피",
        "ingredients": ["순두부", "달걀", "대파", "참치액", "다진마늘", "후추"],
        "ingredients_detail": ["순두부 1봉", "달걀 2개", "대파 1/2대", "참치액 1.5큰술", "다진마늘 0.5큰술", "후추 약간"],
        "steps": [
            "냄비에 물 450ml와 참치액 1.5큰술, 다진마늘을 넣고 끓인다.",
            "육수가 끓으면 순두부를 큼직하게 떼어 넣고 3분간 끓인다.",
            "풀어둔 달걀을 빙 둘러 붓고 송송 썬 대파와 후추를 올려 마무리한다.",
        ],
    },
    {
        "id": "r10",
        "name": "고구마 오트밀 프로틴 팬케이크",
        "category": "디저트",
        "meal_times": ["아침", "간식"],
        "time_min": 15,
        "difficulty": "중",
        "situation": "다이어트",
        "method": "굽기",
        "image_url": "https://images.unsplash.com/photo-1528207776546-365bb710ee93?w=600&q=80",
        "link_url": "https://www.youtube.com/results?search_query=고구마+오트밀+팬케이크+레시피",
        "ingredients": ["고구마", "오트밀", "달걀", "우유", "알룰로스"],
        "ingredients_detail": ["찐 고구마 100g", "오트밀 40g", "달걀 1개", "우유 3큰술", "알룰로스 0.5큰술"],
        "steps": [
            "찐 고구마, 오트밀, 달걀, 우유, 알룰로스를 믹서에 넣고 곱게 간다.",
            "약불로 달군 팬에 반죽을 한 국자씩 떠서 기포가 올라올 때까지 굽는다.",
            "뒤집어서 1~2분 더 노릇하게 구워 접시에 담아낸다.",
        ],
    },
]

# ==============================================================================
# 2. 쇼츠 URL / 댓글 파싱 및 정규화 엔진 (두 번째 배너 추가 기능)
# ==============================================================================
ING_HEADER_RE = re.compile(r"^(?:주\s*)?재료(?:\s*\([^)]*\))?\s*[:：]?$")
STEP_HEADER_RE = re.compile(r"^(?:조리법|만드는\s*(?:법|방법)|순서\s*(?:법|방법|안내)|만들기)\s*[:：]?$")
STEP_START_RE = re.compile(r"^\s*(?:\d{1,2}\s*[.)、:]|[①-⑳])\s*")
ACTION_RE = re.compile(r"썰|섞|볶|굽|구워|끓|삶|찌|무쳐|무치|버무|담아|담고|넣|올려|올리|부쳐|부치|익혀|익히|다져|다지|으깨|으깬|완성|반죽")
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
    raise ValueError("유효한 YouTube Shorts URL을 입력해 주세요.")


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
    for cand in [Path("normalization_extensions.json"), Path("config/normalization_extensions.json")]:
        if cand.exists():
            data = json.loads(cand.read_text(encoding="utf-8-sig"))
            for k, v in data.get("aliases", {}).items():
                norm_map[compact(k)] = v
    return {"norm_map": norm_map, "scheme": scheme, "rules": rules}


def parse_shorts_input(url_input: str, comment_input: str = "") -> dict[str, Any]:
    assets = load_team_assets()
    title = "직접 추가한 쇼츠 레시피"
    video_id = f"custom_{datetime.now().strftime('%H%M%S')}"
    link_url = url_input.strip() or "https://www.youtube.com/shorts/"
    combined_text = comment_input.strip()

    if url_input.strip():
        video_id = video_id_from_url(url_input.strip())
        link_url = f"https://www.youtube.com/shorts/{video_id}"
        try:
            from yt_dlp import YoutubeDL

            ydl_opts = {
                "skip_download": True,
                "getcomments": True,
                "extractor_args": {"youtube": {"max_comments": ["15"], "comment_sort": ["top"]}},
                "quiet": True,
                "no_warnings": True,
                "socket_timeout": 8,
            }
            with YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
            title = info.get("title") or title
            desc = info.get("description") or ""
            comments = info.get("comments") or []
            pinned = next((c.get("text", "") for c in comments if c.get("author_is_uploader") or c.get("is_pinned")), "")
            combined_text = f"{desc}\n\n{pinned}\n\n{comment_input}".strip()
        except Exception:
            if not combined_text:
                # 유튜브 서버 차단 환경에서도 URL 기반 기본 분석이 깨지지 않도록 안내
                raise RuntimeError("유튜브 댓글 자동 수집이 제한되었습니다. 쇼츠 고정 댓글의 레시피 텍스트도 함께 붙여넣어 주세요!")

    if not combined_text:
        raise ValueError("쇼츠 링크 또는 댓글 레시피 텍스트를 입력해 주세요.")

    lines = [ln.strip() for ln in clean_text(combined_text).splitlines() if ln.strip()]
    ing_lines, step_lines = [], []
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

    norm_map = assets["norm_map"]
    raw_ings, norm_ings = [], []
    for iln in ing_lines:
        for p in re.split(r"[,·•/]\s*", iln):
            p = re.sub(r"^[-•*]\s*", "", p).strip()
            if not p or len(p) > 35:
                continue
            raw_ings.append(p)
            name_only = AMOUNT_RE.sub("", p).strip(" ()[]·-")
            key = compact(name_only)
            std = norm_map.get(key)
            if not std:
                for k_map, v_map in norm_map.items():
                    if len(k_map) >= 2 and k_map in key:
                        std = v_map
                        break
            final_ing = std or name_only
            if final_ing and final_ing not in norm_ings:
                norm_ings.append(final_ing)

    clean_steps = [re.sub(r"^\s*(?:\d{1,2}\s*[.)、:]|[①-⑳]|[-•])\s*", "", s).strip() for s in step_lines if s.strip()]
    est_time = max(10, min(45, len(clean_steps) * 4 + 5)) if clean_steps else 15

    # 카테고리 분류
    cat = "메인반찬"
    for rule in assets["rules"]["종류별"]:
        if re.search(rule["pattern"], f"{title}\n{combined_text}"):
            cat = rule["value"]
            break

    new_recipe = {
        "id": f"shorts_{video_id}",
        "name": title[:32],
        "category": cat,
        "meal_times": ["아침", "점심", "저녁"],
        "time_min": est_time,
        "difficulty": "하" if est_time <= 15 else "중",
        "situation": "다이어트",
        "method": "볶음",
        "image_url": "https://images.unsplash.com/photo-1498837167922-ddd27525d352?w=600&q=80",
        "link_url": link_url,
        "ingredients": norm_ings if norm_ings else ["양배추", "달걀"],
        "ingredients_detail": raw_ings if raw_ings else (norm_ings if norm_ings else ["원문 참고"]),
        "steps": clean_steps if clean_steps else ["쇼츠 원문 및 댓글의 조리 순서를 참고해 조리합니다."],
    }

    shorts_entry = {
        "레시피키": f"youtube:{video_id}",
        "영상제목": title,
        "종류별": cat,
        "상황별": "다이어트",
        "방법별": "볶음",
        "조리시간_분": est_time,
        "재료목록": new_recipe["ingredients"],
    }
    return new_recipe, shorts_entry


# ==============================================================================
# 3. 취향 벡터 계산 및 추천 랭킹 로직
# ==============================================================================
def get_current_time_context() -> tuple[str, str]:
    # 한국 표준시(KST, UTC+9) 기준 현재 시각
    kst_hour = (datetime.now(timezone.utc).hour + 9) % 24
    if 6 <= kst_hour < 11:
        return f"{kst_hour:02d}시 (아침 활동 시간대)", "아침"
    if 11 <= kst_hour < 15:
        return f"{kst_hour:02d}시 (점심 활동 시간대)", "점심"
    if 15 <= kst_hour < 18:
        return f"{kst_hour:02d}시 (오후 간식 시간대)", "간식"
    if 18 <= kst_hour < 22:
        return f"{kst_hour:02d}시 (저녁 활동 시간대)", "저녁"
    return f"{kst_hour:02d}시 (야식·가벼운 한끼 시간대)", "야식"


def compute_preference_weights() -> dict[str, float]:
    weights: dict[str, float] = {}
    # 1) 사전 학습된 쇼츠 4건 + 사용자가 직접 추가한 쇼츠 반영
    for s in st.session_state.shorts_history:
        for ing in s.get("재료목록", []):
            weights[ing] = weights.get(ing, 0.0) + 1.0
    # 2) 만들어먹은 음식 / 또 만들어먹을래요 클릭 가중치 추가
    for r_id in st.session_state.cooked_ids:
        rec = find_recipe_by_id(r_id)
        if rec:
            for ing in rec["ingredients"]:
                weights[ing] = weights.get(ing, 0.0) + 1.2
    for r_id in st.session_state.remake_ids:
        rec = find_recipe_by_id(r_id)
        if rec:
            for ing in rec["ingredients"]:
                weights[ing] = weights.get(ing, 0.0) + 1.8
    return weights


def find_recipe_by_id(recipe_id: str) -> dict[str, Any] | None:
    for r in st.session_state.all_recipes:
        if r["id"] == recipe_id:
            return r
    return None


def rank_recipes(
    meal_filter: str = "전체",
    category_filter: str = "전체",
    max_time_filter: int = 60,
    prefer_meal_tag: str | None = None,
) -> list[dict[str, Any]]:
    weights = compute_preference_weights()
    scored = []
    for r in st.session_state.all_recipes:
        if meal_filter != "전체" and meal_filter not in r["meal_times"]:
            continue
        if category_filter != "전체" and r["category"] != category_filter:
            continue
        if r["time_min"] > max_time_filter:
            continue

        score = sum(weights.get(ing, 0.0) for ing in r["ingredients"])
        if prefer_meal_tag and prefer_meal_tag in r["meal_times"]:
            score += 2.5
        scored.append((score, r))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [r for _, r in scored]


def get_similar_top3(target_recipe: dict[str, Any]) -> list[dict[str, Any]]:
    target_ings = set(target_recipe["ingredients"])
    sims = []
    for r in st.session_state.all_recipes:
        if r["id"] == target_recipe["id"]:
            continue
        overlap = len(target_ings & set(r["ingredients"]))
        cat_bonus = 1.5 if r["category"] == target_recipe["category"] else 0.0
        sims.append((overlap + cat_bonus, r))
    sims.sort(key=lambda x: x[0], reverse=True)
    return [r for _, r in sims[:3]]


def open_recipe_detail(recipe_id: str) -> None:
    st.session_state.selected_recipe_id = recipe_id
    # 마이페이지 최근 열람 목록 기록 (중복 제거 후 최신순)
    viewed = [x for x in st.session_state.recent_viewed_ids if x != recipe_id]
    viewed.insert(0, recipe_id)
    st.session_state.recent_viewed_ids = viewed[:10]


# ==============================================================================
# 4. 스타일링 및 화면 구성 (로고 -> 로그인 -> 메인 3개 탭)
# ==============================================================================
def inject_app_css() -> None:
    st.markdown(
        """
        <style>
        @import url('https://cdn.jsdelivr.net/gh/orioncactus/pretendard/dist/web/static/pretendard.css');
        html, body, [class*="css"] {
            font-family: 'Pretendard', -apple-system, BlinkMacSystemFont, sans-serif;
        }
        .block-container {
            max-width: 760px !important;
            padding-top: 1.5rem !important;
            padding-bottom: 3rem !important;
        }
        .logo-box {
            text-align: center;
            padding: 48px 20px;
            background: linear-gradient(135deg, #ECFDF5 0%, #F0FDF4 100%);
            border: 1px solid #BBF7D0;
            border-radius: 24px;
            margin-top: 30px;
            margin-bottom: 24px;
        }
        .logo-emoji { font-size: 56px; margin-bottom: 10px; }
        .logo-title { font-size: 30px; font-weight: 800; color: #14532D; letter-spacing: -0.03em; }
        .logo-sub { font-size: 14px; color: #166534; margin-top: 8px; }
        .banner-card {
            background-color: #FFFFFF;
            border: 1px solid #E5E7EB;
            border-radius: 16px;
            padding: 16px 18px;
            margin-bottom: 14px;
            box-shadow: 0 2px 6px rgba(0,0,0,0.03);
        }
        .banner-title {
            font-size: 16px;
            font-weight: 800;
            color: #111827;
            margin-bottom: 10px;
        }
        .mini-menu-card {
            background-color: #F0FDF4;
            border: 1px solid #BBF7D0;
            border-radius: 12px;
            padding: 12px;
            text-align: center;
            height: 100%;
        }
        .mini-menu-name { font-size: 14px; font-weight: 700; color: #14532D; margin-bottom: 4px; }
        .mini-menu-time { font-size: 12px; color: #15803D; font-weight: 600; }
        .profile-box {
            display: flex;
            align-items: center;
            gap: 16px;
            background: #F9FAFB;
            border: 1px solid #E5E7EB;
            border-radius: 16px;
            padding: 18px;
            margin-bottom: 16px;
        }
        .avatar-circle {
            width: 64px;
            height: 64px;
            border-radius: 50%;
            background-color: #D1D5DB;
            display: flex;
            align-items: center;
            justify-content: center;
            font-size: 32px;
            color: #FFFFFF;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def init_session_state() -> None:
    if "page" not in st.session_state:
        st.session_state.page = "logo"  # logo -> login -> main
    if "user_id" not in st.session_state:
        st.session_state.user_id = "healthy_foodie"
    if "all_recipes" not in st.session_state:
        st.session_state.all_recipes = list(RECIPE_DATABASE)
    if "shorts_history" not in st.session_state:
        st.session_state.shorts_history = list(PRETRAINED_SHORTS_HISTORY)
    if "selected_recipe_id" not in st.session_state:
        st.session_state.selected_recipe_id = RECIPE_DATABASE[0]["id"]
    if "cooked_ids" not in st.session_state:
        st.session_state.cooked_ids = ["r05"]  # 초기 샘플 1건
    if "remake_ids" not in st.session_state:
        st.session_state.remake_ids = ["r02"]  # 초기 샘플 1건
    if "saved_later_ids" not in st.session_state:
        st.session_state.saved_later_ids = ["r01", "r04"]  # 초기 샘플 2건
    if "recent_viewed_ids" not in st.session_state:
        st.session_state.recent_viewed_ids = ["r01", "r02"]
    if "expand_cooked" not in st.session_state:
        st.session_state.expand_cooked = False
    if "expand_remake" not in st.session_state:
        st.session_state.expand_remake = False
    if "expand_later" not in st.session_state:
        st.session_state.expand_later = False


# ==============================================================================
# 화면 1: 메인 로고 화면
# ==============================================================================
def render_logo_screen() -> None:
    st.markdown(
        """
        <div class="logo-box">
            <div class="logo-emoji">🥗</div>
            <div class="logo-title">What do you want to eat?</div>
            <div class="logo-sub">취향 기반 시간대별 맞춤 레시피 추천</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    if st.button("시작하기 (로그인 화면으로 이동)", type="primary", use_container_width=True):
        st.session_state.page = "login"
        st.rerun()


# ==============================================================================
# 화면 2: 로그인 화면 (아이디 + 비밀번호)
# ==============================================================================
def render_login_screen() -> None:
    st.markdown("### 🔐 로그인")
    st.caption("아이디와 비밀번호를 입력하면 미리 학습된 건강식 쇼츠 취향 프로필과 연결됩니다.")

    with st.form("login_form"):
        user_id = st.text_input("아이디", value="healthy_foodie", placeholder="아이디를 입력하세요")
        password = st.text_input("비밀번호", value="1234", type="password", placeholder="비밀번호를 입력하세요")
        submitted = st.form_submit_button("로그인", type="primary", use_container_width=True)

        if submitted:
            if not user_id.strip() or not password.strip():
                st.error("아이디와 비밀번호를 모두 입력해 주세요.")
            else:
                st.session_state.user_id = user_id.strip()
                st.session_state.page = "main"
                st.rerun()

    if st.button("← 로고 화면으로 돌아가기"):
        st.session_state.page = "logo"
        st.rerun()


# ==============================================================================
# 보조 컴포넌트: 클릭 가능한 TOP 표 렌더링 (TOP10 & 유사 TOP3 공용)
# ==============================================================================
def render_clickable_rank_table(recipes: list[dict[str, Any]], key_prefix: str) -> None:
    if not recipes:
        st.info("조건에 해당하는 레시피가 없습니다.")
        return

    # 표 헤더
    h1, h2, h3, h4, h5 = st.columns([1.1, 3.2, 1.8, 1.5, 1.1])
    h1.markdown("**순위**")
    h2.markdown("**메뉴명**")
    h3.markdown("**카테고리**")
    h4.markdown("**조리시간(분)**")
    h5.markdown("**난이도**")
    st.divider()

    for idx, r in enumerate(recipes, 1):
        c1, c2, c3, c4, c5 = st.columns([1.1, 3.2, 1.8, 1.5, 1.1])
        c1.markdown(f"**Top{idx}**")
        if c2.button(r["name"], key=f"{key_prefix}_btn_{r['id']}_{idx}", use_container_width=True):
            open_recipe_detail(r["id"])
            st.rerun()
        c3.write(r["category"])
        c4.write(f"{r['time_min']}분")
        c5.write(r["difficulty"])


# ==============================================================================
# 화면 3-1: 메뉴추천 탭 (5개 배너 구성)
# ==============================================================================
def render_menu_recommend_tab() -> None:
    time_label, meal_tag = get_current_time_context()
    top_prefs = sorted(compute_preference_weights().items(), key=lambda x: x[1], reverse=True)[:4]
    pref_tags_str = ", ".join([f"#{k}" for k, _ in top_prefs])

    # --------------------------------------------------------------------------
    # 첫 번째 배너: 로그인 시각/주 활동 시간대 + 취향 기반 맞춤 추천 (메뉴 3개: 메뉴명, 조리시간)
    # --------------------------------------------------------------------------
    st.markdown(
        f"""
        <div class="banner-card">
            <div class="banner-title">⏰ {time_label} · 취향 기반 맞춤 추천</div>
            <div style="font-size:12px; color:#15803D; margin-bottom:10px;">
                사전 학습된 쇼츠 취향({len(st.session_state.shorts_history)}건 반영 · 핵심 선호: {pref_tags_str})
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    time_based_top3 = rank_recipes(prefer_meal_tag=meal_tag)[:3]
    cols = st.columns(3)
    for col, item in zip(cols, time_based_top3):
        with col:
            st.markdown(
                f"""
                <div class="mini-menu-card">
                    <div class="mini-menu-name">{item['name']}</div>
                    <div class="mini-menu-time">⏱ {item['time_min']}분</div>
                </div>
                """,
                unsafe_allow_html=True,
            )
            if st.button("레시피 보기", key=f"banner1_{item['id']}", use_container_width=True):
                open_recipe_detail(item["id"])
                st.rerun()

    st.markdown("---")

    # --------------------------------------------------------------------------
    # 두 번째 배너: 식사시간대, 음식 카테고리, 조리시간 + 직접 쇼츠 링크 붙여넣기 기능 추가
    # --------------------------------------------------------------------------
    st.markdown("#### 조건 필터 & 쇼츠 링크 취향 추가")
    f1, f2, f3 = st.columns(3)
    with f1:
        meal_filter = st.selectbox("식사시간대", ["전체", "아침", "점심", "저녁", "간식", "야식"])
    with f2:
        category_filter = st.selectbox("음식 카테고리", ["전체", "메인반찬", "밥/죽/떡", "국/탕", "찌개", "면/만두", "샐러드", "빵", "디저트"])
    with f3:
        max_time_filter = st.selectbox("조리시간", [60, 15, 20, 30], format_func=lambda x: "전체 (60분 이내)" if x == 60 else f"{x}분 이내")

    with st.expander("먹고 싶은 음식 링크 직접 붙여넣기"):
        shorts_url = st.text_input("YouTube Shorts 링크 붙여넣기", placeholder="https://www.youtube.com/shorts/...")
        shorts_comment = st.text_area(
            "고정 댓글 / 레시피 텍스트 (URL만 넣거나 댓글 내용을 함께 붙여넣으세요)",
            height=90,
            placeholder="예: 재료: 양배추 150g, 달걀 2개, 참치액 1T / 만드는 법: 채 썬 양배추와 달걀을 섞어 팬에 부친다.",
        )
        if st.button("쇼츠 레시피 분석 및 추천에 반영", type="primary"):
            try:
                new_rec, new_short = parse_shorts_input(shorts_url, shorts_comment)
                st.session_state.shorts_history.append(new_short)
                st.session_state.all_recipes.insert(0, new_rec)
                st.session_state.saved_later_ids.insert(0, new_rec["id"])
                open_recipe_detail(new_rec["id"])
                st.success(f"'{new_rec['name']}' 분석 완료! 상단 취향 추천과 TOP10 목록에 즉시 반영되었습니다.")
                st.rerun()
            except Exception as e:
                st.error(str(e))

    st.markdown("---")

    # --------------------------------------------------------------------------
    # 세 번째 배너: 추천 레시피 TOP10 표 (Top1, Top2... + 메뉴명 클릭 시 레시피 화면 전환)
    # --------------------------------------------------------------------------
    st.markdown("#### 추천 레시피 TOP10")
    top10_recipes = rank_recipes(meal_filter=meal_filter, category_filter=category_filter, max_time_filter=max_time_filter)[:10]
    render_clickable_rank_table(top10_recipes, key_prefix="top10")

    st.markdown("---")

    # --------------------------------------------------------------------------
    # 네 번째 배너: 메뉴명, 재료, 레시피 + 메뉴 사진(누르면 레시피 링크 연결) + 액션 버튼 3종
    # --------------------------------------------------------------------------
    st.markdown("#### 선택된 레시피 상세 보기")
    current_recipe = find_recipe_by_id(st.session_state.selected_recipe_id) or st.session_state.all_recipes[0]

    left_col, right_col = st.columns([1.35, 1])
    with left_col:
        st.markdown(f"### {current_recipe['name']}")
        st.caption(f"카테고리: {current_recipe['category']} · 조리시간: {current_recipe['time_min']}분 · 난이도: {current_recipe['difficulty']}")
        st.markdown("**[필요한 재료]**")
        st.write(", ".join(current_recipe["ingredients_detail"]))
        st.markdown("**[조리 순서]**")
        for idx, step in enumerate(current_recipe["steps"], 1):
            st.markdown(f"{idx}. {step}")

    with right_col:
        # 사진 클릭 시 해당 레시피 링크로 새 창 연결 (HTML 앵커 태그)
        st.markdown(
            f"""
            <a href="{current_recipe['link_url']}" target="_blank" title="클릭하면 원본 레시피 링크로 이동합니다">
                <img src="{current_recipe['image_url']}" style="width:100%; border-radius:14px; border:1px solid #E5E7EB; object-fit:cover;" />
            </a>
            <div style="text-align:center; font-size:12px; color:#2563EB; margin-top:6px;">
                사진을 누르면 원본 레시피 링크로 연결됩니다
            </div>
            """,
            unsafe_allow_html=True,
        )

    # 버튼 행: 만들어먹었어요 / 또 만들어먹을래요 / 나중에 만들어먹을래요 / 이전 레시피로 돌아가기
    b1, b2, b3, b4 = st.columns(4)
    with b1:
        if st.button("만들어먹었어요", key="btn_cooked", use_container_width=True):
            if current_recipe["id"] not in st.session_state.cooked_ids:
                st.session_state.cooked_ids.insert(0, current_recipe["id"])
            st.toast("'만들어먹었어요'에 저장되었습니다!")
    with b2:
        if st.button("또 만들어먹을래요", key="btn_remake", use_container_width=True):
            if current_recipe["id"] not in st.session_state.cooked_ids:
                st.session_state.cooked_ids.insert(0, current_recipe["id"])
            if current_recipe["id"] not in st.session_state.remake_ids:
                st.session_state.remake_ids.insert(0, current_recipe["id"])
            st.toast("'만들어먹었어요' 및 '또 만들어먹을래요'에 저장되었습니다!")
    with b3:
        if st.button("나중에 만들어먹기", key="btn_later", use_container_width=True):
            if current_recipe["id"] not in st.session_state.saved_later_ids:
                st.session_state.saved_later_ids.insert(0, current_recipe["id"])
            st.toast("'나중에 만들어먹을래요'에 저장되었습니다!")
    with b4:
        if st.button("이전 레시피로 돌아가기", key="btn_prev", use_container_width=True):
            if len(st.session_state.recent_viewed_ids) >= 2:
                prev_id = st.session_state.recent_viewed_ids[1]
                st.session_state.selected_recipe_id = prev_id
                st.rerun()
            else:
                st.toast("이전 열람 레시피가 없습니다.")

    st.markdown("---")

    # --------------------------------------------------------------------------
    # 다섯 번째 배너: 유사 추천 메뉴 Top3 표 (세 번째 배너와 같은 형식)
    # --------------------------------------------------------------------------
    st.markdown("#### 유사 추천 메뉴 Top3")
    similar_top3 = get_similar_top3(current_recipe)
    render_clickable_rank_table(similar_top3, key_prefix="sim3")


# ==============================================================================
# 화면 3-2: 취향저장소 탭 (3개 배너 + 표 형식 + 메뉴명 클릭 시 레시피 이동 + 더보기 버튼)
# ==============================================================================
def render_vault_section(title: str, id_list: list[str], expand_key: str, prefix: str) -> None:
    st.markdown(f"#### {title} ({len(id_list)}건)")
    recipes = [find_recipe_by_id(rid) for rid in id_list]
    recipes = [r for r in recipes if r is not None]

    if not recipes:
        st.caption("아직 저장된 음식이 없습니다. 메뉴추천 탭에서 버튼을 눌러 저장해 보세요.")
        return

    is_expanded = st.session_state[expand_key]
    visible_recipes = recipes if is_expanded else recipes[:2]  # 기본은 최근 2건까지만 미리보기

    h1, h2, h3, h4 = st.columns([3.5, 2.0, 1.5, 1.2])
    h1.markdown("**메뉴명**")
    h2.markdown("**카테고리**")
    h3.markdown("**조리시간**")
    h4.markdown("**난이도**")

    for idx, r in enumerate(visible_recipes):
        c1, c2, c3, c4 = st.columns([3.5, 2.0, 1.5, 1.2])
        if c1.button(r["name"], key=f"vault_{prefix}_{r['id']}_{idx}", use_container_width=True):
            open_recipe_detail(r["id"])
            st.session_state.vault_jump_notice = f"'{r['name']}' 레시피를 불러왔습니다. 상단 **메뉴추천** 탭을 누르면 바로 상세 화면이 보입니다."
            st.rerun()
        c2.write(r["category"])
        c3.write(f"{r['time_min']}분")
        c4.write(r["difficulty"])

    if len(recipes) > 2:
        btn_label = "접기 ▲" if is_expanded else f"더보기 ({len(recipes)}건 전체 보기) ▼"
        if st.button(btn_label, key=f"more_{prefix}"):
            st.session_state[expand_key] = not is_expanded
            st.rerun()


def render_taste_vault_tab() -> None:
    if st.session_state.get("vault_jump_notice"):
        st.info(st.session_state.vault_jump_notice)
        st.session_state.vault_jump_notice = None

    # 첫 번째 배너: 만들어먹었어요 버튼 누른 음식
    render_vault_section("만들어먹었어요", st.session_state.cooked_ids, "expand_cooked", "cooked")
    st.markdown("---")

    # 두 번째 배너: 또 만들어먹을래요 버튼 누른 음식
    render_vault_section("또 만들어먹을래요", st.session_state.remake_ids, "expand_remake", "remake")
    st.markdown("---")

    # 세 번째 배너: 나중에 만들어먹을래요 음식
    render_vault_section("나중에 만들어먹을래요", st.session_state.saved_later_ids, "expand_later", "later")


# ==============================================================================
# 화면 3-3: 마이페이지 탭 (프로필 + 환경설정 + 최근 열람한 음식 목록)
# ==============================================================================
def render_mypage_tab() -> None:
    st.markdown(
        f"""
        <div class="profile-box">
            <div class="avatar-circle">👤</div>
            <div>
                <div style="font-size:18px; font-weight:800; color:#111827;">{st.session_state.user_id}</div>
                <div style="font-size:13px; color:#6B7280; margin-top:2px;">건강식 쇼츠 취향 학습 프로필 활성화됨</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    st.markdown("#### 환경설정")
    st.toggle("식사 시간대 자동 맞춤 알림", value=True)
    st.toggle("쇼츠 저장 시 자동 재료 정규화 적용", value=True)

    st.markdown("---")
    st.markdown("#### 최근 열람한 음식 목록")
    recent_recipes = [find_recipe_by_id(rid) for rid in st.session_state.recent_viewed_ids]
    recent_recipes = [r for r in recent_recipes if r is not None]

    if not recent_recipes:
        st.caption("최근 열람한 기록이 없습니다.")
    else:
        for r in recent_recipes:
            st.markdown(f"- **{r['name']}** ({r['category']} · {r['time_min']}분 · 난이도 {r['difficulty']})")

    st.markdown("---")
    if st.button("로그아웃"):
        st.session_state.page = "login"
        st.rerun()


# ==============================================================================
# 메인 엔트리포인트
# ==============================================================================
def main() -> None:
    st.set_page_config(page_title="What do you want to eat?", page_icon="🥗", layout="centered")
    inject_app_css()
    init_session_state()

    if st.session_state.page == "logo":
        render_logo_screen()
    elif st.session_state.page == "login":
        render_login_screen()
    else:
        st.markdown("### What do you want to eat?")
        tab1, tab2, tab3 = st.tabs(["메뉴추천", "취향저장소", "마이페이지"])
        with tab1:
            render_menu_recommend_tab()
        with tab2:
            render_taste_vault_tab()
        with tab3:
            render_mypage_tab()


if __name__ == "__main__":
    main()

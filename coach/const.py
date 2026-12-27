"""이름표와 셋업 항목 정의."""

TRACKS = {
    0: "호주 멜버른", 2: "중국 상하이", 3: "바레인", 4: "스페인 바르셀로나", 5: "모나코", 6: "캐나다",
    7: "영국 실버스톤", 9: "헝가리", 10: "벨기에 스파", 11: "이탈리아 몬차", 12: "싱가포르", 13: "일본 스즈카",
    14: "아부다비", 15: "미국 텍사스", 16: "브라질", 17: "오스트리아", 19: "멕시코", 20: "아제르바이잔 바쿠",
    26: "네덜란드 잔드보르트", 27: "이몰라", 29: "사우디 제다", 30: "마이애미", 31: "라스베이거스", 32: "카타르",
    39: "실버스톤(역방향)", 40: "오스트리아(역방향)", 41: "잔드보르트(역방향)", 42: "마드리드",
}
TEAMS = {
    476: "메르세데스", 477: "페라리", 478: "레드불", 479: "윌리엄스", 480: "애스턴마틴", 481: "알핀",
    482: "RB", 483: "하스", 484: "맥라렌", 485: "아우디", 486: "캐딜락",
}
SESSIONS = {
    0: "알 수 없음", 1: "연습 1", 2: "연습 2", 3: "연습 3", 4: "짧은 연습", 5: "Q1", 6: "Q2", 7: "Q3", 8: "짧은 퀄리",
    9: "원샷 퀄리", 10: "스프린트 Q1", 11: "스프린트 Q2", 12: "스프린트 Q3", 13: "짧은 스프린트 퀄리",
    14: "원샷 스프린트 퀄리", 15: "레이스", 16: "레이스 2", 17: "레이스 3", 18: "타임 트라이얼",
}
TYRES = {16: "소프트", 17: "미디엄", 18: "하드", 7: "인터", 8: "웻"}
TC = ("TC 끔", "TC 중간", "TC 전체")                       # 트랙션 컨트롤

# key, 화면 이름, 게임 영어 이름, 최소, 최대, 한 칸, 묶음
PARAMS = [
    ("FW", "프론트 윙", "Front Wing", 0, 50, 1, "aero"),
    ("RW", "리어 윙", "Rear Wing", 0, 50, 1, "aero"),
    ("on", "온 스로틀 디프", "On-Throttle", 10, 100, 5, "diff"),
    ("off", "오프 스로틀 디프", "Off-Throttle", 10, 100, 5, "diff"),
    ("FS", "프론트 서스펜션", "Front Suspension", 1, 41, 1, "susp"),
    ("RS", "리어 서스펜션", "Rear Suspension", 1, 41, 1, "susp"),
    ("FA", "프론트 안티롤바", "Front Anti-Roll Bar", 1, 21, 1, "arb"),
    ("RA", "리어 안티롤바", "Rear Anti-Roll Bar", 1, 21, 1, "arb"),
    ("FRH", "프론트 차고", "Front Ride Height", 15, 35, 1, "height"),
    ("RRH", "리어 차고", "Rear Ride Height", 40, 60, 1, "height"),
    ("BB", "브레이크 배분", "Brake Bias", 50, 70, 1, "brake"),
    ("FT", "앞 타이어 압력", "Front Tyres", 22.5, 29.5, 0.5, "tyre"),
    ("RT", "뒤 타이어 압력", "Rear Tyres", 20.5, 26.5, 0.5, "tyre"),
]
KEYS = [p[0] for p in PARAMS]
STEP = {p[0]: p[5] for p in PARAMS}
LIMIT = {p[0]: (p[3], p[4]) for p in PARAMS}
NAME = {p[0]: p[1] for p in PARAMS}
GROUP = {p[0]: p[6] for p in PARAMS}
# 파크페르메에서 퀄리 뒤에 바꿀 항목. 윙, 오프 스로틀 디프, 브레이크 배분, 타이어 압력
RACE_KEYS = ("FW", "off", "BB", "FT", "RT")

QUALI = {5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 18}
RACE = {15, 16, 17}


def car_key(team, equal):
    """이퀄이면 모든 차가 같으므로 하나로 묶는다. 시즌이 다르면 다른 차라서 나눈다"""
    if not equal:
        return str(team)
    return "EQ" if team is None or min(TEAMS) <= team <= max(TEAMS) else "EQ25" if team < min(TEAMS) else "EQ27"


def is_eq(key):
    return key[:2] == "EQ"


def car_name(key):
    if is_eq(key):
        return "이퀄" + (f" (20{key[2:]} 시즌)" if key[2:] else "")
    return "논이퀄 " + TEAMS.get(int(key), f"팀 {key}")


def fmt(k, v):
    return f"{v:.1f}" if STEP[k] == 0.5 else f"{v:g}"

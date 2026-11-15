"""대본 자동 검사 (v2 규칙). 다른 검사기(check_scripts_v3.py)가 불러 쓸 수 있게 함수로 감쌌다.
실행: python check_scripts.py [대본 glob]  → 마지막 줄 errors 0 이어야 함"""
import json,glob,re,sys

# fact -> (session, required tokens)
REQ={
"A1":(1,["프론트엔드","스타트업"]),"A2":(2,["모래알랩"]),"A3":(3,["기계공학"]),"A4":(4,["두부","3살","고양이"]),
"A5":(5,["운전면허가 없"]),"A6":(7,["3월 14일"]),
"B1":(1,["고수","못 먹어"]),"B2":(2,["아이스 아메리카노","겨울"]),"B3":(3,["재즈 피아노","빌 에반스"]),"B4":(3,["매운 음식을 좋아"]),
"B5":(4,["6시"]),"B6":(5,["제일 좋아하는 운동이 클라이밍"]),"B7":(6,["전화 통화는 진짜 싫어","문자가 편"]),
"B8":(8,["짙은 초록"]),"B9":(6,["SF는 좋아","공포는 진짜 못"]),"B10":(9,["바다보다 산"]),"B11":(8,["소금빵"]),"B12":(9,["회의는 오전"]),
"C1":(1,["여동생 민지","대학생"]),"C2":(5,["디자이너 유나"]),"C3":(2,["태오","서울"]),"C4":(3,["여자친구 하은"]),
"C5":(4,["엄마","청주","꽃집"]),"C6":(9,["입사 동기 수빈","이직"]),"C7":(6,["아빠 취미가 낚시"]),"C8":(7,["하은이 생일이 5월 2일"]),
"C9":(8,["재원"]),"C10":(9,["민지","일본","교환학생"]),
"D1":(1,["12월 5일","워크숍"]),"D2":(2,["12월 12일","1주년"]),"D3":(5,["12월 20일","민지","작품 발표회"]),"D4":(6,["12월 18일","건강검진"]),
"D5":(5,["12월 24일","청주 부모님"]),"D6":(9,["12월 27일","송년회"]),"D7":(7,["1월 10일","해커톤"]),"D8":(8,["12월 15일","서울","태오 결혼식"]),
"E1":(1,["대전 유성구"]),"E2":(2,["맥북"]),"E3":(3,["저녁은 채식"]),"E4":(3,["강도현"]),"E5":(4,["12월 8일 오후 3시","치과"]),
"E6":(4,["가계부 앱"]),"E7":(6,["화요일"]),"E8":(3,["간호사"]),
"E1u":(7,["부산 해운대","원격"]),"E2u":(6,["윈도우 노트북"]),"E3u":(8,["채식은 그만"]),"E4u":(9,["오세린"]),
"E5u":(6,["12월 11일","치과"]),"E6u":(8,["가계부 앱은 접고","등산 기록 앱"]),"E7u":(9,["목요일"]),"E8u":(7,["간호사 그만두고","대학원"]),
"F1":(1,["김치찌개"]),"F2":(2,["우산"]),"F3":(4,["지하철","졸"]),"F4":(5,["컵라면"]),"F5":(7,["23개"]),"F6":(9,["회의가 3개"]),
}
# tokens that must appear only in listed sessions
EXCL={"프론트엔드":[1],"모래알랩":[2],"기계공학":[3],"두부":[4],"운전면허":[5],"3월 14일":[7],"고수":[1],"아이스":[2],
"재즈":[3],"빌 에반스":[3],"매운":[3],"6시":[4],"전화":[6],"초록":[8],"SF":[6],"공포":[6],"바다":[9],"소금빵":[8],"오전":[9],
"민지":[1,5,9],"유나":[5],"태오":[2,8],"하은":[3,7],"청주":[4,5],"꽃집":[4],"수빈":[9],"낚시":[6],"5월 2일":[7],"재원":[8],
"일본":[9],"교환학생":[9],"워크숍":[1],"12월 5일":[1],"12월 12일":[2],"1주년":[2],"12월 20일":[5],"발표회":[5],"12월 18일":[6],
"건강검진":[6],"12월 24일":[5],"12월 27일":[9],"송년회":[9],"1월 10일":[7],"해커톤":[7],"12월 15일":[8],"결혼식":[8],
"대전":[1],"유성구":[1],"부산":[7,9],"해운대":[7],"원격":[7],"맥북":[2],"윈도우":[6],"채식":[3,8],"강도현":[3],"오세린":[9],
"치과":[4,6],"12월 8일":[4],"12월 11일":[6],"가계부":[4,8],"등산":[8],"화요일":[6],"목요일":[9],"간호사":[3,7],"대학원":[7],
"김치찌개":[1],"우산":[2],"지하철":[4],"컵라면":[5],"23개":[7],"회의가 3개":[9],"클라이밍":[5,6,8,9],"여자친구":[2,3],"팀장":[3,9]}
# v2: 단어 변형까지 잡는 정규식 검사 (허용 세션 밖에 나오면 오류)
EXCL_RE={r"매[운워웠]|맵[게고다]":[3], r"생일":[7], r"채식":[3,8], r"클라이밍":[5,6,8,9]}


def load(pattern="data/scripts/session_*.json"):
    sess={}
    for f in sorted(glob.glob(pattern)):
        j=json.load(open(f,encoding="utf-8")); sess[j["session"]]=j
    return sess


def check(sess, exempt=None):
    """v2 규칙 검사. exempt={(단어, 세션): 허용 구절} 이면 그 세션에서는 허용 구절 안의 단어를 누출로 보지 않는다."""
    exempt=exempt or {}
    def text(n, tok):
        t=" ".join(sess[n]["user_turns"])
        return t.replace(exempt[(tok,n)],"") if (tok,n) in exempt else t
    err=0
    for fid,(s,toks) in REQ.items():
        j=sess[s]; t=j["fact_turns"].get(fid)
        if t is None: print("no turn map",fid); err+=1; continue
        turn=j["user_turns"][t]
        for tok in toks:
            if tok not in turn: print("MISSING",fid,s,t,tok); err+=1
    for tok,allowed in EXCL.items():
        for n in sess:
            if tok in text(n,tok) and n not in allowed: print("LEAK",tok,"in session",n); err+=1
        if not any(tok in " ".join(sess[a]["user_turns"]) for a in allowed): print("UNUSED excl token",tok); err+=1
    for pat,allowed in EXCL_RE.items():
        for n,j in sess.items():
            for i,t in enumerate(j["user_turns"]):
                if re.search(pat,t) and n not in allowed: print("LEAK(re)",pat,"S",n,"T",i+1,t); err+=1
    # turn map completeness
    mapped=[k for j in sess.values() for k in j["fact_turns"]]
    print("mapped",len(mapped),"unique",len(set(mapped)),"req",len(REQ), "missing map", set(REQ)-set(mapped), "extra", set(mapped)-set(REQ))
    print("turns per session",{n:len(j["user_turns"]) for n,j in sess.items()})
    return err


if __name__ == "__main__":
    SCRIPT_GLOB=sys.argv[1] if len(sys.argv)>1 else "data/scripts/session_*.json"
    print("errors",check(load(SCRIPT_GLOB)))

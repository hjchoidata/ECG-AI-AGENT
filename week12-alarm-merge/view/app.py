"""
로컬 검토 화면 (12주차, Streamlit)

- 내 컴퓨터 안에서만 연다. 주소와 통계 끄기는 .streamlit/config.toml 에 있다
- 읽기만 한다: data/(L0 파형), work/<레코드>/detect.json(L1 사건 시각), export/summary.json(L2)
- 외부 AI 도, 외부 주소 호출도 없다
- 연구용 시제품. 진단이나 응급도 판단이 아니다

실행: start-view.bat  또는  conda activate ecg-view  후  streamlit run app.py
"""
import json
import re
from pathlib import Path

import numpy as np
import plotly.graph_objects as go
import streamlit as st
import wfdb

HERE = Path(__file__).resolve().parent
DATA, WORK, EXPORT = HERE / "data", HERE / "work", HERE / "export"
NAME = re.compile(r"[A-Za-z0-9_]{1,32}")
KIND = {"VT": ("VT 경보", "#f47230"), "SVT": ("SVT 경보", "#257de0"), "REVIEW": ("검토 필요", "#00b894")}
FULL = {"VT": "심실빈맥", "SVT": "상심실성 빈맥"}
PAD = 5          # 사건 앞뒤로 더 보여 줄 초
MAX_SEC = 20     # 한 화면에 그리는 최대 길이(초)
INK, MUTED, GRID = "#1f1f1f", "#6b6b6b", "#e6e6e6"

st.set_page_config(page_title="ECG 로컬 검토 화면", layout="wide")


def records():
    out = []
    for p in sorted(WORK.glob("*/detect.json")):
        if NAME.fullmatch(p.parent.name) and (DATA / f"{p.parent.name}.hea").exists():
            out.append(p.parent.name)
    return out


def load_detect(rec):
    d = json.loads((WORK / rec / "detect.json").read_text(encoding="utf-8"))
    d = d.get("result", d)
    ev = [dict(e, kind=e["type"]) for e in d["alarms"]] + [dict(e, kind="REVIEW") for e in d["review_needed"]]
    return d, sorted(ev, key=lambda e: e["start_sec"])


def read_wave(rec, lead, t0, t1):
    """필요한 구간만 읽는다. 화면용으로 가운데값만 뺀 원본 파형이다."""
    h = wfdb.rdheader(str(DATA / rec))
    a, b = max(0, int(t0 * h.fs)), min(h.sig_len, int(t1 * h.fs))
    r = wfdb.rdrecord(str(DATA / rec), sampfrom=a, sampto=b, channel_names=[lead])
    y = r.p_signal[:, 0]
    step = max(1, int(h.fs // 480))
    y = y[::step] - np.nanmedian(y)
    return (a + np.arange(len(y)) * step) / h.fs, y, (r.units or ["mV"])[0]


def style(fig, height):
    fig.update_layout(height=height, margin=dict(l=10, r=10, t=10, b=10), plot_bgcolor="white",
                      paper_bgcolor="white", font=dict(color=INK, size=13), showlegend=False)
    fig.update_xaxes(gridcolor=GRID, zeroline=False, tickfont=dict(color=MUTED))
    fig.update_yaxes(gridcolor=GRID, zeroline=False, tickfont=dict(color=MUTED))
    return fig


def timeline(ev, total_sec, picked):
    fig = go.Figure()
    for kind in ("REVIEW", "SVT", "VT"):
        name, color = KIND[kind]
        es = [e for e in ev if e["kind"] == kind]
        fig.add_bar(y=[name] * max(1, len(es)), base=[e["start_sec"] for e in es] or [0],
                    x=[max(e["end_sec"] - e["start_sec"], total_sec / 400) for e in es] or [0],
                    orientation="h", width=0.5,
                    marker=dict(color=color, line=dict(color="white", width=1),
                                opacity=[1.0 if e is picked else 0.55 for e in es] or 1),
                    customdata=[[e["start_sec"], e["end_sec"]] for e in es] or [[0, 0]],
                    hovertemplate=name + "<br>%{customdata[0]:.0f}초 ~ %{customdata[1]:.0f}초<extra></extra>")
    fig.update_layout(barmode="overlay")
    fig.update_xaxes(range=[0, total_sec], title="기록 시작부터 (초)")
    return style(fig, 210)


def waveform(rec, leads, e, t0, t1):
    fig = go.Figure()
    color = KIND[e["kind"]][1]
    gap, ticks = 0.0, []
    for lead in leads:
        x, y, unit = read_wave(rec, lead, t0, t1)
        span = float(np.nanpercentile(y, 99.8) - np.nanpercentile(y, 0.2)) or 1.0
        off = -gap
        fig.add_scatter(x=x, y=y + off, mode="lines", line=dict(color=INK, width=1.3), customdata=y,
                        hovertemplate=f"{lead}  %{{x:.2f}}초  %{{customdata:.2f}} {unit}<extra></extra>")
        ticks.append((off, lead))
        gap += span * 1.3
    fig.add_vrect(x0=max(t0, e["start_sec"]), x1=min(t1, e["end_sec"]), fillcolor=color, opacity=0.12, line_width=0)
    fig.update_xaxes(range=[t0, t1], title="기록 시작부터 (초)")
    fig.update_yaxes(tickvals=[t[0] for t in ticks], ticktext=[t[1] for t in ticks])
    return style(fig, 170 + 130 * len(leads))


# ------------------------------------------------------------------ 화면
st.warning("**연구용 시제품** · 내 컴퓨터에서만 열림 (127.0.0.1) · 진단이나 응급도 판단에 쓰지 않음", icon="⚠️")
st.title("심전도 모델 경보 검토")

recs = records()
if not recs:
    st.info("검토할 기록이 없어요. 먼저 `python ecg_detect.py --record x0014` 처럼 탐지를 돌려 주세요.")
    st.stop()

with st.sidebar:
    st.header("기록 고르기")
    rec = st.selectbox("기록", recs)
    names = wfdb.rdheader(str(DATA / rec)).sig_name
    surface = [n for n in ("II", "V1", "I", "III", "aVR", "aVL", "aVF", "V2", "V3", "V4", "V5", "V6") if n in names]
    leads = st.multiselect("보여 줄 유도 (심전도를 보는 방향)", surface or names,
                           default=[n for n in ("II", "V1") if n in surface] or (surface or names)[:1], max_selections=3)
    st.caption("탐지 결과가 있는 기록만 보여요. 이 화면은 읽기만 하고 아무것도 고치거나 보내지 않아요.")

d, ev = load_detect(rec)
main, side = st.columns([2.6, 1], gap="large")

with main:
    c = st.columns(4)
    c[0].metric("기록 길이", f"{d['monitored_min']}분")
    c[1].metric("VT 경보", f"{d['vt_alarm_count']}건")
    c[2].metric("SVT 경보", f"{d['svt_alarm_count']}건")
    c[3].metric("검토 필요", f"{d['review_count']}건")

    if not ev:
        st.success("이 기록에는 모델 경보도 검토 필요 구간도 없어요. 빈맥이 없다는 뜻은 아니에요.")
    else:
        label = lambda i: f"{KIND[ev[i]['kind']][0]} · {ev[i]['start_sec']:.0f}초 ~ {ev[i]['end_sec']:.0f}초"
        i = st.selectbox("검토할 구간", range(len(ev)), format_func=label)
        e = ev[i]
        shown = d["vt_alarm_count"] + d["svt_alarm_count"] + d["review_count"]
        if shown > len(ev):
            st.caption(f"전체 {shown}건 중 종류별로 앞의 20건까지만 저장돼 있어요.")
        st.plotly_chart(timeline(ev, d["monitored_min"] * 60, e), width="stretch", config={"displayModeBar": False})

        st.subheader("파형")
        lo, hi = max(0.0, e["start_sec"] - PAD), min(d["monitored_min"] * 60, e["end_sec"] + PAD)
        t0 = lo
        if hi - lo > MAX_SEC:
            t0 = st.slider("볼 위치 (초)", float(lo), float(hi - MAX_SEC), float(lo), step=1.0, key=f"{rec}-{i}")
        t1 = min(hi, t0 + MAX_SEC)
        if leads:
            st.plotly_chart(waveform(rec, leads, e, t0, t1), width="stretch", config={"displayModeBar": False})
            st.caption("색칠된 부분이 모델이 고른 구간이에요. 창이 10초 단위라 시작과 끝은 정확하지 않아요.")

        a, b = st.columns(2, gap="large")
        with a:
            st.subheader("왜 이 경보가 떴나")
            if e["kind"] == "REVIEW":
                st.write("경보 조건에는 못 미쳤지만 **한 모델이라도 VT**라고 해서 사람에게 넘긴 구간이에요.")
            else:
                st.write(f"세 모델 중 **2개 이상이 {FULL[e['kind']]}({e['kind']})** 이라고 한 창이 이어진 구간이에요.")
            v = e.get("votes")
            if v:
                want = "VT" if e["kind"] == "REVIEW" else e["kind"]
                st.table({"모델": ["LightGBM", "TabPFN", "로지스틱 회귀"],
                          f"{want}라고 한 창": [f"{v[k]} / {v['windows']}" for k in ("LightGBM", "TabPFN", "Logistic")]})
            else:
                st.caption("모델별 투표가 저장되지 않은 옛 결과예요. ecg_detect.py 를 다시 돌리면 보여요.")
        with b:
            st.subheader("사람이 확인할 것")
            st.markdown("- 색칠된 구간이 실제로 빠르고 규칙적인가\n- 잡음이나 전극 문제로 보이지 않는가\n"
                        "- QRS가 앞뒤 박동보다 넓어졌는가\n- 앞뒤 구간에 놓친 사건은 없는가")
            st.caption("이 경보는 정답 주석을 보고 띄운 게 아니라, 이 환자를 빼고 학습한 모델이 찾은 거예요.")

with side:
    st.subheader("밖으로 나가는 것")
    st.caption("왼쪽 내용(기록 이름, 시각, 파형)은 이 컴퓨터를 떠나지 않아요. 출구 필터를 통과한 아래 집계만 나가요.")
    names_ko = {"records_included": "포함 기록 수", "monitored_hours": "총 시간", "records_with_vt_alarm": "VT 경보가 있던 기록 수",
                "records_with_svt_alarm": "SVT 경보가 있던 기록 수", "records_with_review": "검토 필요가 있던 기록 수",
                "records_without_alarm": "경보 없는 기록 수", "vt_alarms_total": "VT 경보 건수",
                "svt_alarms_total": "SVT 경보 건수", "review_total": "검토 필요 건수"}
    f = EXPORT / "summary.json"
    if f.exists():
        s = json.loads(f.read_text(encoding="utf-8"))
        show = lambda v: "가림 (1~4)" if v == "<5" else "가림" if v == "hidden" else str(v)
        st.table({"항목": [names_ko[k] for k in names_ko if k in s], "값": [show(s[k]) for k in names_ko if k in s]})
    else:
        st.info("아직 내보낸 집계가 없어요.")
    st.caption("외부 AI는 이 화면에 연결하지 않았어요.")

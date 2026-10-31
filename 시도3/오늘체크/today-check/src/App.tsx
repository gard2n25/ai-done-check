import { useCallback, useEffect, useMemo, useState } from 'react';
import './App.css';
import { Close } from './components/icons';
import { Collection } from './components/Collection';
import { Pet } from './components/Pet';
import { BannerAd, useInterstitial } from './lib/ads';
import { dateKey, formatKorean } from './lib/date';
import {
  SPECIES,
  costumeOf,
  daysToNext,
  MAX_STAGE,
  effectiveGrowth,
  missedDays,
  pickLook,
  speciesOf,
  stageLabel,
  stageOf,
} from './lib/pet';
import { logEvent, isAgreementSupported, requestAgreement, shareProgress, tapHaptic } from './lib/sdk';
import { EMPTY_STATE, computeStreak, loadState, newId, saveState, type Item, type State } from './lib/store';

type Screen = 'today' | 'manage' | 'done' | 'collection';

const MAX_ITEMS = 20;
const MAX_TITLE = 30;
const RANDOM = 'random';

function CheckMark() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M5 12.5 L10 17.5 L19 7" />
    </svg>
  );
}

function App() {
  const [state, setState] = useState<State>(EMPTY_STATE);
  const [loaded, setLoaded] = useState(false);
  const [screen, setScreen] = useState<Screen>('today');
  const [draft, setDraft] = useState('');
  const [draftSpecies, setDraftSpecies] = useState<string>(RANDOM);
  const [confirmId, setConfirmId] = useState<string | null>(null);
  const [agreementMsg, setAgreementMsg] = useState<string | null>(null);
  const [growMsg, setGrowMsg] = useState<string | null>(null);
  const [shareMsg, setShareMsg] = useState<string | null>(null);
  const interstitial = useInterstitial();

  const today = dateKey();

  useEffect(() => {
    loadState().then((s) => {
      setState(s);
      setLoaded(true);
    });
  }, []);

  useEffect(() => {
    if (loaded) void saveState(state);
  }, [state, loaded]);

  useEffect(() => {
    if (!growMsg) return;
    const timer = setTimeout(() => setGrowMsg(null), 6000);
    return () => clearTimeout(timer);
  }, [growMsg]);

  useEffect(() => {
    if (!confirmId) return;
    const timer = setTimeout(() => setConfirmId(null), 3000);
    return () => clearTimeout(timer);
  }, [confirmId]);

  // 화면 이동은 브라우저 히스토리에 쌓아서 뒤로가기(swipe-back)가 "오늘"로 돌아오게 한다.
  useEffect(() => {
    history.replaceState({ screen: 'today' }, '');
    const onPop = (e: PopStateEvent) => setScreen((e.state?.screen as Screen | undefined) ?? 'today');
    window.addEventListener('popstate', onPop);
    return () => window.removeEventListener('popstate', onPop);
  }, []);

  const go = useCallback((next: Screen) => {
    history.pushState({ screen: next }, '');
    setScreen(next);
  }, []);

  const back = useCallback(() => {
    if (history.state?.screen && history.state.screen !== 'today') history.back();
    else setScreen('today');
  }, []);

  const todayChecked = state.checks[today] ?? [];
  const doneCount = state.items.filter((i) => todayChecked.includes(i.id)).length;
  const allDone = state.items.length > 0 && doneCount === state.items.length;
  const streak = useMemo(() => computeStreak(state.checks, today), [state.checks, today]);
  const willShowAd = interstitial.ready && state.adShownOn !== today;
  const bestStreak = Math.max(state.bestStreak, streak);

  /** 쉬는 날이 있으면 단계가 내려간 상태로 보여 주고, 체크할 때 실제 값에 반영한다. */
  const petView = (item: Item) => {
    const missed = item.lastGrowthDay === today ? 0 : missedDays(item.lastGrowthDay, today);
    const growth = effectiveGrowth(item.growth, missed);
    const stage = stageOf(growth);
    return { stage, lost: stageOf(item.growth) - stage, remaining: daysToNext(growth), growth, costume: costumeOf(growth) };
  };

  const toggle = (id: string) => {
    const wasEmpty = todayChecked.length === 0;
    const has = todayChecked.includes(id);
    const nextToday = has ? todayChecked.filter((x) => x !== id) : [...todayChecked, id];
    const checks = { ...state.checks };
    if (nextToday.length) checks[today] = nextToday;
    else delete checks[today];

    let streak7Logged = state.streak7Logged;
    let items = state.items;
    let collection = state.collection;
    let costumes = state.costumes;
    if (!has) {
      tapHaptic();
      if (wasEmpty) logEvent('daily_check', { date: today });
      if (!streak7Logged && computeStreak(checks, today) >= 7) {
        logEvent('streak_7');
        streak7Logged = true;
      }
      // 그 항목의 동물은 그날 처음 체크할 때만 성장 일수가 1 오른다.
      const item = state.items.find((i) => i.id === id);
      if (item && item.lastGrowthDay !== today) {
        const view = petView(item);
        const growth = view.growth + 1;
        const after = stageOf(growth);
        items = state.items.map((i) =>
          i.id === id ? { ...i, growth, lastGrowthDay: today, bestStage: Math.max(i.bestStage, after) } : i,
        );
        if ((collection[item.species] ?? 0) < after) collection = { ...collection, [item.species]: after };
        const tier = costumeOf(growth);
        if (tier > (costumes[item.species] ?? 0)) {
          costumes = { ...costumes, [item.species]: tier };
          setGrowMsg(`'${item.title}' 동물이 코스튬을 얻었어요!`);
        }
        if (after > view.stage) {
          setGrowMsg(`'${item.title}' 동물이 ${stageLabel(after, speciesOf(item.species))}로 자랐어요!`);
        }
      }
    }
    setState({
      ...state,
      items,
      collection,
      costumes,
      checks,
      streak7Logged,
      bestStreak: Math.max(state.bestStreak, computeStreak(checks, today)),
    });
  };

  const addItem = (e: React.FormEvent) => {
    e.preventDefault();
    const title = draft.trim().slice(0, MAX_TITLE);
    if (!title || state.items.length >= MAX_ITEMS) return;
    const look = pickLook(state.items, draftSpecies === RANDOM ? undefined : draftSpecies);
    const item: Item = { id: newId(), title, ...look, growth: 0, lastGrowthDay: null, bestStage: 0 };
    const collection = item.species in state.collection ? state.collection : { ...state.collection, [item.species]: 0 };
    setState({ ...state, items: [...state.items, item], collection });
    setDraft('');
  };

  // 삭제는 두 번 눌러야 한다. 삭제하면 그 동물도 사라진다.
  const removeItem = (id: string) => {
    if (confirmId !== id) {
      setConfirmId(id);
      return;
    }
    setConfirmId(null);
    setState({ ...state, items: state.items.filter((i) => i.id !== id) });
  };

  const finishDay = () => {
    const toDone = () => go('done');
    if (willShowAd) {
      setState((s) => ({ ...s, adShownOn: today }));
      interstitial.show(toDone);
    } else {
      toDone();
    }
  };

  // 동의하거나 거절했을 때만 "물어봤다"로 기록한다. 오류로 설정하지 못한 경우는 다시 시도할 수 있게 둔다.
  const askAgreement = () => {
    requestAgreement((outcome) => {
      if (outcome === 'newAgreement' || outcome === 'alreadyAgreed') {
        logEvent('notif_agree', { result: outcome });
        setState((s) => ({ ...s, agreementAsked: true }));
        setAgreementMsg('알림을 받도록 설정했어요.');
      } else if (outcome === 'agreementRejected') {
        setState((s) => ({ ...s, agreementAsked: true }));
        setAgreementMsg('알림 없이도 모든 기능을 쓸 수 있어요.');
      } else {
        setAgreementMsg('지금은 알림을 설정할 수 없어요. 잠시 뒤에 다시 시도해 주세요.');
      }
    });
  };

  // 공유 문구에는 연속 일수와 키우는 동물 수를 담고, 다 자란 동물이 있으면 그 종류를 덧붙인다.
  const share = async () => {
    logEvent('share_tap');
    const adult = state.items.find((i) => petView(i).stage >= MAX_STAGE);
    const extra = adult ? `, 다 자란 ${speciesOf(adult.species).noun}도 있어요` : '';
    const ok = await shareProgress(`${streak}일째 매일 체크 중이에요. 키우는 동물 ${state.items.length}마리${extra}.`);
    setShareMsg(ok ? null : '공유하지 못했어요. 잠시 뒤에 다시 시도해 주세요.');
  };

  const dismissNotice = () => setState({ ...state, noticeSeen: true });

  if (!loaded) return <main className="app" aria-busy="true" />;

  if (screen === 'manage') {
    return (
      <main className="app">
        <h1 className="title">할 일 관리</h1>
        <form className="add-form" onSubmit={addItem}>
          <input
            className="add-input"
            value={draft}
            maxLength={MAX_TITLE}
            placeholder="매일 할 일을 적어 주세요"
            onChange={(e) => setDraft(e.target.value)}
            aria-label="새 할 일"
          />
          <button className="btn btn-primary" type="submit" disabled={!draft.trim() || state.items.length >= MAX_ITEMS}>
            추가
          </button>
        </form>
        {SPECIES.length > 1 && (
          <div className="species-picker" role="radiogroup" aria-label="동물 고르기">
            {[{ id: RANDOM, label: '랜덤으로 받기' }, ...SPECIES.map((s) => ({ id: s.id, label: s.noun }))].map((opt) => (
              <button
                key={opt.id}
                className={`chip${draftSpecies === opt.id ? ' is-on' : ''}`}
                type="button"
                role="radio"
                aria-checked={draftSpecies === opt.id}
                onClick={() => setDraftSpecies(opt.id)}
              >
                {opt.label}
              </button>
            ))}
          </div>
        )}
        <p className="hint">할 일마다 알이 하나씩 생겨요. 체크할수록 그 동물이 자라요.</p>
        {state.items.length >= MAX_ITEMS && <p className="hint">할 일은 최대 {MAX_ITEMS}개까지 넣을 수 있어요.</p>}
        <ul className="list">
          {state.items.map((item) => {
            const view = petView(item);
            return (
              <li className="row row-manage" key={item.id}>
                <Pet className="pet" stage={view.stage} costume={view.costume} species={item.species} size={44} />
                <span className="row-title">{item.title}</span>
                <button
                  className={`btn btn-text${confirmId === item.id ? ' is-danger' : ''}`}
                  type="button"
                  onClick={() => removeItem(item.id)}
                  aria-label={`${item.title} 삭제`}
                >
                  {confirmId === item.id ? '동물도 사라져요' : '삭제'}
                </button>
              </li>
            );
          })}
        </ul>
        {state.items.length === 0 && <p className="hint">아직 할 일이 없어요.</p>}
        {isAgreementSupported() && (
          <section className="card" aria-label="알림 설정">
            <h2 className="card-title">매일 체크리스트 알림</h2>
            <p className="subtle">매일 저녁 8시에 오늘 할 일을 확인하라고 알려드려요. 받지 않아도 모든 기능을 쓸 수 있어요.</p>
            <div className="card-actions">
              <button className="btn btn-secondary" type="button" onClick={askAgreement}>
                알림 받기
              </button>
            </div>
            {agreementMsg && <p className="hint" role="status">{agreementMsg}</p>}
          </section>
        )}
        <p className="hint storage-note">기록은 이 기기에만 저장돼요. 토스 앱을 지우거나 기기를 바꾸면 사라져요.</p>
        <button className="btn btn-secondary btn-block" type="button" onClick={back}>
          오늘로 돌아가기
        </button>
      </main>
    );
  }

  if (screen === 'collection') {
    return (
      <main className="app">
        <h1 className="title">동물 도감</h1>
        <Collection collection={state.collection} costumes={state.costumes} />
        <button className="btn btn-secondary btn-block" type="button" onClick={back}>
          오늘로 돌아가기
        </button>
      </main>
    );
  }

  if (screen === 'done') {
    const showAgreement = !state.agreementAsked && isAgreementSupported();
    return (
      <main className="app">
        <div className="done">
          <p className="done-streak">{streak}일째</p>
          <h1 className="title">오늘도 이어가고 있어요</h1>
          <p className="subtle">오늘 할 일 {state.items.length}개를 모두 마쳤어요.</p>
          {growMsg && <p className="badge" role="status">{growMsg}</p>}
          {streak >= 7 && <p className="badge">7일 연속 달성</p>}
          <ul className="pet-grid" aria-label="키우는 동물">
            {state.items.map((item) => (
              <li className="pet-cell" key={item.id}>
                <Pet className="pet pet-pop" stage={petView(item).stage} costume={petView(item).costume} species={item.species} size={72} />
                <span className="pet-cap">{item.title}</span>
              </li>
            ))}
          </ul>
          <p className="hint">최고 연속 {bestStreak}일</p>
          <button className="btn btn-secondary btn-block" type="button" onClick={share}>
            친구에게 공유하기
          </button>
          {shareMsg && <p className="hint" role="status">{shareMsg}</p>}
        </div>
        {showAgreement && (
          <section className="card" aria-label="알림 설정">
            <h2 className="card-title">매일 체크리스트 알림</h2>
            <p className="subtle">정해진 시간에 오늘 할 일을 확인하라고 알려드려요. 받지 않아도 모든 기능을 쓸 수 있어요.</p>
            <div className="card-actions">
              <button className="btn btn-primary" type="button" onClick={askAgreement}>
                알림 받기
              </button>
              <button className="btn btn-text" type="button" onClick={() => setState({ ...state, agreementAsked: true })}>
                나중에
              </button>
            </div>
          </section>
        )}
        {agreementMsg && <p className="hint" role="status">{agreementMsg}</p>}
        <button className="btn btn-secondary btn-block" type="button" onClick={back}>
          오늘로 돌아가기
        </button>
      </main>
    );
  }

  return (
    <main className="app">
      <header className="header">
        <p className="subtle">{formatKorean()}</p>
        <div className="header-row">
          <h1 className="title">오늘 할 일</h1>
          <span className="pill">연속 {streak}일</span>
        </div>
      </header>

      {growMsg && (
        <p className="badge badge-block" role="status">
          {growMsg}
        </p>
      )}

      {!state.noticeSeen && (
        <aside className="notice" role="note">
          <p>기록은 이 기기에만 저장돼요. 토스 앱을 지우거나 기기를 바꾸면 사라져요.</p>
          <button className="icon-btn" type="button" onClick={dismissNotice} aria-label="안내 닫기">
            <Close size={20} />
          </button>
        </aside>
      )}

      {state.items.length === 0 ? (
        <section className="empty">
          <p className="subtle">매일 반복하는 할 일을 넣으면 알이 하나씩 생기고, 체크할수록 자라요.</p>
          <button className="btn btn-primary btn-block" type="button" onClick={() => go('manage')}>
            첫 할 일 추가하기
          </button>
        </section>
      ) : (
        <>
          <p className="progress" aria-live="polite">
            {doneCount} / {state.items.length} 완료
          </p>
          <ul className="list">
            {state.items.map((item) => {
              const checked = todayChecked.includes(item.id);
              const view = petView(item);
              const sub =
                view.lost > 0 && !checked
                  ? '쉬어서 한 단계 내려갔어요'
                  : `${stageLabel(view.stage, speciesOf(item.species))} · ${
                      view.remaining === null ? '다 자랐어요' : `다음 단계까지 ${view.remaining}일`
                    }`;
              return (
                <li key={item.id}>
                  <button className={`row row-check${checked ? ' is-checked' : ''}`} type="button" role="checkbox" aria-checked={checked} onClick={() => toggle(item.id)}>
                    <span className="box" aria-hidden="true">{checked && <CheckMark />}</span>
                    <span className="row-text">
                      <span className="row-title">{item.title}</span>
                      <span className="row-sub">{sub}</span>
                    </span>
                    <Pet className="pet" stage={view.stage} costume={view.costume} species={item.species} size={52} />
                  </button>
                </li>
              );
            })}
          </ul>

          {allDone && (
            <button className="btn btn-primary btn-block finish" type="button" onClick={finishDay}>
              {willShowAd ? '마무리하고 광고 보기' : '마무리하기'}
            </button>
          )}

          <button className="btn btn-text manage-link" type="button" onClick={() => go('collection')}>
            동물 도감
          </button>
          <button className="btn btn-text manage-link" type="button" onClick={() => go('manage')}>
            할 일 관리
          </button>
        </>
      )}

      <BannerAd enabled={state.items.length > 0 && interstitial.settled} />
    </main>
  );
}

export default App;

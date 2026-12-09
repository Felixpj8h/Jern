import { useCallback, useEffect, useState, useRef } from 'react';
import { useDefaultAppearance, useDocumentTheme } from '../../shared/lib/theme';
import { Sidebar } from '../../app/Sidebar';
import { MobileNavigation } from '../../app/MobileNavigation';
import type { Page } from '../../app/types';
import { Dashboard } from '../dashboard/Dashboard';
import { History } from '../history/History';
import { ExerciseStats } from '../stats/ExerciseStats';
import { Routines } from '../routines/Routines';
import { Calendar } from '../calendar/Calendar';
import { WorkoutDetails } from '../calendar/WorkoutDetails';
import type { Dash } from '../dashboard/types';
import type { Folder } from '../routines/types';
import type { Workout } from '../workout/types';
import type { CalendarMonth } from '../calendar/types';
import { demoApi } from './api';
import './demo.css';
import { useBackAction } from '../../shared/lib/backNavigation';

type HistoryPage = { items: Workout[]; next_cursor: string | null; months: string[]; total_sessions: number; total_volume: number };

const refuseWrite = async () => { throw new Error('The demo is read only.'); };
const profile = { email: '', name: 'Felix', firstName: 'Felix' };
const monthKey = (year: number, month: number) => `${year}-${String(month).padStart(2, '0')}`;

export function DemoApp({ exit }: { exit: () => void }) {
  const [page, setPage] = useState<Page>('dashboard');
  const { dark, selectMode: setDark } = useDefaultAppearance();
  const [dashboardPage, setDashboardPage] = useState(0);
  // Back returns to the Dashboard before it leaves the demo.
  useBackAction(page !== 'dashboard' || dashboardPage !== 0, () => { setDashboardPage(0); setPage('dashboard'); }, 'page');
  const [dash, setDash] = useState<Dash | null>(null);
  const [folders, setFolders] = useState<Folder[]>([]);
  const [overviewHistory, setOverviewHistory] = useState<Workout[]>([]);
  // Stats use the 100 most recent workouts, the same window as the demo's exercise progress.
  const [statsHistory, setStatsHistory] = useState<Workout[] | null>(null);
  const [history, setHistory] = useState<Workout[]>([]);
  const [historyPage, setHistoryPage] = useState<HistoryPage | null>(null);
  const [historyFilters, setHistoryFilters] = useState({ q: '', month: 'all' });
  const [historyBusy, setHistoryBusy] = useState(false);
  const historyRequest = useRef(0);
  const fetchHistory = async (q: string, month: string, cursor?: string | null) => {
    const request = ++historyRequest.current;
    setHistoryBusy(true);
    setHistoryFilters({ q, month });
    const params = new URLSearchParams({ q });
    if (month !== 'all') params.set('month', month);
    if (cursor) params.set('cursor', cursor);
    try {
      const result = await demoApi<HistoryPage>('/workouts?' + params);
      if (request !== historyRequest.current) return;
      setHistory(current => {
        if (!cursor) return result.items;
        const existing = new Set(current.map(item => item.id));
        return [...current, ...result.items.filter(item => !existing.has(item.id))];
      });
      setHistoryPage(result);
    } catch (failure) { if (request === historyRequest.current) setError((failure as Error).message); }
    finally { if (request === historyRequest.current) setHistoryBusy(false); }
  };
  const [months, setMonths] = useState<Record<string, CalendarMonth>>({});
  const [workout, setWorkout] = useState<Workout>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);
  const now = new Date();
  const currentMonth = monthKey(now.getFullYear(), now.getMonth() + 1);
  const refresh = async () => { setRetry(value => value + 1); };
  const loadMonth = useCallback(async (year: number, month: number) => {
    try {
      const data = await demoApi<CalendarMonth>(`/calendar?year=${year}&month=${month}`);
      setMonths(current => ({ ...current, [monthKey(year, month)]: data }));
      return data;
    } catch (failure) {
      setError((failure as Error).message);
      return undefined;
    }
  }, []);

  useDocumentTheme(dark);
  useEffect(() => {
    const controller = new AbortController();
    const date = new Date();
    historyRequest.current += 1;
    setHistoryBusy(false);
    setHistoryFilters({ q: "", month: "all" });
    setLoading(true); setError(''); setWorkout(undefined); setStatsHistory(null);
    void Promise.all([
      demoApi<Dash>('/dashboard', { signal: controller.signal }),
      demoApi<Folder[]>('/folders', { signal: controller.signal }),
      demoApi<HistoryPage>('/workouts', { signal: controller.signal }),
      demoApi<CalendarMonth>(`/calendar?year=${date.getFullYear()}&month=${date.getMonth() + 1}`, { signal: controller.signal }),
    ]).then(([summary, groups, workouts, calendar]) => {
      if (controller.signal.aborted) return;
      setDash(summary);
      setFolders(groups); setOverviewHistory(workouts.items); setHistory(workouts.items); setHistoryPage(workouts);
      setMonths({ [monthKey(date.getFullYear(), date.getMonth() + 1)]: calendar });
    }).catch(failure => {
      if (!controller.signal.aborted) { setError((failure as Error).message); setDash(null); setFolders([]); setHistory([]); setMonths({}); }
    }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => { controller.abort(); historyRequest.current += 1; };
  }, [retry]);

  useEffect(() => {
    if (page !== 'stats' || loading || statsHistory) return;
    const controller = new AbortController();
    demoApi<HistoryPage>('/workouts?limit=100', { signal: controller.signal })
      .then(result => setStatsHistory(result.items))
      .catch(failure => { if (!controller.signal.aborted) setError((failure as Error).message); });
    return () => controller.abort();
  }, [page, loading, statsHistory]);

  const navigate = (next: Page) => { if (next === 'workout' || next === 'coach' || next === 'settings') return; setWorkout(undefined); setPage(next); };
  return <div className={`app demo-app ${dark ? 'dark' : ''}`}>
    <Sidebar readOnly page={page} setPage={navigate} dark={dark} setDark={setDark} user={profile} exitDemo={exit} footerContent={<div className="demo-tools"><p>Exercise progress covers the most recent 100 completed workouts.</p><button type="button" onClick={() => { void refresh(); }}>Refresh demo</button></div>}/>
    <main className="workspace">
      {error ? <div className="error" role="alert">{error} <button onClick={() => setRetry(value => value + 1)}>Retry demo</button></div> : loading ? <p role="status">Loading live training data…</p> : <>
        {page === 'dashboard' && <Dashboard readOnly dash={dash} history={overviewHistory} historyLoaded calendar={months[currentMonth]} firstName="Felix" log={() => undefined} saveWeight={refuseWrite} openCalendar={() => navigate('calendar')} targetPage={dashboardPage} onPageChange={setDashboardPage}/>}
        {page === 'routines' && <Routines readOnly folders={folders} refresh={refresh} start={() => undefined} note={() => undefined}/>}
        {page === 'calendar' && <Calendar readOnly folders={folders} history={overviewHistory} months={months} loadMonth={loadMonth} onWorkoutSaved={refuseWrite} start={refuseWrite} repeatWorkout={refuseWrite}/>}
        {page === 'stats' && <ExerciseStats readOnly history={statsHistory ?? []} historyLoaded={statsHistory !== null}/>}
        {page === 'history' && <History readOnly data={history} pagination={{ q: historyFilters.q, month: historyFilters.month, months: historyPage?.months ?? [], total: historyPage?.total_sessions ?? 0, volume: historyPage?.total_volume ?? 0, busy: historyBusy, more: Boolean(historyPage?.next_cursor), filter: (q, month) => { void fetchHistory(q, month); }, loadMore: () => { void fetchHistory(historyFilters.q, historyFilters.month, historyPage?.next_cursor); } }} edit={() => undefined} refresh={refresh} repeat={refuseWrite} note={() => undefined}/>}
      </>}
    </main>
    <MobileNavigation readOnly exitDemo={exit} page={page} setPage={navigate} dashboardPage={dashboardPage} setDashboardPage={setDashboardPage} dark={dark} setDark={setDark} logWorkout={() => undefined}/>
    {!error && !loading && workout && <WorkoutDetails readOnly workout={workout} close={() => setWorkout(undefined)}/>}
  </div>;
}

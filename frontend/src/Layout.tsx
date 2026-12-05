import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { NavLink, useNavigate } from 'react-router-dom'
import { authApi, remindersApi, type AuthStatus, type ReminderSource } from './api'
import { useI18n } from './i18n'
import { notify, subscribe, type Note } from './notify'

interface AuthCtxValue {
  auth: AuthStatus | null
  canEdit: boolean
  refresh: () => void
}

const AuthCtx = createContext<AuthCtxValue>({ auth: null, canEdit: false, refresh: () => {} })
export const useAuth = () => useContext(AuthCtx)

export function useIsMobile(): boolean {
  const [mobile, setMobile] = useState(() => window.matchMedia('(max-width: 768px)').matches)
  useEffect(() => {
    const mq = window.matchMedia('(max-width: 768px)')
    const fn = () => setMobile(mq.matches)
    mq.addEventListener('change', fn)
    return () => mq.removeEventListener('change', fn)
  }, [])
  return mobile
}

const REMINDER_ROUTES: Record<ReminderSource, string> = {
  maintenance: '/maintenance',
  fault: '/faults',
  insurance: '/insurance',
  inspection: '/inspection',
}
const NOTIFY_KEY = 'mg_notified_ids'
const DESKTOP_KEY = 'mg_desktop_notify'

function loadNotified(): Set<string> {
  try { return new Set(JSON.parse(localStorage.getItem(NOTIFY_KEY) ?? '[]')) }
  catch { return new Set() }
}

function ReminderPoller({ onUnread }: { onUnread: (n: number) => void }) {
  const navigate = useNavigate()
  const { t } = useI18n()
  useEffect(() => {
    let stopped = false
    const tick = async () => {
      if (document.hidden) return
      try {
        const list = await remindersApi.list()
        if (stopped) return
        const open = list.filter((r) => r.status === 'unread')
        onUnread(open.length)
        const notified = loadNotified()
        const fresh = open.filter((r) => r.snooze_until == null && !notified.has(r.id))
        if (fresh.length > 0 && localStorage.getItem(DESKTOP_KEY) === '1' &&
            typeof Notification !== 'undefined' && Notification.permission === 'granted') {
          for (const r of fresh) {
            const n = new Notification(t('reminders.title'), { body: r.item_label, tag: r.id })
            n.onclick = () => { window.focus(); navigate(REMINDER_ROUTES[r.source_type]) }
          }
        }
        for (const r of fresh) notified.add(r.id)
        const openIds = new Set(list.map((r) => r.id))
        localStorage.setItem(NOTIFY_KEY, JSON.stringify([...notified].filter((id) => openIds.has(id))))
      } catch { /* 下一轮轮询重试 */ }
    }
    tick()
    const timer = window.setInterval(tick, 60000)
    const onVis = () => { if (!document.hidden) tick() }
    document.addEventListener('visibilitychange', onVis)
    return () => {
      stopped = true
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', onVis)
    }
  }, [navigate, onUnread, t])
  return null
}

function Notifier() {
  const [notes, setNotes] = useState<Note[]>([])
  useEffect(() => subscribe(setNotes), [])
  return <div className="notifier">{notes.map((n) =>
    <div key={n.id} className={`note ${n.kind}`}>{n.text}</div>)}</div>
}

function AuthPanel({ auth, refresh }: { auth: AuthStatus; refresh: () => void }) {
  const { t } = useI18n()
  const [open, setOpen] = useState(false)
  const [pw, setPw] = useState('')
  const [err, setErr] = useState('')

  if (!auth.password_set || !auth.authenticated) {
    return <div className="auth-panel">
      {!open ? (
        <button className="edit-only" onClick={() => setOpen(true)}>
          {auth.password_set ? t('auth.login') : t('auth.setup')}
        </button>
      ) : (
        <form className="auth-form" onSubmit={async (e) => {
          e.preventDefault()
          setErr('')
          try {
            if (auth.password_set) await authApi.login(pw)
            else await authApi.setup(pw)
            notify('ok', t('notify.saved'))
            setOpen(false); setPw(''); refresh()
          } catch (code: any) {
            setErr(code?.code === 'wrong_password' ? t('auth.wrongPassword') : t('error.unknown'))
          }
        }}>
          <span className="hint">{auth.password_set ? t('auth.password') : t('auth.setupHint')}</span>
          <input type="password" value={pw} onChange={(e) => setPw(e.target.value)} autoFocus />
          <button className="primary" type="submit" disabled={pw.length < 6}>{t('auth.submit')}</button>
          {err && <span className="error">{err}</span>}
        </form>
      )}
    </div>
  }
  return <button onClick={async () => { await authApi.logout(); refresh() }}>{t('auth.logout')}</button>
}

export default function Layout({ children }: { children: ReactNode }) {
  const { lang, setLang, t } = useI18n()
  const [auth, setAuth] = useState<AuthStatus | null>(null)
  const [unread, setUnread] = useState(0)
  const onUnread = useCallback((n: number) => setUnread(n), [])
  const refresh = useCallback(() => {
    authApi.status().then(setAuth).catch(() => setAuth(null))
  }, [])
  useEffect(refresh, [refresh])

  const canEdit = !!auth && (!auth.password_set || auth.authenticated)
  const navGroups = [
    { key: 'core', label: lang === 'zh' ? '工作台' : 'WORKSPACE', items: [
      ['/', 'nav.home', '⌂', true],
      ['/vehicles', 'nav.vehicles', '▣'],
      ['/reminders', 'nav.reminders', '◷'],
      ['/finance', 'nav.finance', '¥'],
    ] as const },
    { key: 'vehicle', label: lang === 'zh' ? '车辆管理' : 'VEHICLE CARE', items: [
      ['/odometer', 'nav.odometer', '◉'],
      ['/maintenance', 'nav.maintenance', '⚒'],
      ['/faults', 'nav.faults', '!'],
      ['/repairs', 'nav.repairs', '⌁'],
      ['/components', 'nav.components', '▤'],
      ['/energy', 'nav.energy', 'ϟ'],
    ] as const },
    { key: 'records', label: lang === 'zh' ? '档案与工具' : 'RECORDS & TOOLS', items: [
      ['/insurance', 'nav.insurance', '◇'],
      ['/inspection', 'nav.inspection', '✓'],
      ['/accidents', 'nav.accidents', '△'],
      ['/disposal', 'nav.disposal', '↗'],
      ['/ai', 'nav.ai', '✳'],
      ['/attachments', 'nav.attachments', '▧'],
      ['/settings', 'nav.settings', '⚙'],
    ] as const },
  ]

  return (
    <AuthCtx.Provider value={{ auth, canEdit, refresh }}>
      <div className="shell">
        <aside className="sidebar">
          <NavLink to="/" end className="brand-link" aria-label="My Garage home">
            <span className="brand-mark">MG</span>
            <span className="brand-copy"><strong>My Garage</strong><small>VEHICLE LIFE MANAGER</small></span>
          </NavLink>
          <div className="sidebar-rule" />
          <nav className="primary-nav">
            {navGroups.map((group) => (
              <section className="nav-group" key={group.key}>
                <div className="nav-group-label">{group.label}</div>
                {group.items.map(([path, key, icon]) => (
                  <NavLink to={path} end={path === '/'} key={path} className="nav-link">
                    <span className="nav-icon" aria-hidden="true">{icon}</span>
                    <span className="nav-label">{t(key)}</span>
                    {path === '/reminders' && unread > 0 &&
                      <span className="nav-count">{unread}</span>}
                  </NavLink>
                ))}
              </section>
            ))}
          </nav>
          <div className="sidebar-bottom">
            <div className="language-label">{lang === 'zh' ? '界面语言' : 'LANGUAGE'}</div>
            <div className="lang-switch">
              <button className={lang === 'zh' ? 'active' : ''} onClick={() => setLang('zh')}>中文</button>
              <button className={lang === 'en' ? 'active' : ''} onClick={() => setLang('en')}>EN</button>
            </div>
            <span className="sidebar-version">LOCAL · PRIVATE · YOURS</span>
          </div>
        </aside>
        <div className="main">
          <header className="topbar">
            <div className="topbar-context">
              <span className="local-indicator" />
              <span>{lang === 'zh' ? '本地数据' : 'LOCAL DATA'}</span>
            </div>
            {auth && <AuthPanel auth={auth} refresh={refresh} />}
          </header>
          <main className="content">{children}</main>
        </div>
      </div>
      <ReminderPoller onUnread={onUnread} />
      <Notifier />
    </AuthCtx.Provider>
  )
}

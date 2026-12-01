import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { NavLink, useNavigate } from 'react-router-dom'
import { authApi, remindersApi, type AuthStatus, type ReminderSource } from './api'
import { useI18n } from './i18n'
import { notify, subscribe, type Note } from './notify'

interface AuthCtxValue {
  auth: AuthStatus | null
  /** 后端同步的编辑判定：未设密码（本机默认）或已认证 */
  canEdit: boolean
  refresh: () => void
}

const AuthCtx = createContext<AuthCtxValue>({ auth: null, canEdit: false, refresh: () => {} })
export const useAuth = () => useContext(AuthCtx)

/** 移动端判定（与 CSS 768px 断点一致）：手机端只读，不渲染编辑入口。 */
export function useIsMobile(): boolean {
  const [mobile, setMobile] = useState(
    () => window.matchMedia('(max-width: 768px)').matches,
  )
  useEffect(() => {
    const mq = window.matchMedia('(max-width: 768px)')
    const fn = () => setMobile(mq.matches)
    mq.addEventListener('change', fn)
    return () => mq.removeEventListener('change', fn)
  }, [])
  return mobile
}

/** 提醒轮询（spec 十七章，裁决：本地轮询、不依赖外部服务）。
 * 60s 低频、页面隐藏时跳过；桌面通知开关在设置页（未授权不弹，无假按钮）。
 * 同提醒不重弹：已通知 id 存 localStorage。 */
const REMINDER_ROUTES: Record<ReminderSource, string> = {
  maintenance: '/maintenance',
  fault: '/faults',
  insurance: '/insurance',
  inspection: '/inspection',
}
const NOTIFY_KEY = 'mg_notified_ids'
const DESKTOP_KEY = 'mg_desktop_notify'

function loadNotified(): Set<string> {
  try {
    return new Set(JSON.parse(localStorage.getItem(NOTIFY_KEY) ?? '[]'))
  } catch {
    return new Set()
  }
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
        const fresh = open.filter((r) =>
          r.snooze_until == null && !notified.has(r.id))
        if (fresh.length > 0 &&
            localStorage.getItem(DESKTOP_KEY) === '1' &&
            typeof Notification !== 'undefined' &&
            Notification.permission === 'granted') {
          for (const r of fresh) {
            const n = new Notification(t('reminders.title'), {
              body: r.item_label,
              tag: r.id,
            })
            n.onclick = () => {
              window.focus()
              navigate(REMINDER_ROUTES[r.source_type])
            }
          }
        }
        for (const r of fresh) notified.add(r.id)
        // 只保留当前打开集合的 id，防无限增长
        const openIds = new Set(list.map((r) => r.id))
        localStorage.setItem(NOTIFY_KEY,
          JSON.stringify([...notified].filter((id) => openIds.has(id))))
      } catch {
        // 轮询失败静默：下轮再试
      }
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
  return (
    <div className="notifier">
      {notes.map((n) => <div key={n.id} className={`note ${n.kind}`}>{n.text}</div>)}
    </div>
  )
}

function AuthPanel({ auth, refresh }: { auth: AuthStatus; refresh: () => void }) {
  const { t } = useI18n()
  const [open, setOpen] = useState(false)
  const [pw, setPw] = useState('')
  const [err, setErr] = useState('')

  if (!auth.password_set || !auth.authenticated) {
    return (
      <div className="auth-panel">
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
              setOpen(false); setPw('')
              refresh()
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
    )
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

  return (
    <AuthCtx.Provider value={{ auth, canEdit, refresh }}>
      <div className="shell">
        <aside className="sidebar">
          <div className="brand">{t('common.appName')}</div>
          <nav>
            <NavLink to="/" end>{t('nav.home')}</NavLink>
            <NavLink to="/reminders">{t('nav.reminders')}
              {unread > 0 && <span className="badge count">{unread}</span>}
            </NavLink>
            <NavLink to="/vehicles">{t('nav.vehicles')}</NavLink>
            <NavLink to="/odometer">{t('nav.odometer')}</NavLink>
            <NavLink to="/maintenance">{t('nav.maintenance')}</NavLink>
            <NavLink to="/faults">{t('nav.faults')}</NavLink>
            <NavLink to="/repairs">{t('nav.repairs')}</NavLink>
            <NavLink to="/components">{t('nav.components')}</NavLink>
            <NavLink to="/energy">{t('nav.energy')}</NavLink>
            <NavLink to="/insurance">{t('nav.insurance')}</NavLink>
            <NavLink to="/inspection">{t('nav.inspection')}</NavLink>
            <NavLink to="/accidents">{t('nav.accidents')}</NavLink>
            <NavLink to="/disposal">{t('nav.disposal')}</NavLink>
            <NavLink to="/ai">{t('nav.ai')}</NavLink>
            <NavLink to="/finance">{t('nav.finance')}</NavLink>
            <NavLink to="/attachments">{t('nav.attachments')}</NavLink>
            <NavLink to="/settings">{t('nav.settings')}</NavLink>
          </nav>
        </aside>
        <div className="main">
          <header className="topbar">
            {auth && <AuthPanel auth={auth} refresh={refresh} />}
            <div className="lang-switch">
              <button className={lang === 'zh' ? 'active' : ''} onClick={() => setLang('zh')}>中文</button>
              <button className={lang === 'en' ? 'active' : ''} onClick={() => setLang('en')}>EN</button>
            </div>
          </header>
          <main className="content">{children}</main>
        </div>
      </div>
      <ReminderPoller onUnread={onUnread} />
      <Notifier />
    </AuthCtx.Provider>
  )
}

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react'
import { NavLink } from 'react-router-dom'
import { authApi, type AuthStatus } from './api'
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
      <Notifier />
    </AuthCtx.Provider>
  )
}

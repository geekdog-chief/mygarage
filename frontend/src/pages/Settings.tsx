import { useEffect, useState } from 'react'
import { systemApi, type SystemInfo } from '../api'
import { useI18n } from '../i18n'
import { useAuth } from '../Layout'
import { notify } from '../notify'

const DESKTOP_KEY = 'mg_desktop_notify'

interface BackupItem {
  filename: string
  kind: string
  created_at: string | null
  size: number
  counts: Record<string, number> | null
}

interface BackupStatus {
  backups: BackupItem[]
  last_error: string | null
  auto: { last_run: number | null; debounce: number }
}

export default function Settings() {
  const { lang, setLang, t } = useI18n()
  const { canEdit } = useAuth()
  const [info, setInfo] = useState<SystemInfo | null>(null)
  const [error, setError] = useState('')
  const [notifyOn, setNotifyOn] = useState(
    () => localStorage.getItem(DESKTOP_KEY) === '1')
  const [permState, setPermState] = useState<string>(
    () => typeof Notification === 'undefined' ? 'unsupported' : Notification.permission)
  const [backups, setBackups] = useState<BackupStatus | null>(null)
  const [busy, setBusy] = useState(false)
  const supported = typeof Notification !== 'undefined'

  const refreshBackups = () =>
    fetch('/api/backups').then((r) => r.json()).then(setBackups).catch(() => {})

  useEffect(() => {
    systemApi.info().then(setInfo).catch(() => setError(t('error.network')))
    refreshBackups()
  }, [])  // eslint-disable-line react-hooks/exhaustive-deps

  const toggleNotify = async () => {
    if (notifyOn) {
      localStorage.setItem(DESKTOP_KEY, '0')
      setNotifyOn(false)
      return
    }
    if (!supported) return
    const p = await Notification.requestPermission()
    setPermState(p)
    if (p === 'granted') {
      localStorage.setItem(DESKTOP_KEY, '1')
      setNotifyOn(true)
    }
  }

  const doBackup = async () => {
    setBusy(true)
    try {
      const r = await fetch('/api/backups', { method: 'POST' })
      if (!r.ok) throw new Error('backup')
      notify('ok', t('settings.backupCreated'))
      refreshBackups()
    } catch {
      notify('err', t('error.unknown'))
    } finally {
      setBusy(false)
    }
  }

  const doRestore = async (filename: string) => {
    if (!window.confirm(t('settings.backupRestoreConfirm'))) return
    setBusy(true)
    try {
      const r = await fetch('/api/backups/restore', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ filename }),
      })
      if (!r.ok) throw new Error('restore')
      notify('ok', t('settings.restoreDone'))
      refreshBackups()
    } catch {
      notify('err', t('error.unknown'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div>
      <h1>{t('settings.title')}</h1>
      <div className="card">
        <label>{t('settings.language')}
          <select value={lang} onChange={(e) => setLang(e.target.value)}>
            <option value="zh">简体中文</option>
            <option value="en">English</option>
          </select>
        </label>
      </div>
      <div className="card">
        <h2>{t('settings.notify')}</h2>
        <p className="muted">{t('settings.notifyHint')}</p>
        {supported ? (
          <label className="switch-row">
            <input type="checkbox" checked={notifyOn} onChange={toggleNotify} />
            <span>{notifyOn ? t('settings.notifyOn') : t('settings.notifyOff')}</span>
          </label>
        ) : (
          <p className="muted">{t('settings.notifyUnsupported')}</p>
        )}
        {supported && permState === 'denied' && (
          <p className="error">{t('settings.notifyDenied')}</p>
        )}
      </div>
      <div className="card">
        <h2>{t('settings.backup')}</h2>
        <p className="muted">{t('settings.backupAutoHint')}</p>
        {backups?.last_error && (
          <p className="error">{t('settings.backupLastError')}: {backups.last_error}</p>
        )}
        {canEdit && (
          <button className="primary" disabled={busy} onClick={doBackup}>
            {t('settings.backupNow')}
          </button>
        )}
        <h3>{t('settings.backupList')}</h3>
        {!backups || backups.backups.length === 0 ? (
          <p className="muted">{t('settings.backupEmpty')}</p>
        ) : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>{t('settings.backupFile')}</th>
                  <th>{t('settings.backupKind')}</th>
                  <th>{t('settings.backupTime')}</th>
                  <th>{t('settings.backupSize')}</th>
                  {canEdit && <th>{t('common.actions')}</th>}
                </tr>
              </thead>
              <tbody>
                {backups.backups.map((b) => (
                  <tr key={b.filename}>
                    <td>{b.filename}</td>
                    <td><span className="badge">{t(`settings.backupKind.${b.kind}`)}</span></td>
                    <td>{b.created_at ?? '—'}</td>
                    <td>{(b.size / 1024 / 1024).toFixed(1)} MB</td>
                    {canEdit && (
                      <td>
                        <button disabled={busy} onClick={() => doRestore(b.filename)}>
                          {t('settings.backupRestore')}
                        </button>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
      <div className="card">
        {error && <p className="error">{error}</p>}
        <h2>{t('settings.about')}</h2>
        {info && (
          <table className="kv">
            <tbody>
              <tr><th>{t('settings.version')}</th><td>{info.version}</td></tr>
              <tr><th>{t('settings.dataDir')}</th><td>{info.data_dir}</td></tr>
              <tr><th>{t('settings.dbFile')}</th><td>{info.db_file}</td></tr>
              <tr><th>{t('settings.frontend')}</th><td>{info.frontend === 'bundled' ? t('settings.modeBundled') : t('settings.modeDev')}</td></tr>
            </tbody>
          </table>
        )}
      </div>
    </div>
  )
}

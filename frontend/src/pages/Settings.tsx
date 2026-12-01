import { useEffect, useState } from 'react'
import { systemApi, type SystemInfo } from '../api'
import { useI18n } from '../i18n'

const DESKTOP_KEY = 'mg_desktop_notify'

export default function Settings() {
  const { lang, setLang, t } = useI18n()
  const [info, setInfo] = useState<SystemInfo | null>(null)
  const [error, setError] = useState('')
  const [notifyOn, setNotifyOn] = useState(
    () => localStorage.getItem(DESKTOP_KEY) === '1')
  const [permState, setPermState] = useState<string>(
    () => typeof Notification === 'undefined' ? 'unsupported' : Notification.permission)
  const supported = typeof Notification !== 'undefined'

  useEffect(() => {
    systemApi.info().then(setInfo).catch(() => setError(t('error.network')))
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

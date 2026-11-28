import { useEffect, useState } from 'react'
import { systemApi, type SystemInfo } from '../api'
import { useI18n } from '../i18n'

export default function Settings() {
  const { lang, setLang, t } = useI18n()
  const [info, setInfo] = useState<SystemInfo | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    systemApi.info().then(setInfo).catch(() => setError(t('error.network')))
  }, [])  // eslint-disable-line react-hooks/exhaustive-deps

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

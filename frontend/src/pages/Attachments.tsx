import { useCallback, useEffect, useState } from 'react'
import { ApiError, attachmentApi, readFileAsBase64, type Attachment } from '../api'
import { useI18n } from '../i18n'
import { useAuth } from '../Layout'
import { notify } from '../notify'

function fmtSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

function errText(e: unknown, t: (k: string) => string): string {
  if (e instanceof ApiError) {
    const k = t(`error.${e.code}`)
    return k !== `error.${e.code}` ? k : e.code
  }
  return t('error.network')
}

interface UploadItem { name: string; status: 'pending' | 'ok' | 'failed'; message?: string }

export default function Attachments() {
  const { t } = useI18n()
  const { canEdit } = useAuth()
  const [items, setItems] = useState<Attachment[]>([])
  const [loadError, setLoadError] = useState('')
  const [category, setCategory] = useState('invoices')
  const [queue, setQueue] = useState<UploadItem[]>([])
  const [uploading, setUploading] = useState(false)

  const load = useCallback(() => {
    attachmentApi.list().then((list) => { setItems(list); setLoadError('') })
      .catch(() => setLoadError(t('error.network')))
  }, [t])
  useEffect(load, [load])

  const onFiles = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files || [])
    e.target.value = ''
    if (!files.length) return
    const initial: UploadItem[] = files.map((f) => ({ name: f.name, status: 'pending' }))
    setQueue(initial)
    setUploading(true)
    // 串行上传：单张失败不影响后续
    for (let i = 0; i < files.length; i++) {
      const file = files[i]
      try {
        const b64 = await readFileAsBase64(file)
        await attachmentApi.upload(file.name, category, file.type || null, b64)
        setQueue((q) => q.map((it, j) => (j === i ? { ...it, status: 'ok' } : it)))
      } catch (err) {
        const msg = errText(err, t)
        setQueue((q) => q.map((it, j) => (j === i ? { ...it, status: 'failed', message: msg } : it)))
      }
    }
    setUploading(false)
    load()
  }

  const doDelete = async (id: string, name: string) => {
    if (!window.confirm(`${t('common.delete')}: ${name}?`)) return
    try {
      await attachmentApi.remove(id)
      notify('ok', t('notify.deleted'))
      load()
    } catch (e) {
      notify('err', errText(e, t))
    }
  }

  return (
    <div>
      <h1>{t('attachments.title')}</h1>

      {canEdit && (
        <div className="card edit-only">
          <h2>{t('attachments.uploadNew')}</h2>
          <p className="muted">{t('attachments.uploadHint')}</p>
          <div className="upload-row">
            <select value={category} onChange={(e) => setCategory(e.target.value)}>
              {['vehicles', 'invoices', 'maintenance', 'repairs', 'insurance', 'inspection', 'miscellaneous'].map((c) => (
                <option key={c} value={c}>{t(`cat.${c}`)}</option>
              ))}
            </select>
            <label className="btn">
              {t('common.chooseFile')}
              <input type="file" multiple hidden disabled={uploading} onChange={onFiles} />
            </label>
          </div>
          {queue.map((q, i) => (
            <div key={i} className="row-line">
              <span>{q.name}</span>
              {q.status === 'pending' && <span className="muted">{t('common.loading')}</span>}
              {q.status === 'ok' && <span className="ok">✓ {t('attachments.uploadedOk')}</span>}
              {q.status === 'failed' && <span className="error">✗ {q.message}</span>}
            </div>
          ))}
        </div>
      )}

      <div className="card">
        {loadError ? <p className="error">{loadError}</p> : items.length === 0 ? (
          <p className="muted">{t('common.empty')}</p>
        ) : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>{t('attachments.filename')}</th><th>{t('attachments.category')}</th>
                  <th>{t('attachments.size')}</th><th>{t('attachments.mime')}</th>
                  <th>{t('common.createdAt')}</th><th>{t('common.actions')}</th>
                </tr>
              </thead>
              <tbody>
                {items.map((a) => (
                  <tr key={a.id}>
                    <td><a href={attachmentApi.fileUrl(a.id)}>{a.original_name}</a></td>
                    <td>{t(`cat.${a.category}`)}</td>
                    <td>{fmtSize(a.size_bytes)}</td>
                    <td>{a.mime_type ?? '—'}</td>
                    <td>{a.created_at}</td>
                    <td>
                      {a.mime_type?.startsWith('image/') && (
                        <a href={attachmentApi.previewUrl(a.id)} target="_blank" rel="noreferrer">{t('attachments.preview')}</a>
                      )}{' '}
                      <a href={attachmentApi.fileUrl(a.id)} download>{t('common.download')}</a>{' '}
                      {canEdit && (
                        <button className="danger edit-only" onClick={() => doDelete(a.id, a.original_name)}>{t('common.delete')}</button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}

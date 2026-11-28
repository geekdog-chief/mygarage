import { createContext, useContext, useState, type ReactNode } from 'react'
import zh from './locales/zh.json'
import en from './locales/en.json'

const DICTS: Record<string, Record<string, string>> = { zh, en }

interface I18n {
  lang: string
  setLang: (l: string) => void
  t: (key: string) => string
}

const Ctx = createContext<I18n>({ lang: 'zh', setLang: () => {}, t: (k) => k })

export function I18nProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<string>(localStorage.getItem('mygarage_lang') || 'zh')
  const setLang = (l: string) => {
    setLangState(l)
    localStorage.setItem('mygarage_lang', l)
    // 同步到服务端设置（失败不影响本地切换）
    fetch('/api/settings', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ language: l }),
    }).catch(() => {})
  }
  const t = (key: string) => DICTS[lang]?.[key] ?? DICTS.en[key] ?? key
  return <Ctx.Provider value={{ lang, setLang, t }}>{children}</Ctx.Provider>
}

export const useI18n = () => useContext(Ctx)

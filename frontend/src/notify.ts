// 轻量提示：成功/失败横幅，4 秒自动消失。不引入 UI 框架。
export type NoteKind = 'ok' | 'err'
export interface Note { id: number; kind: NoteKind; text: string }

type Listener = (notes: Note[]) => void

let notes: Note[] = []
let seq = 0
const listeners = new Set<Listener>()

function emit() {
  listeners.forEach((l) => l([...notes]))
}

export function notify(kind: NoteKind, text: string) {
  const id = ++seq
  notes = [...notes, { id, kind, text }]
  emit()
  setTimeout(() => {
    notes = notes.filter((n) => n.id !== id)
    emit()
  }, 4000)
}

export function subscribe(l: Listener): () => void {
  listeners.add(l)
  l([...notes])
  return () => listeners.delete(l)
}

export type SpeechRecognitionEventLike = Event & { results: { length: number; [index: number]: { [index: number]: { transcript: string } } }; resultIndex: number }
export type SpeechRecognitionLike = { lang: string; interimResults: boolean; continuous: boolean; start: () => void; stop: () => void; abort: () => void; onstart: (() => void) | null; onend: (() => void) | null; onerror: ((event: { error: string }) => void) | null; onresult: ((event: SpeechRecognitionEventLike) => void) | null }
type SpeechRecognitionConstructor = new () => SpeechRecognitionLike
type SpeechWindow = Window & { SpeechRecognition?: SpeechRecognitionConstructor; webkitSpeechRecognition?: SpeechRecognitionConstructor }

export function getRecognition(): SpeechRecognitionLike | null {
  const speechWindow = window as SpeechWindow
  const Recognition = speechWindow.SpeechRecognition || speechWindow.webkitSpeechRecognition
  return Recognition ? new Recognition() : null
}

export function speakPolish(text: string, voices: SpeechSynthesisVoice[], options: { voiceName?: string; rate?: number; volume?: number }, callbacks: { onStart: () => void; onEnd: () => void; onError: () => void }) {
  if (!window.speechSynthesis || !text.trim()) return false
  window.speechSynthesis.cancel()
  const utterance = new SpeechSynthesisUtterance(text)
  utterance.lang = 'pl-PL'
  utterance.rate = options.rate ?? 1
  utterance.volume = options.volume ?? 1
  const polish = voices.filter(voice => voice.lang.toLowerCase().startsWith('pl'))
  const selected = polish.find(voice => voice.name === options.voiceName) || polish[0] || voices.find(voice => voice.default)
  if (selected) utterance.voice = selected
  utterance.onstart = callbacks.onStart
  utterance.onend = callbacks.onEnd
  utterance.onerror = callbacks.onError
  window.speechSynthesis.speak(utterance)
  return true
}

export function stopSpeech() { window.speechSynthesis?.cancel() }

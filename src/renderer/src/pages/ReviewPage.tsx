import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactElement,
  type ReactNode
} from 'react'
import { Link } from 'react-router-dom'
import {
  AlertCircle,
  BookOpen,
  Check,
  Loader2,
  Pause,
  Play,
  RefreshCw,
  Sparkles,
  Volume2,
  X
} from 'lucide-react'
import { api, mediaUrl } from '../api'
import Modal from '../components/Modal'
import { useToast } from '../components/Toast'
import WordPanel from '../components/WordPanel'
import type { DictionaryEntry, ReviewCard, ReviewSummary } from '../types'
import { errorMessage, speakWord, stripWord } from '../utils'

const STATE_LABELS: Record<string, string> = {
  new: '新词',
  learning: '学习中',
  review: '复习',
  relearning: '重学'
}

const RATING_OPTIONS = [
  { rating: 1, label: '再来一次', className: 'again', hint: '忘了' },
  { rating: 2, label: '有点难', className: 'hard', hint: '勉强想起' },
  { rating: 3, label: '记得', className: 'good', hint: '想起来了' },
  { rating: 4, label: '很简单', className: 'easy', hint: '毫不费力' }
]

function maskWord(text: string, word: string): string {
  const escaped = word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  try {
    return text.replace(
      new RegExp(`(?<![A-Za-z])${escaped}(?![A-Za-z])`, 'gi'),
      '_____'
    )
  } catch {
    return text
  }
}

function highlightWord(text: string, word: string): ReactNode {
  const escaped = word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  try {
    const parts = text.split(new RegExp(`(?<![A-Za-z])(${escaped})(?![A-Za-z])`, 'i'))
    return parts.map((part, index) =>
      index % 2 === 1 ? <mark key={index}>{part}</mark> : <span key={index}>{part}</span>
    )
  } catch {
    return text
  }
}

/** English definitions are clickable: every word can be looked up and saved. */
function renderDefinition(
  text: string,
  onWord: (word: string) => void
): ReactNode {
  return text.split(/([A-Za-z][A-Za-z'’-]*)/g).map((part, index) =>
    /^[A-Za-z]/.test(part) ? (
      <button
        type="button"
        className="word-token"
        key={index}
        onClick={() => onWord(part)}
        title="点击查词并加入生词本"
      >
        {part}
      </button>
    ) : (
      <span key={index}>{part}</span>
    )
  )
}

export default function ReviewPage(): ReactElement {
  const { push } = useToast()
  const [cards, setCards] = useState<ReviewCard[]>([])
  const [summary, setSummary] = useState<ReviewSummary | null>(null)
  const [index, setIndex] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [revealed, setRevealed] = useState(false)
  const [previews, setPreviews] = useState<Array<{ rating: number; interval: string }>>([])
  const [submitting, setSubmitting] = useState(false)
  const [sessionRatings, setSessionRatings] = useState<number[]>([])
  const [playing, setPlaying] = useState(false)
  const [typed, setTyped] = useState('')
  const [selectedWord, setSelectedWord] = useState<string | null>(null)
  const [dictEntry, setDictEntry] = useState<DictionaryEntry | null>(null)
  const [dictLoading, setDictLoading] = useState(false)
  const [wordAdded, setWordAdded] = useState(false)
  const [wordAdding, setWordAdding] = useState(false)

  const audioRef = useRef<HTMLAudioElement | null>(null)
  const stopAtRef = useRef<number | null>(null)
  const startedAtRef = useRef(Date.now())
  const autoPlayedRef = useRef<string | null>(null)
  const lookupSeqRef = useRef(0)

  const current = cards[index] ?? null
  const done = index >= cards.length
  const answerWord = current
    ? current.occurrence?.surface || current.lemma
    : ''
  const hasTyped = typed.trim().length > 0
  const spellingCorrect =
    hasTyped &&
    Boolean(answerWord) &&
    stripWord(typed).toLowerCase() === stripWord(answerWord).toLowerCase()
  // A wrong or empty spelling means the learner did not recall the word.
  const spellingFailed = revealed && !spellingCorrect

  const loadQueue = useCallback(
    async (ahead = false): Promise<void> => {
      setLoading(true)
      setError(null)
      try {
        const [data, saved] = await Promise.all([
          api.reviewQueue(20, ahead),
          api
            .moduleState<{
              word_id?: string | null
              revealed?: boolean
              ratings?: number[]
            }>('review')
            .catch(() => null)
        ])
        if (ahead && data.cards.length === 0) {
          push('没有更多可以复习的单词了', 'info')
        }
        setCards(data.cards)
        setSummary(data.summary)
        const savedState = saved?.state
        const savedWord = savedState?.word_id ?? null
        const savedIndex = savedWord
          ? data.cards.findIndex((card) => card.word_id === savedWord)
          : -1
        setIndex(savedIndex >= 0 ? savedIndex : 0)
        setRevealed(savedIndex >= 0 ? Boolean(savedState?.revealed) : false)
        setSessionRatings(
          savedIndex >= 0 && Array.isArray(savedState?.ratings)
            ? savedState.ratings
            : []
        )
        setPreviews([])
        window.dispatchEvent(new Event('echo:review-changed'))
      } catch (loadError) {
        setError(errorMessage(loadError))
      } finally {
        setLoading(false)
      }
    },
    [push]
  )

  useEffect(() => {
    void loadQueue()
  }, [loadQueue])

  useEffect(() => {
    if (!current) {
      setPreviews([])
      return
    }
    let cancelled = false
    setPreviews([])
    startedAtRef.current = Date.now()
    api
      .reviewPreview(current.word_id)
      .then((result) => {
        if (!cancelled) setPreviews(result.previews)
      })
      .catch(() => undefined)
    return () => {
      cancelled = true
    }
  }, [current?.word_id])

  useEffect(() => {
    const audio = audioRef.current
    if (audio) audio.pause()
    setPlaying(false)
    stopAtRef.current = null
    setTyped('')
  }, [current?.word_id])

  useEffect(() => {
    if (loading || !current) return
    void api
      .saveModuleState('review', {
        word_id: current.word_id,
        revealed,
        ratings: sessionRatings
      })
      .catch(() => undefined)
  }, [loading, current?.word_id, revealed, sessionRatings])

  const previewMap = useMemo(() => {
    const map: Record<number, string> = {}
    for (const item of previews) map[item.rating] = item.interval
    return map
  }, [previews])

  const playWord = useCallback((card: ReviewCard | null): void => {
    if (!card) return
    speakWord(card.occurrence?.surface || card.lemma)
  }, [])

  const playCurrent = useCallback(
    (allowPause: boolean): void => {
      const audio = audioRef.current
      const card = current
      if (!audio || !card) return
      const occurrence = card.occurrence
      // No sentence left (material deleted) or its media file is gone: read
      // the word itself instead of failing silently.
      if (!occurrence || occurrence.audio_available === false) {
        playWord(card)
        return
      }
      if (allowPause && playing) {
        audio.pause()
        setPlaying(false)
        stopAtRef.current = null
        return
      }
      const target = mediaUrl(occurrence.material_id)
      stopAtRef.current = occurrence.end
      const startPlayback = (): void => {
        // The card changed (or playback was stopped) while the media loaded.
        if (stopAtRef.current !== occurrence.end) return
        audio.currentTime = occurrence.start
        void audio
          .play()
          .then(() => setPlaying(true))
          .catch(() => {
            setPlaying(false)
            stopAtRef.current = null
            playWord(card)
          })
      }
      if (audio.src !== target) {
        audio.src = target
        audio.onloadedmetadata = startPlayback
        audio.load()
      } else {
        startPlayback()
      }
    },
    [current, playing, playWord]
  )

  // Play the sentence (or the word) automatically for every new card, so the
  // learner never has to click play first.
  useEffect(() => {
    if (loading || !current) return
    const key = `${index}:${current.word_id}`
    if (autoPlayedRef.current === key) return
    autoPlayedRef.current = key
    const timer = window.setTimeout(() => playCurrent(false), 160)
    return () => window.clearTimeout(timer)
  }, [loading, index, current?.word_id, playCurrent])

  const handleAudioTimeUpdate = (): void => {
    const audio = audioRef.current
    if (!audio || stopAtRef.current === null) return
    if (audio.currentTime >= stopAtRef.current) {
      audio.pause()
      stopAtRef.current = null
      setPlaying(false)
    }
  }

  const handleAudioError = (): void => {
    if (stopAtRef.current === null) return
    stopAtRef.current = null
    setPlaying(false)
    playWord(current)
  }

  const closeWordPanel = (): void => {
    lookupSeqRef.current += 1
    setSelectedWord(null)
    setDictEntry(null)
    setDictLoading(false)
    setWordAdded(false)
    setWordAdding(false)
  }

  const handleWordClick = useCallback(async (raw: string): Promise<void> => {
    const word = stripWord(raw)
    if (!word) return
    const seq = lookupSeqRef.current + 1
    lookupSeqRef.current = seq
    setSelectedWord(word)
    setDictEntry(null)
    setDictLoading(true)
    setWordAdded(false)
    setWordAdding(false)
    try {
      const entry = await api.lookup(word)
      if (lookupSeqRef.current !== seq) return
      setDictEntry(entry)
      setWordAdded(Boolean(entry.in_wordbook))
    } catch {
      if (lookupSeqRef.current === seq) setDictEntry(null)
    } finally {
      if (lookupSeqRef.current === seq) setDictLoading(false)
    }
  }, [])

  const handleAddWord = async (): Promise<void> => {
    if (!selectedWord || wordAdding) return
    setWordAdding(true)
    try {
      const result = await api.addWord(selectedWord, null)
      setWordAdded(true)
      setDictEntry((previous) =>
        previous ? { ...previous, in_wordbook: true, word_id: result.id } : previous
      )
      window.dispatchEvent(new Event('echo:review-changed'))
      push(
        result.created
          ? `已加入生词本：${result.lemma}`
          : `已在生词本：${result.lemma}`,
        'success'
      )
    } catch (addError) {
      push(errorMessage(addError), 'error')
    } finally {
      setWordAdding(false)
    }
  }

  const rate = useCallback(
    async (rating: number): Promise<void> => {
      if (!current || submitting) return
      setSubmitting(true)
      try {
        const result = await api.rateReview(
          current.word_id,
          rating,
          Date.now() - startedAtRef.current
        )
        setSummary(result.summary)
        setSessionRatings((previous) => [...previous, rating])
        push(`已记录 · 下次复习在 ${result.interval} 后`, 'success')
        setIndex((value) => value + 1)
        setRevealed(false)
        window.dispatchEvent(new Event('echo:review-changed'))
      } catch (rateError) {
        push(errorMessage(rateError), 'error')
      } finally {
        setSubmitting(false)
      }
    },
    [current, submitting, push]
  )

  useEffect(() => {
    const handler = (event: KeyboardEvent): void => {
      const target = event.target as HTMLElement | null
      if (
        target &&
        (target.tagName === 'INPUT' ||
          target.tagName === 'TEXTAREA' ||
          target.tagName === 'SELECT' ||
          target.tagName === 'BUTTON' ||
          target.tagName === 'A' ||
          target.isContentEditable)
      ) {
        return
      }
      if (!current) return
      if (event.code === 'Space') {
        event.preventDefault()
        if (!revealed) setRevealed(true)
      } else if (event.code === 'KeyR') {
        playCurrent(true)
      } else if (revealed && spellingFailed && event.code === 'Enter') {
        event.preventDefault()
        void rate(1)
      } else if (revealed && /^Digit[1-4]$/.test(event.code)) {
        void rate(Number(event.code.slice(-1)))
      }
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [current, revealed, spellingFailed, rate, playCurrent])

  if (loading) {
    return (
      <div className="page">
        <div className="page-loading">
          <Loader2 className="spin" size={20} /> 正在整理今天的复习…
        </div>
      </div>
    )
  }

  if (error) {
    return (
      <div className="page">
        <div className="status-panel">
          <div className="status-icon error">
            <AlertCircle size={30} />
          </div>
          <h2>复习队列加载失败</h2>
          <p className="status-error">{error}</p>
          <button className="btn btn-primary" onClick={() => void loadQueue()}>
            <RefreshCw size={16} /> 重试
          </button>
        </div>
      </div>
    )
  }

  if (done) {
    const counts = [1, 2, 3, 4].map(
      (rating) => sessionRatings.filter((value) => value === rating).length
    )
    const remaining = summary ? summary.due_reviews + summary.new_available : 0
    return (
      <div className="page">
        <header className="page-header">
          <div>
            <div className="eyebrow">REVIEW</div>
            <h1>今日复习</h1>
            <p className="page-subtitle">FSRS 会根据你的回忆质量安排下一次复习时间。</p>
          </div>
        </header>

        <div className="review-done">
          <div className="done-icon">
            <Sparkles size={30} />
          </div>
          <h2>{sessionRatings.length > 0 ? '本轮复习完成' : '今天的复习已完成'}</h2>
          <p className="review-done-sub">
            {sessionRatings.length > 0
              ? `本轮复习了 ${sessionRatings.length} 张卡片。`
              : summary && summary.next_due_label
                ? `下一次到期在 ${summary.next_due_label} 后。`
                : '暂时没有到期的卡片，去添加一些生词吧。'}
          </p>

          {sessionRatings.length > 0 ? (
            <div className="rating-summary">
              {RATING_OPTIONS.map((option, optionIndex) => (
                <div className={`rating-summary-item ${option.className}`} key={option.rating}>
                  <span className="rating-summary-value">{counts[optionIndex]}</span>
                  <span className="rating-summary-label">{option.label}</span>
                </div>
              ))}
            </div>
          ) : null}

          {summary ? (
            <div className="review-done-stats">
              <span>今日已复习 {summary.reviews_today} 张</span>
              <span>生词总数 {summary.total_words}</span>
              {remaining > 0 ? <span>还有 {remaining} 张可复习</span> : null}
            </div>
          ) : null}

          <div className="done-actions">
            <button
              className="btn btn-primary"
              onClick={() => void loadQueue(true)}
              title="提前复习还没到期的单词"
            >
              <RefreshCw size={16} /> 继续复习
            </button>
            <Link className="btn" to="/dictation">
              <BookOpen size={16} /> 去默写
            </Link>
            <Link className="btn" to="/stats">
              查看统计
            </Link>
          </div>
        </div>
      </div>
    )
  }

  if (!current) return <div className="page" />

  const occurrence = current.occurrence
  const word = occurrence?.surface || current.lemma
  const sentenceAudio = Boolean(occurrence && occurrence.audio_available !== false)
  const maskedText = occurrence ? maskWord(occurrence.context, word) : null
  const maskFailed = occurrence ? maskedText === occurrence.context : false
  const progress = cards.length > 0 ? (index / cards.length) * 100 : 0

  const revealAnswer = (): void => {
    setRevealed(true)
    const active = document.activeElement
    if (active instanceof HTMLElement) active.blur()
  }

  return (
    <div className="page review-page">
      <header className="review-header">
        <div>
          <div className="eyebrow">REVIEW</div>
          <h1>今日复习</h1>
        </div>
        <div className="review-queue-meta">
          {summary ? (
            <>
              <span>到期 {summary.due_reviews}</span>
              <span className="dot-separator">·</span>
              <span>新词 {summary.new_available}</span>
              <span className="dot-separator">·</span>
              <span>今日已复习 {summary.reviews_today}</span>
            </>
          ) : null}
        </div>
      </header>

      <div className="review-progress-row">
        <span>
          第 {Math.min(index + 1, cards.length)} / {cards.length} 张
        </span>
        <div className="review-progress-track">
          <div className="review-progress-fill" style={{ width: `${progress}%` }} />
        </div>
        <span className={`state-pill ${current.state_name}`}>
          {STATE_LABELS[current.state_name] ?? current.state_name}
        </span>
      </div>

      <div className="review-card">
        <div className="review-listen">
          <button
            className="review-play-button"
            onClick={() => playCurrent(true)}
            title={
              playing ? '暂停' : sentenceAudio ? '播放原句 (R)' : '播放单词发音 (R)'
            }
          >
            {playing ? <Pause size={20} /> : <Play size={20} />}
          </button>
          <div className="review-listen-body">
            <span className="review-kicker">
              {sentenceAudio ? '听原句' : '听单词'}
              {sentenceAudio && occurrence?.material_title
                ? ` · ${occurrence.material_title}`
                : ''}
            </span>
            {occurrence ? (
              <p className={`review-context${!revealed && maskFailed ? ' blurred' : ''}`}>
                {revealed ? occurrence.context : maskedText}
              </p>
            ) : (
              <>
                <p className="review-context muted">
                  这个词没有关联原句，改为播放单词发音。
                </p>
                <div className="review-listen-definition">
                  <span className="review-definition-label">英文释义</span>
                  {current.definition ? (
                    <p>{renderDefinition(current.definition, handleWordClick)}</p>
                  ) : (
                    <p className="muted">ECDICT 未收录英文释义。</p>
                  )}
                </div>
              </>
            )}
            {occurrence && !sentenceAudio ? (
              <span className="review-source">原句音频不可用，改为播放单词发音。</span>
            ) : null}
          </div>
        </div>

        {revealed ? (
          <div className="review-answer">
            {hasTyped ? (
              <p className={`review-spelling ${spellingCorrect ? 'correct' : 'wrong'}`}>
                {spellingCorrect ? (
                  <>
                    <Check size={15} /> 拼写正确
                  </>
                ) : (
                  <>
                    <X size={15} /> 你写的是“{typed.trim()}”，正确拼写是“{word}”
                  </>
                )}
              </p>
            ) : null}
            <div className="review-word-row">
              <h2>{word}</h2>
              {current.phonetic ? (
                <span className="phonetic">/{current.phonetic}/</span>
              ) : null}
              <button
                className="btn-icon review-speak"
                title="朗读单词"
                onClick={() => speakWord(word)}
              >
                <Volume2 size={17} />
              </button>
              {occurrence ? (
                <span className="review-source">来自《{occurrence.material_title ?? '素材'}》</span>
              ) : null}
            </div>

            <p className="review-translation">
              {current.translation || current.definition || 'ECDICT 未收录释义'}
            </p>

            {current.definition ? (
              <div className="review-definition">
                <span className="review-definition-label">英文释义</span>
                <p>{renderDefinition(current.definition, handleWordClick)}</p>
              </div>
            ) : null}

            {occurrence ? (
              <p className="review-full-sentence">
                {highlightWord(occurrence.context, word)}
              </p>
            ) : null}
          </div>
        ) : (
          <div className="review-hidden">
            <div className="review-question-mark">?</div>
            <p>
              {sentenceAudio ? '听句子，回忆这个单词' : '听单词，回忆它的拼写'}
              <br />
              也可以把听到的单词写下来，回车核对
            </p>
            <form
              className="review-write"
              onSubmit={(event) => {
                event.preventDefault()
                revealAnswer()
              }}
            >
              <input
                className="review-write-input"
                value={typed}
                onChange={(event) => setTyped(event.target.value)}
                placeholder="在这里写单词"
                spellCheck={false}
                autoComplete="off"
                autoCorrect="off"
                autoCapitalize="off"
              />
              <button type="submit" className="btn btn-primary">
                显示答案 <kbd>Space</kbd>
              </button>
            </form>
          </div>
        )}

        {revealed ? (
          <>
            {spellingFailed ? (
              <p className="review-default-hint">
                {hasTyped ? '拼写有误' : '没有填写拼写'}，已默认「再来一次」；
                按 <kbd>Enter</kbd> 确认，也可以选择其他评价。
              </p>
            ) : null}
            <div className="rating-grid">
              {RATING_OPTIONS.map((option) => (
                <button
                  key={option.rating}
                  className={`rating-button ${option.className}${
                    option.rating === 1 && spellingFailed ? ' default' : ''
                  }`}
                  onClick={() => void rate(option.rating)}
                  disabled={submitting}
                >
                  {option.rating === 1 && spellingFailed ? (
                    <span className="rating-default-tag">默认</span>
                  ) : null}
                  <span className="rating-name">{option.label}</span>
                  <span className="rating-interval">
                    {previewMap[option.rating] ?? '…'}
                  </span>
                  <span className="rating-hint">{option.hint}</span>
                  <kbd>{option.rating}</kbd>
                </button>
              ))}
              {submitting ? (
                <span className="rating-submitting">
                  <Loader2 size={14} className="spin" /> 正在安排下次复习…
                </span>
              ) : null}
            </div>
          </>
        ) : null}
      </div>

      <div className="review-footer-hint">
        <span><kbd>Space</kbd> 显示答案</span>
        <span><kbd>1</kbd>–<kbd>4</kbd> 评价</span>
        <span><kbd>R</kbd> 重听音频</span>
      </div>

      <Modal open={selectedWord !== null} title="查词" onClose={closeWordPanel}>
        <WordPanel
          embedded
          word={selectedWord}
          entry={dictEntry}
          loading={dictLoading}
          added={wordAdded}
          adding={wordAdding}
          onAdd={() => void handleAddWord()}
          onSpeak={() => {
            if (selectedWord) speakWord(selectedWord)
          }}
          onClose={closeWordPanel}
        />
      </Modal>

      <audio
        ref={audioRef}
        className="audio-element"
        onTimeUpdate={handleAudioTimeUpdate}
        onError={handleAudioError}
        onEnded={() => {
          setPlaying(false)
          stopAtRef.current = null
        }}
      />
    </div>
  )
}

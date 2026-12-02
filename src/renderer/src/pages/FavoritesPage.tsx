import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ReactElement
} from 'react'
import { Link } from 'react-router-dom'
import { Check, Loader2, Pause, Play, Star, Trash2 } from 'lucide-react'
import { api, sentenceClipUrl } from '../api'
import Modal from '../components/Modal'
import { useToast } from '../components/Toast'
import type { FavoriteSentence } from '../types'
import { errorMessage, formatDate } from '../utils'

export default function FavoritesPage(): ReactElement {
  const { push } = useToast()
  const [favorites, setFavorites] = useState<FavoriteSentence[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [selected, setSelected] = useState<Set<string>>(() => new Set())
  const [playingId, setPlayingId] = useState<string | null>(null)
  const [confirmBulk, setConfirmBulk] = useState(false)
  const [removing, setRemoving] = useState(false)

  const audioRef = useRef<HTMLAudioElement | null>(null)

  const load = useCallback(async (): Promise<void> => {
    setLoading(true)
    setError(null)
    try {
      const data = await api.favorites()
      setFavorites(data)
      setSelected(new Set())
      window.dispatchEvent(new Event('echo:favorites-changed'))
    } catch (loadError) {
      setError(errorMessage(loadError))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load()
  }, [load])

  const allSelected =
    favorites.length > 0 &&
    favorites.every((favorite) => selected.has(favorite.sentence_id))

  const toggleSelect = (sentenceId: string): void => {
    setSelected((previous) => {
      const next = new Set(previous)
      if (next.has(sentenceId)) next.delete(sentenceId)
      else next.add(sentenceId)
      return next
    })
  }

  const toggleSelectAll = (): void => {
    setSelected(
      allSelected
        ? new Set()
        : new Set(favorites.map((favorite) => favorite.sentence_id))
    )
  }

  const playFavorite = (favorite: FavoriteSentence): void => {
    if (!favorite.available) return
    const audio = audioRef.current
    if (!audio) return
    if (playingId === favorite.sentence_id) {
      audio.pause()
      setPlayingId(null)
      return
    }
    audio.src = sentenceClipUrl(favorite.sentence_id)
    void audio
      .play()
      .then(() => setPlayingId(favorite.sentence_id))
      .catch(() => {
        setPlayingId(null)
        push('音频播放失败，请重试', 'error')
      })
  }

  const removeOne = async (favorite: FavoriteSentence): Promise<void> => {
    try {
      await api.removeFavorite(favorite.sentence_id)
      setFavorites((previous) =>
        previous.filter((item) => item.sentence_id !== favorite.sentence_id)
      )
      setSelected((previous) => {
        const next = new Set(previous)
        next.delete(favorite.sentence_id)
        return next
      })
      if (playingId === favorite.sentence_id) {
        audioRef.current?.pause()
        setPlayingId(null)
      }
      window.dispatchEvent(new Event('echo:favorites-changed'))
      push('已取消收藏', 'success')
    } catch (removeError) {
      push(errorMessage(removeError), 'error')
    }
  }

  const removeSelected = async (): Promise<void> => {
    const ids = Array.from(selected)
    if (!ids.length || removing) return
    setRemoving(true)
    try {
      const result = await api.removeFavorites(ids)
      setFavorites((previous) =>
        previous.filter((favorite) => !selected.has(favorite.sentence_id))
      )
      if (playingId && ids.includes(playingId)) {
        audioRef.current?.pause()
        setPlayingId(null)
      }
      setSelected(new Set())
      setConfirmBulk(false)
      window.dispatchEvent(new Event('echo:favorites-changed'))
      push(`已取消收藏 ${result.removed} 句`, 'success')
    } catch (removeError) {
      push(errorMessage(removeError), 'error')
    } finally {
      setRemoving(false)
    }
  }

  return (
    <div className="page favorites-page">
      <header className="page-header">
        <div>
          <div className="eyebrow">FAVORITES</div>
          <h1>收藏</h1>
          <p className="page-subtitle">
            在精听或默写里点击星标收藏句子，随时回来听。
          </p>
        </div>
        <span className="favorites-count">{favorites.length} 句</span>
      </header>

      {loading ? (
        <div className="page-loading">
          <Loader2 className="spin" size={20} /> 正在读取收藏…
        </div>
      ) : error ? (
        <div className="status-panel">
          <div className="status-icon error">
            <Star size={28} />
          </div>
          <h2>收藏加载失败</h2>
          <p className="status-error">{error}</p>
          <button className="btn btn-primary" onClick={() => void load()}>
            重试
          </button>
        </div>
      ) : favorites.length === 0 ? (
        <div className="favorites-empty">
          <div className="favorites-empty-icon">
            <Star size={28} />
          </div>
          <h2>还没有收藏的句子</h2>
          <p>在精听原文或默写页点击 ★，句子会出现在这里。</p>
          <div className="favorites-empty-actions">
            <Link className="btn" to="/listening">
              去精听
            </Link>
            <Link className="btn" to="/dictation">
              去默写
            </Link>
          </div>
        </div>
      ) : (
        <>
          <div className="favorites-toolbar">
            <label className="favorites-select-all">
              <input
                type="checkbox"
                checked={allSelected}
                onChange={toggleSelectAll}
              />
              <span>全选</span>
            </label>
            <span className="favorites-selected">
              {selected.size > 0 ? `已选 ${selected.size} 句` : '可批量取消收藏'}
            </span>
            <button
              className="btn btn-small favorites-remove-selected"
              disabled={selected.size === 0 || removing}
              onClick={() => setConfirmBulk(true)}
            >
              <Trash2 size={14} /> 取消收藏
            </button>
          </div>

          <div className="favorites-list">
            {favorites.map((favorite) => {
              const isSelected = selected.has(favorite.sentence_id)
              const isPlaying = playingId === favorite.sentence_id
              return (
                <div
                  className={`favorite-row${isSelected ? ' selected' : ''}`}
                  key={favorite.sentence_id}
                >
                  <label className="favorite-check">
                    <input
                      type="checkbox"
                      checked={isSelected}
                      onChange={() => toggleSelect(favorite.sentence_id)}
                      aria-label={`选择句子：${favorite.text}`}
                    />
                  </label>
                  <button
                    type="button"
                    className={`favorite-play${isPlaying ? ' playing' : ''}`}
                    onClick={() => playFavorite(favorite)}
                    disabled={!favorite.available}
                    title={
                      !favorite.available
                        ? '原句音频不可用'
                        : isPlaying
                          ? '暂停'
                          : '播放这句'
                    }
                  >
                    {isPlaying ? <Pause size={16} /> : <Play size={16} />}
                  </button>
                  <div className="favorite-body">
                    <p className="favorite-text">{favorite.text}</p>
                    <div className="favorite-meta">
                      <span>{favorite.material_title || '素材已删除'}</span>
                      <span className="dot-separator">·</span>
                      <span>{formatDate(favorite.created_at)}</span>
                      {favorite.available ? (
                        <span className="favorite-available">
                          <Check size={11} /> 可播放
                        </span>
                      ) : (
                        <span className="favorite-unavailable">
                          原句或音频已删除
                        </span>
                      )}
                    </div>
                  </div>
                  <button
                    type="button"
                    className="btn-icon favorite-remove"
                    onClick={() => void removeOne(favorite)}
                    title="取消收藏"
                    aria-label="取消收藏"
                  >
                    <Star size={16} fill="currentColor" />
                  </button>
                </div>
              )
            })}
          </div>
        </>
      )}

      <Modal
        open={confirmBulk}
        title="取消收藏"
        onClose={() => setConfirmBulk(false)}
      >
        <p>确定要取消收藏选中的 {selected.size} 句吗？</p>
        <div className="modal-actions">
          <button className="btn" onClick={() => setConfirmBulk(false)}>
            取消
          </button>
          <button
            className="btn btn-primary"
            onClick={() => void removeSelected()}
            disabled={removing}
          >
            {removing ? <Loader2 size={15} className="spin" /> : <Trash2 size={15} />}
            确定取消收藏
          </button>
        </div>
      </Modal>

      <audio
        ref={audioRef}
        className="audio-element"
        onEnded={() => setPlayingId(null)}
        onError={() => setPlayingId(null)}
      />
    </div>
  )
}

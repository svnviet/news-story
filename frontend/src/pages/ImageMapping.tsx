import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ApiError, getImageCandidates, getImageSelection, renderAssembleFromSavedImageSelections, saveImageSelection, searchImageCandidates } from '../api'
import type { ClusterImage, ImageCandidate, ImageCandidatesResponse, SceneImageCandidates, ThumbnailInfo } from '../types'

// Per-scene state for the keyword edit + "Tìm ảnh" re-search action --
// separate from `state`/`selection` below since it's UI-only, never part
// of the loaded/selected data itself.
type SearchState =
  | { kind: 'idle' }
  | { kind: 'searching' }
  | { kind: 'error'; message: string }

// "Lưu lựa chọn" button state -- page-level, not per-scene.
type SaveState =
  | { kind: 'idle' }
  | { kind: 'saving' }
  | { kind: 'saved' }
  | { kind: 'error'; message: string }

type RenderState =
  | { kind: 'idle' }
  | { kind: 'rendering' }
  | { kind: 'started' }
  | { kind: 'unchanged' }
  | { kind: 'error'; message: string }

type LoadState =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; data: ImageCandidatesResponse }

// scene_id -> chosen image url. "current" means the reviewer kept the
// existing image instead of picking a new candidate -- a real, meaningful
// choice (not "no selection yet"), so it's tracked explicitly rather than
// left absent from the map.
type Selection = Record<string, string>

function Thumb({
  image,
  selected,
  onSelect,
  emptyLabel,
}: {
  image: ImageCandidate | null
  selected: boolean
  onSelect?: () => void
  emptyLabel?: string
}) {
  if (!image) {
    return (
      <div className="flex aspect-video w-full items-center justify-center rounded-lg border border-dashed border-gray-300 bg-gray-50 text-center text-xs text-gray-400">
        {emptyLabel ?? 'Không có ảnh'}
      </div>
    )
  }
  return (
    <button
      type="button"
      onClick={onSelect}
      disabled={!onSelect}
      className={`group relative aspect-video w-full overflow-hidden rounded-lg border-2 text-left ${
        selected ? 'border-blue-600 ring-2 ring-blue-200' : 'border-gray-200 hover:border-gray-300'
      } ${onSelect ? 'cursor-pointer' : 'cursor-default'}`}
      title={[image.author && `Ảnh: ${image.author}`, image.description, image.source_article_url ?? image.url].filter(Boolean).join(' — ')}
    >
      <img src={image.url} alt="" className="h-full w-full object-cover" loading="lazy" />
      {selected && (
        <span className="absolute right-1 top-1 rounded bg-blue-600 px-1.5 py-0.5 text-[10px] font-semibold text-white">
          Đã chọn
        </span>
      )}
      {image.provider && (
        <span className="absolute bottom-1 left-1 rounded bg-black/60 px-1.5 py-0.5 text-[10px] text-white">
          {image.provider}
        </span>
      )}
      {image.author && (
        <span className="absolute bottom-1 right-1 max-w-[70%] truncate rounded bg-black/60 px-1.5 py-0.5 text-[10px] text-white" title={`Ảnh: ${image.author}`}>
          © {image.author}
        </span>
      )}
    </button>
  )
}

// Read-only: shows what vimo-ai picked for the video's thumbnail -- the
// overlay text and the source image (or the composited thumbnail, once one
// exists). Nothing here is saved back; it's for reviewing alongside the
// per-scene picks below.
function ThumbnailCard({ thumbnail }: { thumbnail: ThumbnailInfo }) {
  const imageUrl = thumbnail.thumbnail_url ?? thumbnail.image_url
  return (
    <section className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
      <p className="text-xs font-semibold uppercase text-gray-500">Thumbnail</p>
      <div className="mt-3 grid gap-4 md:grid-cols-[220px_1fr]">
        <div>
          <p className="mb-1 text-[11px] font-medium text-gray-500">
            {thumbnail.thumbnail_url ? 'Ảnh thumbnail' : 'Ảnh nguồn Vimo AI chọn'}
          </p>
          {imageUrl ? (
            <a href={imageUrl} target="_blank" rel="noopener noreferrer" className="block aspect-video w-full overflow-hidden rounded-lg border border-gray-200">
              <img src={imageUrl} alt="" className="h-full w-full object-cover" loading="lazy" />
            </a>
          ) : (
            <div className="flex aspect-video w-full items-center justify-center rounded-lg border border-dashed border-gray-300 bg-gray-50 text-center text-xs text-gray-400">
              {thumbnail.image_id ? 'Không tìm thấy ảnh cho id này' : 'Vimo AI chưa chọn ảnh thumbnail'}
            </div>
          )}
          {thumbnail.image_id && <p className="mt-1 break-all font-mono text-[10px] text-gray-400">{thumbnail.image_id}</p>}
          {!thumbnail.thumbnail_url && <p className="mt-1 text-[11px] text-gray-400">Chưa tạo ảnh thumbnail hoàn chỉnh.</p>}
        </div>
        <div>
          <p className="mb-1 text-[11px] font-medium text-gray-500">Thumbnail text</p>
          <div className="min-h-[2.25rem] rounded-lg border border-gray-300 bg-gray-50 px-3 py-1.5 text-sm text-gray-900">
            {thumbnail.text ?? <span className="text-gray-400">Vimo AI chưa tạo thumbnail text</span>}
          </div>
        </div>
      </div>
    </section>
  )
}

function SceneRow({
  scene,
  clusterImages,
  selectedUrl,
  onSelect,
  keywordDraft,
  onKeywordChange,
  searchState,
  onSearch,
}: {
  scene: SceneImageCandidates
  clusterImages: ClusterImage[]
  selectedUrl: string | undefined
  onSelect: (url: string) => void
  keywordDraft: string
  onKeywordChange: (value: string) => void
  searchState: SearchState
  onSearch: () => void
}) {
  const searching = searchState.kind === 'searching'
  return (
    <section className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
      <p className="text-xs font-semibold uppercase text-gray-500">{scene.scene_id}</p>
      <p className="mt-1 text-sm font-medium text-gray-900">{scene.headline}</p>
      <p className="mt-1 text-sm text-gray-600">{scene.narration}</p>

      <div className="mt-3 flex flex-col gap-2 sm:flex-row sm:items-start">
        <input
          type="text"
          value={keywordDraft}
          onChange={(event) => onKeywordChange(event.target.value)}
          placeholder="Từ khoá tìm ảnh gửi cho Vimo AI"
          className="flex-1 rounded-lg border border-gray-300 px-3 py-1.5 text-sm focus:border-blue-500 focus:outline-none"
        />
        <button
          type="button"
          onClick={onSearch}
          disabled={searching || !keywordDraft.trim()}
          className="shrink-0 rounded-lg bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-gray-300"
        >
          {searching ? 'Đang tìm…' : 'Tìm ảnh'}
        </button>
      </div>
      {searchState.kind === 'error' && (
        <p className="mt-1 text-xs text-red-600">{searchState.message}</p>
      )}

      <div className="mt-3 grid gap-4 md:grid-cols-[220px_1fr]">
        <div>
          <p className="mb-1 text-[11px] font-medium text-gray-500">Ảnh hiện tại</p>
          <Thumb
            image={scene.current_image}
            selected={selectedUrl === scene.current_image?.url}
            onSelect={scene.current_image ? () => onSelect(scene.current_image!.url) : undefined}
            emptyLabel="Chưa có ảnh (đang dùng thẻ chữ)"
          />
        </div>
        <div>
          <p className="mb-1 text-[11px] font-medium text-gray-500">
            Ảnh mới từ Vimo AI ({scene.candidates.length})
          </p>
          {scene.candidates.length === 0 ? (
            <p className="text-xs text-gray-400">Không tìm được ảnh mới cho scene này.</p>
          ) : (
            <div className="grid grid-cols-3 gap-2 lg:grid-cols-4">
              {scene.candidates.map((image) => (
                <Thumb
                  key={image.url}
                  image={image}
                  selected={selectedUrl === image.url}
                  onSelect={() => onSelect(image.url)}
                />
              ))}
            </div>
          )}
        </div>
      </div>

      <div className="mt-3">
        <p className="mb-1 text-[11px] font-medium text-gray-500">
          Ảnh có sẵn trong cluster ({clusterImages.length})
        </p>
        {clusterImages.length === 0 ? (
          <p className="text-xs text-gray-400">Cluster chưa thu thập được ảnh nào từ bài viết gốc.</p>
        ) : (
          <div className="grid grid-cols-3 gap-2 lg:grid-cols-6">
            {clusterImages.map((image) => (
              <Thumb
                key={image.url}
                image={image}
                selected={selectedUrl === image.url}
                onSelect={() => onSelect(image.url)}
              />
            ))}
          </div>
        )}
      </div>
    </section>
  )
}

export default function ImageMapping() {
  const { clusterId = '' } = useParams()
  const [state, setState] = useState<LoadState>({ kind: 'loading' })
  const [selection, setSelection] = useState<Selection>({})
  const [keywordDrafts, setKeywordDrafts] = useState<Record<string, string>>({})
  const [searchStates, setSearchStates] = useState<Record<string, SearchState>>({})
  const [saveState, setSaveState] = useState<SaveState>({ kind: 'idle' })
  const [renderState, setRenderState] = useState<RenderState>({ kind: 'idle' })

  useEffect(() => {
    let cancelled = false
    setState({ kind: 'loading' })
    Promise.all([getImageCandidates(clusterId), getImageSelection(clusterId).catch(() => null)])
      .then(([data, saved]) => {
        if (cancelled) return
        setState({ kind: 'ready', data })
        // Default every scene to its current image so "chưa chọn gì" reads
        // as "giữ nguyên ảnh cũ", not as an empty/broken selection -- then
        // let a prior "Lưu lựa chọn" (if any) override those defaults, so
        // reopening this page after saving shows exactly what was saved.
        setSelection({
          ...Object.fromEntries(
            data.scenes.filter((scene) => scene.current_image).map((scene) => [scene.scene_id, scene.current_image!.url])
          ),
          ...Object.fromEntries((saved?.selections ?? []).map((item) => [item.scene_id, item.image_url])),
        })
        setKeywordDrafts(Object.fromEntries(data.scenes.map((scene) => [scene.scene_id, scene.keywords])))
      })
      .catch((err: unknown) => {
        if (!cancelled) setState({ kind: 'error', message: err instanceof ApiError ? err.message : 'Không tải được danh sách ảnh.' })
      })
    return () => {
      cancelled = true
    }
  }, [clusterId])

  const chosenCount = useMemo(() => Object.keys(selection).length, [selection])
  const totalScenes = state.kind === 'ready' ? state.data.scenes.length : 0

  function currentSelections() {
    if (state.kind !== 'ready') return []
    return state.data.scenes
      .filter((scene) => selection[scene.scene_id])
      .map((scene) => ({ scene_id: scene.scene_id, image_url: selection[scene.scene_id] }))
  }

  function handleSearch(sceneId: string) {
    const keywords = (keywordDrafts[sceneId] ?? '').trim()
    if (!keywords) return
    setSearchStates((prev) => ({ ...prev, [sceneId]: { kind: 'searching' } }))
    searchImageCandidates(clusterId, [{ scene_id: sceneId, keywords }])
      .then((result) => {
        const candidates = result.scenes.find((scene) => scene.scene_id === sceneId)?.candidates ?? []
        setState((prev) =>
          prev.kind === 'ready'
            ? { kind: 'ready', data: { ...prev.data, scenes: prev.data.scenes.map((scene) => (scene.scene_id === sceneId ? { ...scene, candidates } : scene)) } }
            : prev
        )
        setSearchStates((prev) => ({ ...prev, [sceneId]: { kind: 'idle' } }))
      })
      .catch((err: unknown) => {
        setSearchStates((prev) => ({
          ...prev,
          [sceneId]: { kind: 'error', message: err instanceof ApiError ? err.message : 'Không tìm được ảnh mới.' },
        }))
      })
  }

  function handleSave() {
    if (state.kind !== 'ready') return
    setSaveState({ kind: 'saving' })
    saveImageSelection(clusterId, currentSelections())
      .then(() => setSaveState({ kind: 'saved' }))
      .catch((err: unknown) => setSaveState({ kind: 'error', message: err instanceof ApiError ? err.message : 'Không lưu được lựa chọn.' }))
  }

  function handleRender() {
    if (state.kind !== 'ready') return
    // Save first so render-assemble always receives the exact choices
    // currently visible in the editor, not a stale prior save.
    setRenderState({ kind: 'rendering' })
    saveImageSelection(clusterId, currentSelections())
      .then(() => renderAssembleFromSavedImageSelections(clusterId))
      .then((result) => {
        setSaveState({ kind: 'saved' })
        setRenderState({ kind: result.rendered ? 'started' : 'unchanged' })
      })
      .catch((err: unknown) => {
        setRenderState({ kind: 'error', message: err instanceof ApiError ? err.message : 'Không thể bắt đầu tạo video.' })
      })
  }

  return (
    <main className="mx-auto max-w-5xl p-4 md:p-8">
      <Link className="text-sm text-blue-700 hover:underline" to={`/clusters/${clusterId}`}>← Cluster detail</Link>
      <h1 className="mt-3 text-2xl font-bold">Tạo video chi tiết — chọn ảnh theo scene</h1>
      <p className="mt-1 break-all text-xs text-gray-500">Cluster: {clusterId}</p>

      {state.kind === 'loading' && <p className="mt-6 text-sm text-gray-500">Đang tải ảnh từ Vimo AI…</p>}
      {state.kind === 'error' && <p className="mt-6 text-sm text-red-600">{state.message}</p>}

      {state.kind === 'ready' && (
        <>
          <div className="mt-4 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
            <span>
              Đã chọn {chosenCount}/{totalScenes} scene. “Tạo video với ảnh đã chọn” sẽ lưu mapping theo script hiện tại rồi gửi sang Vimo AI để render. Lưu lựa chọn riêng vẫn giữ ảnh làm pool cho lần build Story tiếp theo.
            </span>
            <div className="flex shrink-0 items-center gap-2">
              {saveState.kind === 'saved' && <span className="text-green-700">Đã lưu ✓</span>}
              {saveState.kind === 'error' && <span className="text-red-600">{saveState.message}</span>}
              {renderState.kind === 'started' && <span className="text-green-700">Đã gửi tạo video ✓</span>}
              {renderState.kind === 'unchanged' && <span className="text-gray-500">Ảnh không đổi so với lần render trước — không cần tạo lại.</span>}
              {renderState.kind === 'error' && <span className="text-red-600">{renderState.message}</span>}
              <button
                type="button"
                onClick={handleSave}
                disabled={saveState.kind === 'saving' || renderState.kind === 'rendering' || chosenCount === 0}
                className="rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-gray-300"
              >
                {saveState.kind === 'saving' ? 'Đang lưu…' : 'Lưu lựa chọn'}
              </button>
              <button
                type="button"
                onClick={handleRender}
                disabled={saveState.kind === 'saving' || renderState.kind === 'rendering' || chosenCount === 0}
                className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700 disabled:cursor-not-allowed disabled:bg-gray-300"
              >
                {renderState.kind === 'rendering' ? 'Đang gửi Vimo…' : 'Tạo video với ảnh đã chọn'}
              </button>
            </div>
          </div>
          <div className="mt-4 space-y-4">
            <ThumbnailCard thumbnail={state.data.thumbnail} />
            {state.data.scenes.map((scene) => (
              <SceneRow
                key={scene.scene_id}
                scene={scene}
                clusterImages={state.data.cluster_images}
                selectedUrl={selection[scene.scene_id]}
                onSelect={(url) => {
                  setSelection((prev) => ({ ...prev, [scene.scene_id]: url }))
                  setSaveState({ kind: 'idle' })
                  setRenderState({ kind: 'idle' })
                }}
                keywordDraft={keywordDrafts[scene.scene_id] ?? ''}
                onKeywordChange={(value) => setKeywordDrafts((prev) => ({ ...prev, [scene.scene_id]: value }))}
                searchState={searchStates[scene.scene_id] ?? { kind: 'idle' }}
                onSearch={() => handleSearch(scene.scene_id)}
              />
            ))}
          </div>
        </>
      )}
    </main>
  )
}

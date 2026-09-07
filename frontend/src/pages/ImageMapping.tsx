import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ApiError, getImageCandidates } from '../api'
import type { ImageCandidate, ImageCandidatesResponse, SceneImageCandidates } from '../types'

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
      title={image.source_article_url ?? image.url}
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
    </button>
  )
}

function SceneRow({
  scene,
  selectedUrl,
  onSelect,
}: {
  scene: SceneImageCandidates
  selectedUrl: string | undefined
  onSelect: (url: string) => void
}) {
  return (
    <section className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm">
      <p className="text-xs font-semibold uppercase text-gray-500">{scene.scene_id}</p>
      <p className="mt-1 text-sm font-medium text-gray-900">{scene.headline}</p>
      <p className="mt-1 text-sm text-gray-600">{scene.narration}</p>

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
    </section>
  )
}

export default function ImageMapping() {
  const { clusterId = '' } = useParams()
  const [state, setState] = useState<LoadState>({ kind: 'loading' })
  const [selection, setSelection] = useState<Selection>({})

  useEffect(() => {
    let cancelled = false
    setState({ kind: 'loading' })
    getImageCandidates(clusterId)
      .then((data) => {
        if (cancelled) return
        setState({ kind: 'ready', data })
        // Default every scene to its current image so "chưa chọn gì" reads
        // as "giữ nguyên ảnh cũ", not as an empty/broken selection.
        setSelection(
          Object.fromEntries(
            data.scenes.filter((scene) => scene.current_image).map((scene) => [scene.scene_id, scene.current_image!.url])
          )
        )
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

  return (
    <main className="mx-auto max-w-5xl p-4 md:p-8">
      <Link className="text-sm text-blue-700 hover:underline" to={`/clusters/${clusterId}`}>← Cluster detail</Link>
      <h1 className="mt-3 text-2xl font-bold">Tạo video chi tiết — chọn ảnh theo scene</h1>
      <p className="mt-1 break-all text-xs text-gray-500">Cluster: {clusterId}</p>

      {state.kind === 'loading' && <p className="mt-6 text-sm text-gray-500">Đang tải ảnh từ Vimo AI…</p>}
      {state.kind === 'error' && <p className="mt-6 text-sm text-red-600">{state.message}</p>}

      {state.kind === 'ready' && (
        <>
          <div className="mt-4 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
            Đã chọn {chosenCount}/{totalScenes} scene. Trang này chỉ dùng để xem và chọn ảnh — bước áp dụng lựa chọn vào video render chưa được nối, sẽ làm ở bước tiếp theo.
          </div>
          <div className="mt-4 space-y-4">
            {state.data.scenes.map((scene) => (
              <SceneRow
                key={scene.scene_id}
                scene={scene}
                selectedUrl={selection[scene.scene_id]}
                onSelect={(url) => setSelection((prev) => ({ ...prev, [scene.scene_id]: url }))}
              />
            ))}
          </div>
        </>
      )}
    </main>
  )
}

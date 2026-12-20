import { Link } from 'react-router-dom'
import StatusBadge from '../components/StatusBadge'
import { CAVEATS, CONFIDENCE, CONTENT_STATUS, EVENT_TYPES, FACT_STATUS, HANDOFF, MEMBER_STAGE, TEAM_ROLES, VALIDITY } from '../footballGlossary'
import type { GlossaryEntry } from '../footballGlossary'

function Table({ title, intro, rows }: { title: string; intro?: string; rows: GlossaryEntry[] }) {
  return (
    <section className="mb-6 overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm">
      <div className="border-b border-gray-100 px-4 py-3">
        <h2 className="font-semibold text-gray-900">{title}</h2>
        {intro && <p className="mt-1 text-sm text-gray-500">{intro}</p>}
      </div>
      <table className="w-full border-collapse text-sm">
        <tbody className="divide-y divide-gray-100">
          {rows.map((row) => (
            <tr key={row.value || 'empty'} className="align-top">
              <td className="w-48 whitespace-nowrap px-4 py-2"><StatusBadge label={row.label} tone={row.tone} /></td>
              <td className="w-48 px-4 py-2 font-mono text-xs text-gray-500">{row.value || '(không có giá trị)'}</td>
              <td className="px-4 py-2 text-gray-700">{row.meaning}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}

export default function FootballGuide() {
  return (
    <main className="mx-auto max-w-4xl px-4 py-6">
      <Link to="/football" className="text-sm text-gray-500 hover:text-red-600">← Quay lại Bóng đá</Link>
      <h1 className="mt-2 text-2xl font-bold text-gray-900">Giải thích các trạng thái</h1>
      <p className="mb-6 mt-1 text-sm text-gray-500">
        Các giá trị do dịch vụ bóng đá (news-nlp-sports) trả về. Cluster là nhóm bài cùng một sự kiện; story là kế hoạch nội dung đã được đánh giá từ cluster đó.
      </p>

      <section className="mb-6 rounded-xl border border-gray-200 bg-white p-4 text-sm text-gray-700 shadow-sm">
        <h2 className="mb-2 font-semibold text-gray-900">Cluster và Story khác nhau thế nào</h2>
        <ul className="list-disc space-y-1 pl-5">
          <li><b>Cluster</b>: dữ liệu mới nhất, gồm cả cluster chưa được đánh giá. Chỉ để xem và kiểm tra, không dùng để đăng.</li>
          <li><b>Story</b>: bản đã release, mỗi story có kết luận (Đánh giá) và thời hạn (Hiệu lực). Chỉ story <b>Còn hiệu lực</b> mới được đăng.</li>
          <li>Mã cluster đổi khi dịch vụ nâng phiên bản. Khóa ổn định của một sự kiện là cặp đội cộng ngày thi đấu.</li>
        </ul>
      </section>

      <Table title="Đánh giá (handoff)" intro="Kết luận của dịch vụ về việc story có dùng để đăng được không." rows={HANDOFF} />
      <Table title="Hiệu lực (validity)" rows={VALIDITY} />
      <Table title="Loại sự kiện" rows={EVENT_TYPES} />
      <Table title="Vai trò của đội trong cluster" intro="Khi lọc theo đội, mỗi cluster ghi đội đó đóng vai trò gì. Một cluster có thể có nhiều vai trò (ví dụ CLB và CLB mới)." rows={TEAM_ROLES} />

      <section className="mb-6 overflow-hidden rounded-xl border border-gray-200 bg-white shadow-sm">
        <div className="border-b border-gray-100 px-4 py-3">
          <h2 className="font-semibold text-gray-900">Cảnh báo (caveats)</h2>
          <p className="mt-1 text-sm text-gray-500">Mã cảnh báo đi kèm story "Đăng kèm cảnh báo". Luôn phải thể hiện trong nội dung.</p>
        </div>
        <table className="w-full border-collapse text-sm">
          <tbody className="divide-y divide-gray-100">
            {CAVEATS.map((row) => (
              <tr key={row.value} className="align-top">
                <td className="w-56 px-4 py-2 font-mono text-xs text-gray-600">{row.value}</td>
                <td className="px-4 py-2 text-gray-700">{row.meaning}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <Table title="Trạng thái video của cluster" intro="Mỗi cluster có thể có nhiều video theo mạch trận: trước trận, trong trận, sau trận." rows={CONTENT_STATUS} />
      <Table title="Trạng thái fact (trong factsheet)" rows={FACT_STATUS} />
      <Table title="Độ tin cậy của fact" rows={CONFIDENCE} />
      <Table title="Giai đoạn của bài trong cluster" rows={MEMBER_STAGE} />
    </main>
  )
}

import { Route, Routes } from 'react-router-dom'
import Dashboard from './pages/Dashboard'
import ClusterDetail from './pages/ClusterDetail'
import LayerDetail from './pages/LayerDetail'

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<Dashboard />} />
      <Route path="/clusters/:clusterId" element={<ClusterDetail />} />
      <Route path="/clusters/:clusterId/layer/:layer" element={<LayerDetail />} />
      <Route path="*" element={<p className="p-8 text-center text-sm text-gray-500">Không tìm thấy trang.</p>} />
    </Routes>
  )
}

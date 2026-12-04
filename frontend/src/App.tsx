import { Route, Routes } from 'react-router-dom'
import Dashboard from './pages/Dashboard'
import ClusterDetail from './pages/ClusterDetail'
import ClusterCategoryPage from './pages/ClusterCategoryPage'
import FootballClusters from './pages/FootballClusters'
import FootballDetail from './pages/FootballDetail'
import FootballGuide from './pages/FootballGuide'
import ClusterGroups from './pages/ClusterGroups'
import ClusterGroupDetail from './pages/ClusterGroupDetail'
import RecapGroupDetail from './pages/RecapGroupDetail'
import LayerDetail from './pages/LayerDetail'
import GenerationHistoryPage from './pages/GenerationHistoryPage'
import VideoGenerationDetail from './pages/VideoGenerationDetail'
import AutoPublishSettings from './pages/AutoPublishSettings'
import AutoPublishScheduleCreate from './pages/AutoPublishScheduleCreate'
import AutoPublishScheduleDetail from './pages/AutoPublishScheduleDetail'
import JobsList from './pages/JobsList'
import JobDetail from './pages/JobDetail'
import GoogleTrendsReview from './pages/GoogleTrendsReview'
import ImageMapping from './pages/ImageMapping'
import FactSelection from './pages/FactSelection'
import StoryStructureReview from './pages/StoryStructureReview'
import SystemStats from './pages/SystemStats'
import TrafficStats from './pages/TrafficStats'

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<Dashboard />} />
      <Route path="/system-stats" element={<SystemStats />} />
      <Route path="/traffic-stats" element={<TrafficStats />} />
      <Route path="/auto-publish" element={<AutoPublishSettings />} />
      <Route path="/auto-publish/schedules/new" element={<AutoPublishScheduleCreate />} />
      <Route path="/auto-publish/schedules/:scheduleId" element={<AutoPublishScheduleDetail />} />
      <Route path="/jobs" element={<JobsList />} />
      <Route path="/football" element={<FootballClusters />} />
      <Route path="/football/guide" element={<FootballGuide />} />
      <Route path="/football/:kind/:clusterId" element={<FootballDetail />} />
      <Route path="/cluster-categories/:categoryId" element={<ClusterCategoryPage />} />
      <Route path="/cluster-groups" element={<ClusterGroups />} />
      <Route path="/cluster-groups/:groupId" element={<ClusterGroupDetail />} />
      <Route path="/recap-groups/:groupId" element={<RecapGroupDetail />} />
      <Route path="/jobs/:queue/:jobId" element={<JobDetail />} />
      <Route path="/google-trends/review" element={<GoogleTrendsReview />} />
      <Route path="/clusters/:clusterId" element={<ClusterDetail />} />
      <Route path="/clusters/:clusterId/layer/:layer" element={<LayerDetail />} />
      <Route path="/clusters/:clusterId/history" element={<GenerationHistoryPage />} />
      <Route path="/clusters/:clusterId/images" element={<ImageMapping />} />
      <Route path="/clusters/:clusterId/facts" element={<FactSelection />} />
      <Route path="/clusters/:clusterId/story-structure-review" element={<StoryStructureReview />} />
      <Route path="/clusters/:clusterId/videos/:videoGenerationId" element={<VideoGenerationDetail />} />
      <Route path="*" element={<p className="p-8 text-center text-sm text-gray-500">Không tìm thấy trang.</p>} />
    </Routes>
  )
}

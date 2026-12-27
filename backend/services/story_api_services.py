"""Dependencies exposed to HTTP routes; contains no pipeline executor."""

import asyncio
import logging
from urllib.parse import urlencode

from clients import (
    GoogleTrendsClient,
    NewsCollectionClient,
    SportsClient,
    ThumbnailClient,
    VimoClient,
    YouTubeIntegrationClient,
)
from pipeline.clustering.cluster_service import ClusterService
from pipeline.facts.fact_sheet_service import FactSheetService
from pipeline.grouping.cluster_matcher import ClusterGroupMatcher
from pipeline.grouping.followup_matcher import FollowupMatcher
from pipeline.grouping.group_materializer import GroupMaterializer
from pipeline.grouping.topic_matcher import TopicMatcher
from pipeline.legal_case.case_registry import CaseRegistry
from pipeline.legal_case.dossier_builder import CaseDossierBuilder
from pipeline.legal_case.related_finder import LegalCaseRelatedFinder
from pipeline.legal_case.worker import LegalCaseDossierWorker
from pipeline.scripting.script_planner import ScriptPlanner
from repositories import (
    CaseDossierRepository,
    CaseLinkRepository,
    CaseRepository,
    ClusterGroupRepository,
    ClusteringFeedbackRepository,
    ClusterPublicationRepository,
    ClusterRepository,
    CuratedStoryRepository,
    FactSheetRepository,
    GoogleTrendRepository,
    MembershipRepository,
    RecapGroupRepository,
    ScriptPlanRepository,
    SourceItemRepository,
    StoryStructurePreviewRepository,
    VideoJobRepository,
)
from services.case_dossier_service import CaseDossierService
from services.cluster_grouping_service import ClusterGroupingService
from services.curation_service import CurationService
from services.google_trends_service import GoogleTrendsService
from services.pipeline_job_submitter import PipelineJobSubmitter
from services.recap_group_service import RecapGroupService
from services.recap_selector import RecapSelector
from services.recap_workflow_tracer import RecapWorkflowTracer
from services.shortlink_service import ShortlinkService
from services.story_structure_preview_service import StoryStructurePreviewService
from settings import Config
from settings.db import get_db

log = logging.getLogger("story_api.services")


class StoryApiServices:
    def __init__(
        self,
        db,
        facts_service=None,
        vimo_client=None,
        youtube_client=None,
        thumbnail_client=None,
        news_collection_client=None,
        sports_client=None,
        shortlink_service=None,
    ):
        self.db = db
        self.sources = SourceItemRepository(db)
        self.clusters = ClusterRepository(db)
        self.memberships = MembershipRepository(db)
        self.clustering_feedback = ClusteringFeedbackRepository(get_db("ml"))
        self.cluster_service = ClusterService(
            self.sources,
            self.clusters,
            self.memberships,
            clustering_feedback=self.clustering_feedback,
        )
        self.facts = facts_service or FactSheetService(FactSheetRepository(db))
        self.cluster_groups = ClusterGroupRepository(db)
        self.curation = CurationService(
            self.clusters,
            FactSheetRepository(db),
            ClusterPublicationRepository(db),
            CuratedStoryRepository(db),
        )
        group_materializer = GroupMaterializer(self.clusters, FactSheetRepository(db))
        self.cluster_grouping = ClusterGroupingService(
            self.clusters,
            self.cluster_groups,
            ClusterGroupMatcher(self.clusters),
            group_materializer,
            group_type="same_event",
        )
        # Different events sharing a theme (e.g. several distinct
        # workplace-accident stories) rather than the same event -- see
        # pipeline/grouping/topic_matcher.py. Shares clusters/cluster_groups/
        # materializer with self.cluster_grouping; the group_type on each
        # instance is what keeps their membership locks independent (see
        # ClusterGroupingService.group_type's own docstring).
        self.topic_grouping = ClusterGroupingService(
            self.clusters,
            self.cluster_groups,
            TopicMatcher(self.clusters),
            group_materializer,
            group_type="topic_series",
        )
        # Flags a cluster as a possible resurfacing of an older, closed
        # cluster -- signal only, see pipeline/grouping/followup_matcher.py.
        self.followup_matcher = FollowupMatcher(self.clusters)
        # Legal-category case dossiers -- see pipeline/legal_case/. Built on
        # GroupProposalWorker's own tick (legal_case_worker) and on demand
        # by the API (case_dossiers).
        case_dossier_repository = CaseDossierRepository(db)
        self.case_links = CaseLinkRepository(db)
        case_registry = CaseRegistry(
            CaseRepository(db), self.case_links, self.clusters, self.memberships
        )
        case_dossier_builder = CaseDossierBuilder(
            LegalCaseRelatedFinder(self.clusters),
            FactSheetRepository(db),
            self.clusters,
            case_registry,
        )
        self.legal_case_worker = LegalCaseDossierWorker(
            self.clusters, case_dossier_repository, case_dossier_builder
        )
        self.case_dossiers = CaseDossierService(
            self.clusters,
            case_dossier_repository,
            case_dossier_builder,
            CaseRepository(db),
            self.case_links,
        )
        self.jobs = PipelineJobSubmitter(db)
        self.pipeline_worker_wakeup = asyncio.Event()
        self.auto_publish_wakeup = asyncio.Event()
        self.script_plans = ScriptPlanRepository(db)
        self.video_jobs = VideoJobRepository(db)
        config = Config()
        self.vimo_client = vimo_client or VimoClient(
            config.VIMO_AI_URL, poll_timeout_seconds=config.VIMO_POLL_TIMEOUT_SECONDS
        )
        self.recap_groups = RecapGroupService(
            RecapGroupRepository(db),
            self.clusters,
            self.video_jobs,
            self.vimo_client,
            RecapSelector(
                self.clusters,
                self.video_jobs,
                max_items=config.RECAP_MAX_ITEMS,
                max_per_chapter=config.RECAP_MAX_PER_CHAPTER,
                max_minutes=config.RECAP_MAX_MINUTES,
                exclude_categories=config.RECAP_EXCLUDE_CATEGORIES.split(","),
                exclude_keywords=config.RECAP_EXCLUDE_KEYWORDS.split(","),
            ),
            output={
                "width": config.RECAP_OUTPUT_WIDTH,
                "height": config.RECAP_OUTPUT_HEIGHT,
                "fps": 30,
            },
            drop_trailing_sentences=config.RECAP_DROP_TRAILING_SENTENCES,
            tracer=RecapWorkflowTracer(),
        )
        self.script_planner = ScriptPlanner(
            repository=self.script_plans, vimo_client=self.vimo_client
        )
        # Shadow pipeline (docs/scriptplan-generation-flow.html) -- review
        # only, writes to its own collection, never read by script_planner
        # or the video-generation flow above.
        self.story_structure_previews = StoryStructurePreviewService(
            self.facts, StoryStructurePreviewRepository(db)
        )
        self.youtube_client = youtube_client or YouTubeIntegrationClient(
            config.YB_INTEGRATION_URL
        )
        self.thumbnail_client = thumbnail_client or ThumbnailClient(
            config.THUMBNAIL_SERVICE_URL
        )
        self.news_collection_client = news_collection_client or NewsCollectionClient(
            config.NEWS_COLLECTION_URL
        )
        self.sports_client = sports_client or SportsClient(
            config.SPORTS_API_URL, config.SPORTS_API_KEY
        )
        self.shortlink_service = shortlink_service or ShortlinkService(db)
        self.google_trends = GoogleTrendsService(
            GoogleTrendsClient(timeout_seconds=config.GOOGLE_TRENDS_TIMEOUT_SECONDS),
            GoogleTrendRepository(db),
            default_geo=config.GOOGLE_TRENDS_GEO,
            matcher=self.cluster_service.google_trends,
            sources=self.sources,
            memberships=self.memberships,
            clusters=self.clusters,
        )

    def wake_pipeline_worker(self):
        self.pipeline_worker_wakeup.set()

    def get_landing_url(self, cluster_id):
        """(landing_url, source_item_key) for the cluster's newest member, or
        None if the cluster has no dated membership yet. Single link for the
        whole cluster: news-collection's /news/<id> page already resolves to
        the newest article in the cluster regardless of which member's key
        you open it with (see news_landing() there), so any dated member
        would produce the same rendered page -- picking the newest one just
        keeps the source_item_key (used for utm_content) meaningful."""
        dated_members = [
            m
            for m in self.memberships.list_for_cluster(cluster_id, include_items=True)
            if m.get("source_item_key") and m.get("published_at")
        ]
        if not dated_members:
            return None
        newest_member = max(dated_members, key=lambda m: m["published_at"])
        source_item_key = newest_member["source_item_key"]
        return (
            self.news_collection_client.landing_url(
                source_item_key, newest_member.get("news_slug")
            ),
            source_item_key,
        )

    def build_youtube_cta_link(self, cluster_id, source="youtube", medium="shorts"):
        """Short URL for the 'read more on Tin360' line in a published
        video's description -- see docs/youtube-shorts-cta-link.md. Falls
        back to the plain (unshortened) tagged URL if the shortlink service
        is unreachable, and to None (caller omits the CTA line entirely) if
        the cluster has no landing page yet -- neither failure should block
        a video upload."""
        landing = self.get_landing_url(cluster_id)
        if not landing:
            return None
        landing_url, source_item_key = landing
        query = urlencode(
            {
                "utm_source": source,
                "utm_medium": medium,
                "utm_content": landing_url.rsplit("/", 1)[-1],
            }
        )
        long_url = f"{landing_url}?{query}"
        try:
            return self.shortlink_service.get_or_create(cluster_id, long_url)
        except Exception:
            log.warning(
                "build_youtube_cta_link: shortlink service failed, falling back to long URL",
                exc_info=True,
            )
            return long_url

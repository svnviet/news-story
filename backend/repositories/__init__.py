from .auto_publish_schedule_repository import AutoPublishScheduleRepository
from .auto_publish_slot_repository import AutoPublishSlotRepository
from .cluster_category_repository import (
    ClusterCategoryMapRepository,
    ClusterCategoryRepository,
)
from .case_dossier_repository import CaseDossierRepository
from .case_link_repository import CaseLinkRepository
from .case_repository import CaseRepository
from .cluster_group_repository import ClusterGroupRepository
from .cluster_publication_repository import ClusterPublicationRepository
from .cluster_repository import ClusterRepository
from .clustering_feedback_repository import ClusteringFeedbackRepository
from .curated_story_repository import CuratedStoryRepository
from .traffic_stats_snapshot_repository import TrafficStatsSnapshotRepository
from .fact_selection_repository import ClusterTemplateFactSelectionRepository
from .fact_sheet_repository import FactSheetRepository
from .football_video_publication_repository import FootballVideoPublicationRepository
from .google_trend_match_repository import GoogleTrendMatchRepository
from .google_trend_repository import GoogleTrendRepository
from .image_candidates_repository import ClusterImageCandidatesRepository
from .image_repository import ClusterImageRepository
from .image_selection_repository import ClusterImageSelectionRepository
from .script_image_mapping_repository import ScriptImageMappingRepository
from .entity_corpus_repository import EntityCorpusRepository
from .entity_dictionary_repository import EntityDictionaryRepository
from .membership_repository import MembershipRepository
from .recap_group_repository import RecapGroupRepository
from .script_plan_repository import ScriptPlanRepository
from .shortlink_repository import ShortlinkRepository
from .source_item_repository import SourceItemRepository
from .story_structure_preview_repository import StoryStructurePreviewRepository
from .video_job_repository import VideoJobRepository


def ensure_indexes(db):
    for repository in (
        ClusterRepository(db),
        EntityDictionaryRepository(db),
        EntityCorpusRepository(db),
        ClusterGroupRepository(db),
        RecapGroupRepository(db),
        ClusterPublicationRepository(db),
        MembershipRepository(db),
        FactSheetRepository(db),
        ScriptPlanRepository(db),
        ClusterImageRepository(db),
        ClusterImageSelectionRepository(db),
        ClusterTemplateFactSelectionRepository(db),
        ScriptImageMappingRepository(db),
        ClusterImageCandidatesRepository(db),
        VideoJobRepository(db),
        AutoPublishScheduleRepository(db),
        AutoPublishSlotRepository(db),
        ShortlinkRepository(db),
        GoogleTrendRepository(db),
        GoogleTrendMatchRepository(db),
        StoryStructurePreviewRepository(db),
        SourceItemRepository(db),
        ClusterCategoryRepository(db),
        ClusterCategoryMapRepository(db),
        CuratedStoryRepository(db),
        TrafficStatsSnapshotRepository(db),
        FootballVideoPublicationRepository(db),
        CaseDossierRepository(db),
        CaseRepository(db),
        CaseLinkRepository(db),
    ):
        repository.ensure_indexes()
    db.story_runs.create_index(
        [("source_item_id", 1), ("input_hash", 1)],
        unique=True,
        partialFilterExpression={
            "source_item_id": {"$exists": True},
            "input_hash": {"$exists": True},
        },
    )
    db.cluster_jobs.create_index("source_item_id", unique=True)
    db.cluster_jobs.create_index([("status", 1), ("priority", -1), ("queued_at", 1)])
    db.verification_jobs.create_index("cluster_id", unique=True)
    db.verification_jobs.create_index(
        [("status", 1), ("priority", -1), ("queued_at", 1)]
    )
    db.gov_cluster_jobs.create_index("document_number", unique=True)
    db.gov_cluster_jobs.create_index([("status", 1), ("priority", -1), ("queued_at", 1)])
    db.context_jobs.create_index("cluster_id", unique=True)
    db.context_jobs.create_index([("status", 1), ("priority", -1), ("queued_at", 1)])
    db.script_jobs.create_index(
        [("fact_sheet_id", 1), ("fact_sheet_revision", 1)], unique=True
    )
    db.script_jobs.create_index([("status", 1), ("priority", -1), ("queued_at", 1)])

class ClusterMerger:
    def __init__(self, cluster_service):
        self.cluster_service = cluster_service

    def merge(self, source_cluster_id, target_cluster_id):
        return self.cluster_service.merge_clusters(source_cluster_id, target_cluster_id)

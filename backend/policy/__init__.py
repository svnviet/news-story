"""Policy bounded context: new government documents -> sourced fact briefs.

Self-contained on purpose: nothing in here imports the cluster/story
pipeline, and the pipeline does not import this package. The two meet only
through `policy_briefs` (status `facts_ready`) and `cluster_policy_links`,
which downstream consumers (scripting, video, article generation) read.

    gov_items --intake--> policy_briefs (facts, each with a source quote)
    source_items --linker--> cluster_policy_links (cluster <-> document)
"""
